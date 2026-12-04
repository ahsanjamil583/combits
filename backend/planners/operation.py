from copy import deepcopy

from backend.planners import medical, shelter, shifts
from backend.planners.budget import Ledger
from backend.planners.food import Food
from backend.planners.inputs import COLLECTIONS, Inputs, Plan
from backend.planners.transport import Fleet
from backend.validators.constraints import ConstraintEngine
from backend.validators.invariants import check_plan

PRIORITY = (
    'Honor lifeline restrictions and donor categories first. On each operation day, cover time-sensitive medical supplies '
    'before rations, then bedding. Within each service, route resources first to camps with source-stated priority, '
    'then larger allocations, and use camp name as a stable tie-breaker. Keep households together and report all unmet needs.'
)


def generate(claims: list[dict], deadline: float, previous: dict | None = None, staff_only=False) -> dict:
    inputs = Inputs(claims, deadline)
    plan = Plan(inputs)
    if staff_only and previous is not None:
        for area in ('shelter', 'food', 'transport', 'medical', 'budget'):
            plan.sections[area] = deepcopy(previous['areas'][area])
        plan.rows('appointments').clear()
        prior_medical = plan.sections['medical']
        prior_medical['shortages'] = [row for row in prior_medical['shortages'] if row.get('item') or not row.get('date')]
        camps = sorted(plan.rows('camps'), key=lambda row: (-row['priority'], -row['population'], row['camp'].casefold()))
        tables = {table: plan.rows(table) for table in COLLECTIONS}
        engine = ConstraintEngine(inputs)
        for day in plan.days:
            medical.doctors(inputs, plan, day, camps, engine, tables)
            shifts.volunteers(inputs, plan, day, camps, engine, tables)
        return finish(plan, engine, tables)
    tables = {table: plan.rows(table) for table in COLLECTIONS}
    engine = ConstraintEngine(inputs)
    ledger = Ledger(inputs, plan, engine)
    fleet = Fleet(inputs, plan, engine)
    camps = shelter.allocate(inputs, plan, engine, tables)
    food = Food(inputs, plan)
    if not plan.days:
        for area in ('food', 'medical', 'transport', 'budget', 'shifts'):
            plan.shortage(area, 'The operation dates are unavailable or inconsistent. Dated actions are held.')
    for index, day in enumerate(plan.days):
        inputs.check()
        if index == 0:
            medical.supplies(inputs, plan, day, camps, fleet, ledger, engine, tables)
        food.day(day, camps, fleet, ledger, engine, tables)
        if index == 0:
            shelter.bedding(inputs, plan, ledger, camps, day, tables)
        medical.doctors(inputs, plan, day, camps, engine, tables)
        shifts.volunteers(inputs, plan, day, camps, engine, tables)
    ledger.finish()
    food.finish()
    fleet.finish(plan.sections['food']['summary']['required_kg'])
    return finish(plan, engine, tables)


def finish(plan: Plan, engine: ConstraintEngine, tables: dict) -> dict:
    shifts.finish(plan)
    plan.summary('medical', medicine_types=len(plan.rows('medicines')),
                 estimated_required_cost=sum(row['estimated_required_cost'] or 0 for row in plan.rows('medicines')),
                 procurement_cost=sum(row['procurement_cost'] for row in plan.rows('medicines')),
                 doctor_assignments=sum(row['status'] == 'scheduled' for row in plan.rows('appointments')))
    validation = engine.validate(tables) + check_plan(plan, plan.inputs)
    held = sorted({check['area'] for check in validation if check['area'] in plan.sections
                   and check['status'] in {'violation', 'unresolved'} and check['hardness'] == 'hard'})
    for area, section in plan.sections.items():
        section['status'] = 'held' if area in held else 'shortage' if section['shortages'] else 'planned'
    return plan.data() | {'priority_policy': PRIORITY, 'validation': validation,
                          'status': 'review_required' if held else 'shortages' if any(section['shortages'] for section in plan.sections.values()) else 'validated'}
