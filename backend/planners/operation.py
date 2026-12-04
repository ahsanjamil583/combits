from copy import deepcopy

from backend.planners import medical, shelter, shifts
from backend.planners.budget import Ledger
from backend.planners.food import Food
from backend.planners.inputs import COLLECTIONS, Inputs, Plan
from backend.planners.inventory import Inventory
from backend.planners.transport import Fleet
from backend.validators.constraints import ConstraintEngine
from backend.validators.invariants import check_plan

PRIORITY = (
    'Honor lifeline restrictions and donor categories first. On each operation day, cover time-sensitive medical supplies '
    'before rations, then bedding. Within each service, route resources first to camps with source-stated priority, '
    'then larger allocations, and use camp name as a stable tie-breaker. Keep households together and report all unmet needs.'
)


def generate(claims: list[dict], deadline: float, previous: dict | None = None, staff_only=False,
             affected: list[str] | None = None) -> dict:
    inputs = Inputs(claims, deadline)
    plan = Plan(inputs)
    if staff_only and previous is not None:
        for area in ('shelter', 'food', 'transport', 'medical', 'budget'):
            plan.sections[area] = deepcopy(previous['areas'][area])
        for table, area in COLLECTIONS.items():
            plan.sections[area]['tables'].setdefault(table, [])
        clinical = affected is None or 'medical' in affected
        if clinical:
            plan.rows('appointments').clear()
            prior_medical = plan.sections['medical']
            prior_medical['shortages'] = [row for row in prior_medical['shortages'] if row.get('item') or not row.get('date')]
        else:
            plan.rows('assignments').extend(row for row in previous['areas']['shifts']['tables']['assignments'] if row['role'] == 'doctor')
        tables = {table: plan.rows(table) for table in COLLECTIONS}
        engine = ConstraintEngine(inputs)
        for day in plan.days:
            dated = [row for row in plan.rows('camp_schedule') if row['date'] == inputs.label(day)]
            camps = sorted(dated or plan.rows('camps'), key=lambda row: (-row['priority'], -row['population'], row['camp'].casefold()))
            if clinical:
                medical.doctors(inputs, plan, day, camps, engine, tables)
            shifts.volunteers(inputs, plan, day, camps, engine, tables)
        return finish(plan, engine, tables)
    tables = {table: plan.rows(table) for table in COLLECTIONS}
    engine = ConstraintEngine(inputs)
    ledger = Ledger(inputs, plan, engine)
    fleet = Fleet(inputs, plan, engine)
    food = Food(inputs, plan)
    medicines = medical.Medicines(inputs, plan)
    bedding_stock = {}
    bedding_sources = Inventory()
    if not plan.days:
        shelter.allocate(inputs, plan, engine, tables)
        for area in ('food', 'medical', 'transport', 'budget', 'shifts'):
            plan.shortage(area, 'The operation dates are unavailable or inconsistent. Dated actions are held.')
    for day in plan.days:
        inputs.check()
        camps = shelter.allocate(inputs, plan, engine, tables, day)
        medicines.day(day, camps, fleet, ledger, engine, tables)
        food.day(day, camps, fleet, ledger, engine, tables)
        shelter.bedding(inputs, plan, ledger, camps, day, tables, bedding_stock, bedding_sources)
        medical.doctors(inputs, plan, day, camps, engine, tables)
        shifts.volunteers(inputs, plan, day, camps, engine, tables)
    ledger.finish()
    medicines.finish()
    food.finish()
    fleet.finish(plan.sections['food']['summary']['required_kg'])
    return finish(plan, engine, tables)


def finish(plan: Plan, engine: ConstraintEngine, tables: dict) -> dict:
    shifts.finish(plan)
    plan.summary('medical', medicine_types=len(plan.rows('medicines')),
                 estimated_required_cost=sum(row['estimated_required_cost'] or 0 for row in plan.rows('medicines')),
                 procurement_cost=sum(row['procurement_cost'] for row in plan.rows('medicines')),
                 doctor_assignments=sum(row['status'] == 'scheduled' for row in plan.rows('appointments')))
    validation = engine.validate(tables | {'camps': tables['camp_schedule'] or tables['camps']}) + check_plan(plan, plan.inputs)
    held = set()
    for check in validation:
        if check['status'] not in {'violation', 'unresolved'} or check['hardness'] != 'hard':
            continue
        area = COLLECTIONS.get(check.get('target'), check['area'])
        if area in plan.sections:
            held.add(area)
        else:
            # A hard global rule that cannot be interpreted is not a valid plan.
            held.update(plan.sections)
    affected = set(held)
    dependencies = {
        'shelter': {'food', 'medical', 'transport', 'budget', 'shifts'},
        'food': {'transport', 'budget'}, 'medical': {'transport', 'budget', 'shifts'},
        'transport': {'food', 'medical', 'shelter', 'budget'},
        'budget': {'food', 'medical', 'transport', 'shelter'}, 'shifts': {'medical'},
    }
    while True:
        expanded = affected | {other for area in affected for other in dependencies[area]}
        if expanded == affected:
            break
        affected = expanded
    for area, section in plan.sections.items():
        section['status'] = 'held' if area in affected else 'shortage' if section['shortages'] else 'planned'
    return plan.data() | {'priority_policy': PRIORITY, 'validation': validation,
                          'status': 'review_required' if held else 'shortages' if any(section['shortages'] for section in plan.sections.values()) else 'validated'}
