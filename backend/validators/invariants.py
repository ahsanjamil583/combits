from collections import defaultdict

from backend.planners.inputs import Inputs, Plan, clock, integer, number, strings
from backend.services.resolution import name_key, vehicle_kind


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
    from backend.planners.transport import equipment
    from backend.planners.shelter import population
    daily_camps = defaultdict(list)
    for camp in plan.rows('camp_schedule') or plan.rows('camps'):
        daily_camps[camp.get('date')].append(camp)
        if sum(group['population'] for group in camp['groups'] if group['separate']) > camp['population']:
            issues.append(result('shelter', 'groups', 'violation', 'Separate sections together exceed assigned occupancy.', camp['source_ids'], camp=camp['camp']))
    for label, camps in daily_camps.items():
        inputs.check()
        families, people, _ = population(inputs, inputs.date(label))
        for prop, limit in [('families', families), ('population', people)]:
            allocated = sum(row[prop] for row in camps)
            if limit is not None and allocated > limit:
                issues.append(result('shelter', prop, 'violation', 'Camp allocations exceed the district total.',
                                     [source for row in camps for source in row['source_ids']], date=label, actual=allocated, permitted=limit))
    fleet_use = defaultdict(list)
    cargo_by_destination = defaultdict(float)
    for trip in plan.rows('trips'):
        inputs.check()
        if trip['mode'] == 'fleet' and trip['cargo_kg'] > trip['capacity_kg'] + 1e-8:
            issues.append(result('transport', 'capacity_kg', 'violation', 'Cargo exceeds confirmed vehicle capacity.',
                                 trip['source_ids'], actual=trip['cargo_kg'], permitted=trip['capacity_kg']))
        day = inputs.date(trip['date'])
        if trip['mode'] == 'fleet':
            fleet_use[(trip['date'], trip['vehicle'])].append(trip)
            actual_capacity = number(inputs.get('vehicle_capacity_kg', trip['vehicle'], day))
            actual_equipment = equipment(inputs.get('vehicle_capabilities', trip['vehicle'], day))
            if actual_capacity is None or trip['cargo_kg'] > actual_capacity + 1e-8:
                issues.append(result('transport', 'vehicle_capacity_kg', 'violation', 'Load exceeds dated fleet capacity or capacity is unconfirmed.', trip['source_ids'], actual=trip['cargo_kg'], permitted=actual_capacity))
            if not set(trip['required_capabilities']).issubset(set(actual_equipment)):
                issues.append(result('transport', 'vehicle_capabilities', 'violation', 'Dated fleet equipment does not satisfy the cargo requirement.', trip['source_ids']))
        access = inputs.selected('allowed_vehicle_kinds', trip['camp'], day)
        if access and trip['vehicle_kind'] not in [vehicle_kind(value) for value in strings(access['value'])]:
            issues.append(result('transport', 'allowed_vehicle_kinds', 'violation', 'Destination does not permit this vehicle kind.', trip['source_ids'] + [access['id']], actual=trip['vehicle_kind'], permitted=access['value']))
        routes = inputs.selected('route_options', trip['camp'], day)
        if routes and trip['route'] not in strings(routes['value']):
            issues.append(result('transport', 'route_options', 'violation', 'Trip route is not among the destination access options.', trip['source_ids'] + [routes['id']], actual=trip['route'], permitted=routes['value']))
        cargo_by_destination[(trip['date'], name_key(trip['camp']), trip['item'])] += trip.get('quantity', trip['cargo_kg'])
        if trip['route'] and inputs.get('closed_route', trip['route'], inputs.date(trip['date'])) is True:
            issues.append(result('transport', 'route', 'violation', 'Planned trip uses a closed route.', trip['source_ids'], actual=trip['route']))
        if not set(map(name_key, trip['required_capabilities'])).issubset(set(map(name_key, trip['capabilities']))):
            issues.append(result('transport', 'capabilities', 'violation', 'Vehicle lacks required cargo safeguards.', trip['source_ids']))
    for (label, vehicle), trips in fleet_use.items():
        day = inputs.date(label)
        count = integer(inputs.get('vehicle_count', vehicle, day), 0)
        frequency = integer(inputs.get('vehicle_trips_per_day', vehicle, day), 1)
        if len(trips) > count * frequency:
            issues.append(result('transport', 'vehicle_count', 'violation', 'Trips exceed dated fleet availability.',
                                 [source for trip in trips for source in trip['source_ids']], date=label, vehicle=vehicle, actual=len(trips), permitted=count * frequency))
    for distribution in plan.rows('distributions'):
        inputs.check()
        delivered = distribution['delivered_kg']
        cargo = cargo_by_destination[(distribution['date'], name_key(distribution['camp']), 'ration')]
        if delivered > distribution['required_kg'] + 1e-8 or abs(delivered - cargo) > 1e-6:
            issues.append(result('food', 'delivered_kg', 'violation', 'Ration delivery does not reconcile with demand and transport.', distribution['source_ids'], actual=delivered, permitted=cargo, camp=distribution['camp'], date=distribution['date']))
    for delivery in plan.rows('medical_deliveries'):
        cargo = cargo_by_destination[(delivery['date'], name_key(delivery['camp']), delivery['item'])]
        if delivery['delivered'] > delivery['required'] + 1e-8 or abs(delivery['delivered'] - cargo) > 1e-6:
            issues.append(result('medical', 'delivered', 'violation', 'Medicine delivery does not reconcile with transport and demand.', delivery['source_ids'], actual=delivery['delivered'], permitted=cargo))
    fund_names = {fund['fund'] for fund in plan.rows('funds')}
    for purchase in plan.rows('purchases'):
        if purchase['cost'] > 0 and purchase['fund'] not in fund_names:
            issues.append(result('budget', 'fund', 'violation', 'Paid expense has no known donor fund.', purchase['source_ids']))
    for fund in plan.rows('funds'):
        cumulative = 0
        purchases = sorted((row for row in plan.rows('purchases') if row['fund'] == fund['fund']), key=lambda row: inputs.date(row['date']))
        for purchase in purchases:
            day = inputs.date(purchase['date'])
            released = sum(event['amount'] for event in fund['release_schedule']
                           if not event['date'] or inputs.date(event['date']) <= day)
            cumulative = round(cumulative + purchase['cost'], 2)
            categories = strings(inputs.get('permitted_categories', fund['fund'], day))
            commitment = number(inputs.get('fund_commitment', fund['fund'], day))
            if commitment is not None:
                released = min(released, commitment)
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
        end_day = inputs.date(assignment.get('end_date')) or day
        final = end_day.toordinal() * 1440 + end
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
    for (worker, day), hours in daily_hours.items():
        records = by_worker[worker]
        row = records[0][2]
        maximum = number(inputs.get('worker_max_hours', row['worker'], day, inputs.get('worker_max_hours', '', day)))
        if row['role'] == 'doctor':
            maximum = number(inputs.get('doctor_max_hours', row['worker'], day), maximum)
        if maximum is not None and hours > maximum + 1e-8 and not any(issue.get('worker') == row['worker'] and issue.get('property') == 'worker_max_hours' for issue in issues):
            issues.append(result('shifts', 'worker_max_hours', 'violation', 'Daily limit exceeded including overnight work.', row['source_ids'], worker=row['worker'], date=inputs.label(day), actual=hours, permitted=maximum))
    for slot in plan.rows('slots'):
        volunteers = {name_key(row['worker']) for row in plan.rows('assignments') if row['role'] == 'volunteer'
                      and all(row.get(key) == slot.get(key) for key in ('camp', 'date', 'start', 'end', 'end_date'))}
        if len(volunteers) != slot['staff'] or slot['shortage'] != max(0, slot['needed'] - len(volunteers)):
            issues.append(result('shifts', 'staff', 'violation', 'Shift headcount does not reconcile with worker assignments.', slot['source_ids'], actual=len(volunteers), permitted=slot['staff']))
    return issues
