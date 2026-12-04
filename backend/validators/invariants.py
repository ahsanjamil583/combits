from collections import defaultdict

from backend.planners.inputs import Inputs, Plan, clock, number
from backend.services.resolution import name_key


def result(area, prop, status, reason, source_ids=(), **fields):
    return {'area': area, 'property': prop, 'status': status, 'reason': reason, 'hardness': 'hard',
            'source_ids': list(source_ids), **fields}


def check_plan(plan: Plan, inputs: Inputs) -> list[dict]:
    issues = []
    for camp in plan.rows('camp_schedule') or plan.rows('camps'):
        capacity = camp['capacity']
        if capacity is None and camp['population'] or capacity is not None and camp['population'] > capacity:
            issues.append(result('shelter', 'capacity', 'violation', 'Occupancy exceeds confirmed camp capacity.',
                                 camp['source_ids'], actual=camp['population'], permitted=capacity, camp=camp['camp']))
        if any(group['population'] > group['capacity'] for group in camp['groups']):
            issues.append(result('shelter', 'groups', 'violation', 'A separate section exceeds its reserved capacity.',
                                 camp['source_ids'], camp=camp['camp']))
    for trip in plan.rows('trips'):
        inputs.check()
        if trip['mode'] == 'fleet' and trip['cargo_kg'] > trip['capacity_kg'] + 1e-8:
            issues.append(result('transport', 'capacity_kg', 'violation', 'Cargo exceeds confirmed vehicle capacity.',
                                 trip['source_ids'], actual=trip['cargo_kg'], permitted=trip['capacity_kg']))
        if trip['route'] and inputs.get('closed_route', trip['route'], inputs.date(trip['date'])) is True:
            issues.append(result('transport', 'route', 'violation', 'Planned trip uses a closed route.', trip['source_ids'], actual=trip['route']))
        if not set(map(name_key, trip['required_capabilities'])).issubset(set(map(name_key, trip['capabilities']))):
            issues.append(result('transport', 'capabilities', 'violation', 'Vehicle lacks required cargo safeguards.', trip['source_ids']))
    for fund in plan.rows('funds'):
        cumulative = 0
        purchases = sorted((row for row in plan.rows('purchases') if row['fund'] == fund['fund']), key=lambda row: inputs.date(row['date']))
        for purchase in purchases:
            day = inputs.date(purchase['date'])
            released = sum(event['amount'] for event in fund['release_schedule']
                           if not event['date'] or inputs.date(event['date']) <= day)
            cumulative = round(cumulative + purchase['cost'], 2)
            categories = purchase.get('fund_categories', fund['categories'])
            if ('all' not in categories and purchase['category'] not in categories) or cumulative > released + 1e-8:
                issues.append(result('budget', 'released_cash', 'violation', 'Expense is ineligible or exceeds cash released on its date.',
                                     purchase['source_ids'], actual=cumulative, permitted=released, fund=fund['fund'], date=purchase['date']))
        if fund['commitment'] is not None and fund['released'] > fund['commitment']:
            issues.append(result('budget', 'commitment', 'unresolved', 'Dated cash releases exceed the recorded commitment.', fund['source_ids'],
                                 actual=fund['released'], permitted=fund['commitment'], fund=fund['fund']))
    by_worker = defaultdict(list)
    daily_hours = defaultdict(float)
    for assignment in plan.rows('assignments'):
        day = inputs.date(assignment['date'])
        start, end = clock(assignment['start']), clock(assignment['end'])
        first = day.toordinal() * 1440 + start
        final = day.toordinal() * 1440 + end + (1440 if assignment.get('end_date') else 0)
        name = name_key(assignment['worker'])
        by_worker[name].append((first, final, assignment))
        daily_hours[(name, day)] += min(final - first, 1440 - start) / 60
        if assignment.get('end_date'):
            daily_hours[(name, inputs.date(assignment['end_date']))] += end / 60
    for records in by_worker.values():
        records.sort(key=lambda record: record[0])
        previous_end = 0
        for first, final, row in records:
            if first < previous_end:
                issues.append(result('shifts', 'overlap', 'violation', 'A worker has concurrent camp assignments.', row['source_ids'], worker=row['worker']))
            previous_end = max(previous_end, final)
            day = inputs.date(row['date'])
            maximum = number(inputs.get('worker_max_hours', row['worker'], day, inputs.get('worker_max_hours', '', day)))
            if row['role'] == 'doctor':
                maximum = number(inputs.get('doctor_max_hours', row['worker'], day), maximum)
            hours = daily_hours[(name_key(row['worker']), day)]
            if maximum is not None and hours > maximum + 1e-8:
                issues.append(result('shifts', 'worker_max_hours', 'violation', 'A worker exceeds the daily working-hour limit.',
                                     row['source_ids'], worker=row['worker'], actual=hours, permitted=maximum))
    return issues
