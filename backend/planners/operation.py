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


def generate(claims: list[dict], deadline: float) -> dict:
    inputs = Inputs(claims, deadline)
    plan = Plan(inputs)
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
    shifts.finish(plan)
    plan.summary('medical', medicine_types=len(plan.rows('medicines')),
                 estimated_required_cost=sum(row['estimated_required_cost'] or 0 for row in plan.rows('medicines')),
                 procurement_cost=sum(row['procurement_cost'] for row in plan.rows('medicines')),
                 doctor_assignments=sum(row['status'] == 'scheduled' for row in plan.rows('appointments')))
    validation = engine.validate(tables) + check_plan(plan, inputs)
    held = sorted({check['area'] for check in validation if check['area'] in plan.sections
                   and check['status'] in {'violation', 'unresolved'} and check['hardness'] == 'hard'})
    for area in held:
        plan.sections[area]['status'] = 'held'
    for area, section in plan.sections.items():
        section.setdefault('status', 'shortage' if section['shortages'] else 'planned')
    return plan.data() | {'priority_policy': PRIORITY, 'validation': validation,
                          'status': 'review_required' if held else 'shortages' if any(section['shortages'] for section in plan.sections.values()) else 'validated'}
