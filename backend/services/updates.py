import re
from collections import deque
from datetime import date, timedelta

from backend.planners.inputs import AREAS, COLLECTIONS, Inputs, clock, integer, number, strings
from backend.services.resolution import effective_date, name_key, vehicle_kind
from backend.planners.transport import equipment
from backend.validators.constraints import ConstraintEngine, equal

DEPENDENCIES = {
    'reading': set(AREAS), 'shelter': {'food', 'medical', 'transport', 'budget', 'shifts'},
    'food': {'transport', 'budget'}, 'medical': {'transport', 'budget', 'shifts'},
    'transport': {'food', 'medical', 'shelter', 'budget'}, 'budget': {'food', 'medical', 'shelter', 'transport'},
    'shifts': set(),
}
PERSONNEL = {'worker_max_hours', 'camp_open', 'camp_close', 'doctor_available_from', 'doctor_available_until',
             'doctor_available_dates', 'doctor_camps', 'doctor_max_hours'}
ACTION_TARGETS = {
    'ship': 'trips', 'send': 'trips', 'load': 'trips', 'deliver': 'trips', 'shipment': 'trips', 'trip': 'trips', 'transport': 'trips',
    'transfer': 'transfers', 'fund_transfer': 'transfers', 'spend': 'purchases', 'purchase': 'purchases',
    'assign': 'assignments', 'schedule': 'assignments', 'shift': 'assignments',
    'allocate': 'camps', 'placement': 'camps', 'distribute': 'distributions',
}


def area_changes(old: list[dict], new: list[dict]) -> tuple[list[str], list[str], bool]:
    def active(rows):
        return {row['id']: row for row in rows if row['claim_type'] != 'proposal' and (
            row['status'] == 'accepted' or row['claim_type'] == 'constraint' and row['status'] == 'unresolved')}
    before, after = active(old), active(new)
    changed_keys = before.keys() ^ after.keys()
    # Same claim ID may acquire a different normalized value when later evidence arrives.
    semantic_fields = ('area', 'property', 'entity', 'value', 'scope', 'effective', 'expires',
                       'target', 'operator', 'match', 'when', 'group_by', 'hardness', 'status')
    changed_keys |= {key for key in before.keys() & after.keys()
                     if any(before[key].get(field) != after[key].get(field) for field in semantic_fields)}
    changed = [row for key in sorted(changed_keys) for row in (before.get(key), after.get(key)) if row is not None]
    direct = set()
    staff = bool(changed)
    for row in changed:
        target = row.get('target')
        area = COLLECTIONS.get(target, row['area'])
        if row['property'] in PERSONNEL or (row['claim_type'] == 'constraint' and target in {'assignments', 'slots', 'appointments'} and row['operator'] != 'dependency'):
            direct.update({'medical', 'shifts'})
        else:
            direct.add(area)
            staff &= area == 'shifts'
        if row['claim_type'] == 'constraint' and row['operator'] == 'dependency' and isinstance(row['value'], dict):
            staff = False
            dependency_area = COLLECTIONS.get(row['value'].get('target'))
            if dependency_area:
                direct.add(dependency_area)
                staff &= dependency_area in {'shifts', 'medical'}
    if staff:
        return sorted(direct), sorted(direct), True
    impacted, queue = set(direct), deque(direct)
    while queue:
        area = queue.popleft()
        dependencies = DEPENDENCIES[area] - impacted
        impacted.update(dependencies)
        queue.extend(sorted(dependencies))
    return sorted(direct), sorted(impacted & set(AREAS)), False


def plan_tables(plan: dict | None) -> dict:
    tables = {name: [] for name in COLLECTIONS}
    for area in (plan or {}).get('areas', {}).values():
        tables.update(area['tables'])
    return tables


def builtin(proposal: dict, reason: str, actual=None, permitted=None, sources=(), **fields) -> dict:
    return {'status': 'violation', 'reason': reason, 'actual': actual, 'permitted': permitted,
            'hardness': 'hard', 'area': proposal['area'], 'source_ids': list(sources), **fields}


def trip_checks(proposal, row, inputs, plan, tables, day):
    problems = []
    route = row.get('route')
    if isinstance(route, str) and inputs.get('closed_route', route, day) is True:
        problems.append(builtin(proposal, 'The proposed trip uses a closed route.', route, 'open route',
                                inputs.sources('closed_route', entity=route, day=day), property='closed_route'))
    cargo = number(row.get('cargo_kg', row.get('weight_kg', row.get('load_kg'))))
    kind, vehicle = row.get('vehicle_kind'), row.get('vehicle')
    kind = vehicle_kind(kind) if isinstance(kind, str) else None
    if kind:
        row['vehicle_kind'] = kind
    item = row.get('item') or row.get('cargo_item') or row.get('cargo')
    if isinstance(item, str):
        row['item'] = 'ration' if name_key(item) in {'ration', 'rations'} else item
    # Dated fleet facts, not the first-day summary, govern a proposed trip.
    matched = []
    for name in inputs.entities('vehicle_capacity_kg', 'vehicle_count', 'vehicle_kind'):
        described = inputs.get('vehicle_kind', name, day, name)
        actual_kind = vehicle_kind(described) if isinstance(described, str) else None
        if (kind and not equal(actual_kind, kind)) or (vehicle and not equal(name, vehicle) and not equal(actual_kind, vehicle)):
            continue
        matched.append({'vehicle': name, 'vehicle_kind': actual_kind,
                        'capacity_kg': number(inputs.get('vehicle_capacity_kg', name, day)),
                        'available': integer(inputs.get('vehicle_count', name, day)),
                        'capabilities': equipment(inputs.get('vehicle_capabilities', name, day)),
                        'source_ids': inputs.sources('vehicle_capacity_kg', 'vehicle_count', 'vehicle_kind', 'vehicle_capabilities', 'vehicle_routes', entity=name, day=day)})
    if matched and all(entry['available'] == 0 for entry in matched):
        problems.append(builtin(proposal, 'The requested vehicle type is confirmed unavailable.', vehicle or kind, 0,
                                [source for entry in matched for source in entry['source_ids']], property='vehicle_count'))
    candidates = [entry for entry in matched if entry['available'] != 0]
    scope = row.get('cargo_scope', row.get('quantity_scope'))
    if not scope and re.search(r'\b(?:whole|all|entire|full|poora|saara)\b[^.!?]{0,55}\b(?:month|week|operation|period|ration|rations|mahina)\b', proposal['evidence'], re.IGNORECASE):
        scope = 'whole stated period'
        row['cargo_scope'] = scope
    if scope and not row.get('item') and re.search(r'\brations?\b', proposal['evidence'], re.IGNORECASE):
        row['item'] = 'ration'
    scoped_ration = isinstance(scope, str) and ('ration' in scope.casefold() or equal(row.get('item'), 'ration'))
    lower_bound = False
    if cargo is None and scoped_ration:
        if any(word in scope.casefold() for word in ('operation', 'whole', 'all', 'month', 'entire', 'period')) and not any(word in scope.casefold() for word in ('day', 'daily', 'camp', 'remaining')):
            cargo = number(plan.get('areas', {}).get('food', {}).get('summary', {}).get('required_kg'))
            lower_bound = cargo is not None
    if cargo is not None:
        row['cargo_kg'] = cargo
    camp = row.get('camp')
    if isinstance(camp, str):
        access = inputs.selected('allowed_vehicle_kinds', camp, day)
        if access:
            allowed = [vehicle_kind(value) for value in strings(access['value'])]
            if (kind and kind not in allowed) or (candidates and all(entry['vehicle_kind'] not in allowed for entry in candidates)):
                problems.append(builtin(proposal, 'Destination access excludes the proposed vehicle type.', kind or vehicle, allowed, [access['id']], property='allowed_vehicle_kinds'))
            candidates = [entry for entry in candidates if entry['vehicle_kind'] in allowed]
        routes = inputs.selected('route_options', camp, day)
        if routes and isinstance(route, str) and not any(equal(route, option) for option in strings(routes['value'])):
            problems.append(builtin(proposal, 'The route is not among the permitted destination routes.', route, routes['value'], [routes['id']], property='route_options'))
    if cargo is not None and candidates and all(entry['capacity_kg'] is not None for entry in candidates):
        capacity = max(entry['capacity_kg'] for entry in candidates)
        compatible = [entry for entry in candidates if entry['capacity_kg'] >= cargo]
        if not compatible:
            problems.append(builtin(proposal, 'The requested single trip exceeds the confirmed vehicle payload limit.',
                                    cargo, capacity, [source for entry in candidates for source in entry['source_ids']],
                                    measurement='kg', lower_bound=lower_bound, property='vehicle_capacity_kg'))
        candidates = compatible
    row.pop('capabilities', None)
    if candidates:
        # Derive capabilities only from the fleet, never trust a driver's asserted equipment.
        if all(entry['capabilities'] == candidates[0]['capabilities'] for entry in candidates):
            row['capabilities'] = candidates[0]['capabilities']
        else:
            row.pop('capabilities', None)
        required = equipment(inputs.get('medicine_capabilities', row.get('item'), day)) if isinstance(row.get('item'), str) else []
        if required and all(not set(required).issubset(entry['capabilities']) for entry in candidates):
            problems.append(builtin(proposal, 'No matching vehicle has the required medicine equipment.',
                                    [entry['capabilities'] for entry in candidates], required,
                                    inputs.sources('medicine_capabilities', entity=row['item'], day=day) + [source for entry in candidates for source in entry['source_ids']], property='medicine_capabilities'))
    return problems


def interval(row, inputs):
    day = inputs.date(row.get('date'))
    start, end = clock(row.get('start')), clock(row.get('end'))
    if day is None or start is None or end is None or start == end:
        return None
    end_day = inputs.date(row.get('end_date')) or (day + timedelta(days=1) if end < start else day)
    first, last = day.toordinal() * 1440 + start, end_day.toordinal() * 1440 + end
    return (first, last) if first < last else None


def assignment_checks(proposal, row, inputs, tables):
    span = interval(row, inputs)
    worker = row.get('worker')
    if not span or not isinstance(worker, str):
        return []
    start, end = span
    row['hours'] = (end - start) / 60
    problems, others = [], []
    doctor = row.get('role') == 'doctor' or worker in inputs.entities('doctor_available_from', 'doctor_available_until', 'doctor_max_hours')
    prefix = 'doctor' if doctor else 'person'
    for assignment in tables['assignments']:
        if not equal(worker, assignment['worker']):
            continue
        old = interval(assignment, inputs)
        if not old:
            continue
        if old == span and equal(row.get('camp'), assignment['camp']):
            continue  # same already scheduled action, not an extra assignment
        others.append(old)
        if start < old[1] and old[0] < end:
            problems.append(builtin(proposal, 'The worker already has an overlapping assignment.', row, assignment,
                                    assignment['source_ids'], property='overlap'))
    for ordinal in range(start // 1440, (end - 1) // 1440 + 1):
        inputs.check()
        day = date.fromordinal(ordinal)
        boundary = ordinal * 1440
        first, last = max(start, boundary) - boundary, min(end, boundary + 1440) - boundary
        opens = clock(inputs.get(prefix + '_available_from', worker, day))
        closes = clock(inputs.get(prefix + '_available_until', worker, day))
        dates = inputs.selected(prefix + '_available_dates', worker, day)
        camps = inputs.selected('doctor_camps' if doctor else 'person_camps', worker, day)
        if ((opens is not None and first < opens) or (closes is not None and last > closes) or
            (dates and day not in {inputs.date(value) for value in strings(dates['value'])})):
            problems.append(builtin(proposal, 'The assignment falls outside the worker’s confirmed availability.', row,
                                    {'start_minutes': opens, 'end_minutes': closes, 'dates': dates['value'] if dates else None},
                                    inputs.sources(prefix + '_available_from', prefix + '_available_until', prefix + '_available_dates', entity=worker, day=day), property='availability'))
        if camps and isinstance(row.get('camp'), str) and not any(equal(row['camp'], camp) for camp in strings(camps['value'])):
            problems.append(builtin(proposal, 'The worker is not available at this camp.', row['camp'], camps['value'], [camps['id']], property='worker_camps'))
        maximum = number(inputs.get('worker_max_hours', worker, day, inputs.get('worker_max_hours', '', day)))
        if doctor:
            maximum = number(inputs.get('doctor_max_hours', worker, day), maximum)
        total = (last - first + sum(max(0, min(b, boundary + 1440) - max(a, boundary)) for a, b in others)) / 60
        if maximum is not None and total > maximum + 1e-8:
            problems.append(builtin(proposal, 'The requested assignment exceeds the daily working-hour limit.', total, maximum,
                                    inputs.sources('worker_max_hours', 'doctor_max_hours', day=day), property='worker_max_hours', date=inputs.label(day)))
    return problems


def purchase_checks(proposal, row, inputs, tables, day):
    problems = []
    fund, category = row.get('fund'), row.get('category')
    if not isinstance(fund, str):
        return problems
    for pool in tables['funds']:
        if not equal(pool['fund'], fund):
            continue
        allowed = strings(inputs.get('permitted_categories', fund, day))
        if isinstance(category, str) and inputs.selected('permitted_categories', fund, day) and 'all' not in allowed and category not in allowed:
            problems.append(builtin(proposal, 'This donor fund cannot pay for the proposed category.', category, allowed,
                                    inputs.sources('permitted_categories', entity=fund, day=day), property='permitted_categories'))
        cost = number(row.get('cost', row.get('amount')))
        if cost is None or day is None:
            continue
        row['cost'] = cost
        released = sum(event['amount'] for event in pool['release_schedule'] if not event['date'] or (inputs.date(event['date']) and inputs.date(event['date']) <= day))
        commitment = number(inputs.get('fund_commitment', fund, day))
        ceiling = min(released, commitment) if commitment is not None else released
        spent = sum(item['cost'] for item in tables['purchases'] if equal(item['fund'], fund) and inputs.date(item['date']) <= day)
        # An exact existing record is not a second expense.
        existing = any(all(key in item and equal(item[key], value) for key, value in row.items()) for item in tables['purchases'])
        total = spent if existing else spent + cost
        if total > ceiling + 1e-8:
            problems.append(builtin(proposal, 'The proposed spending exceeds the donor cash released by that date.', total, ceiling,
                                    pool['source_ids'], property='released_cash'))
    return problems


def check_action(proposal, target, row, inputs, engine, current, tables, day):
    problems = []
    if target == 'trips':
        problems.extend(trip_checks(proposal, row, inputs, current, tables, day))
    if target == 'transfers':
        row['action'] = 'transfer'
        accounts = [entry for entry in tables['funds'] if any(equal(entry['fund'], row.get(key)) for key in ('from_fund', 'to_fund'))]
        if accounts and any('all' not in strings(inputs.get('permitted_categories', entry['fund'], day)) for entry in accounts):
            problems.append(builtin(proposal, 'Restricted donor funds cannot be transferred without a binding authorization from the fund owner.',
                                    row, 'restricted fund purposes', [source for entry in accounts for source in entry['source_ids']], property='restricted_fund_transfer'))
    if target in {'camps', 'camp_schedule'} and isinstance(row.get('camp'), str):
        requested = number(row.get('population'))
        capacity = number(inputs.get('camp_capacity', row['camp'], day))
        if requested is not None and capacity is not None and requested > capacity:
            problems.append(builtin(proposal, 'The requested occupancy exceeds camp capacity.', requested, capacity,
                                    inputs.sources('camp_capacity', entity=row['camp'], day=day), property='camp_capacity'))
    if target == 'assignments':
        problems.extend(assignment_checks(proposal, row, inputs, tables))
    if target == 'purchases':
        problems.extend(purchase_checks(proposal, row, inputs, tables, day))
    existing = next((item for item in tables.get(target, []) if row and all(key in item and equal(item[key], value) for key, value in row.items())), None)
    # Avoid double counting an identical scheduled operation under aggregate rules.
    context = tables if existing is None else tables | {target: [item for item in tables[target] if item is not existing]}
    problems.extend(engine.candidate(target, row, context))
    return problems, existing


def evaluate_proposals(claims: list[dict], incoming: set[str], previous: dict | None, candidate: dict | None,
                       deadline: float) -> list[dict]:
    current = candidate or previous or {}
    tables = plan_tables(current)
    inputs = Inputs(claims, deadline)
    engine = ConstraintEngine(inputs)
    decisions = []
    for proposal in claims:
        if proposal['claim_type'] != 'proposal' or proposal['source_id'] not in incoming:
            continue
        inputs.check()
        if proposal.get('grounded') is False:
            proposal.update(status='unresolved', reason='The extracted source quotation could not be verified.', checks=[], affected_areas=[proposal['area']])
            decisions.append(proposal)
            continue
        action = proposal['action'].strip().casefold().replace(' ', '_')
        row = dict(proposal['record'])
        provided = row.pop('target', None)
        target = action if action in COLLECTIONS else ACTION_TARGETS.get(action)
        if target is None and isinstance(provided, str):
            label = provided.strip().casefold().replace(' ', '_')
            target = label if label in COLLECTIONS else ACTION_TARGETS.get(label)
        if target is None:
            target = ACTION_TARGETS.get(action.partition('_')[0])
        value = row.get('date')
        if isinstance(value, str):
            value = effective_date(value, proposal.get('sent') or proposal.get('inferred_date'))
        constraint_day = inputs.date(value)
        problems = []
        if not target:
            proposal.update(status='unresolved', reason='The action does not identify a supported plan record.')
        else:
            dates = [constraint_day] if constraint_day else inputs.days() or [None]
            results = []
            for day in dates:
                inputs.check()
                probe = dict(row)
                if day is not None:
                    probe['date'] = inputs.label(day)
                checks, existing = check_action(proposal, target, probe, inputs, engine, current, tables, day)
                results.append((day, probe, checks, existing))
            # An undated instruction is rejected only when it is prohibited on every
            # possible operation day. No date is invented for acceptance.
            all_blocked = all(any(issue['status'] == 'violation' for issue in checks) for _, _, checks, _ in results)
            for day, probe, checks, existing in results:
                for issue in checks:
                    issue = dict(issue)
                    if day is not None:
                        issue.setdefault('evaluated_date', inputs.label(day))
                    if not constraint_day and not all_blocked and issue['status'] == 'violation':
                        issue['status'] = 'unresolved'
                        issue['reason'] += ' The proposal date is unconfirmed.'
                    problems.append(issue)
            if all_blocked:
                proposal.update(status='rejected', reason=next(issue['reason'] for issue in problems if issue['status'] == 'violation'))
            elif constraint_day and not problems and results[0][3] is not None and target != 'transfers' and current.get('areas', {}).get(COLLECTIONS[target], {}).get('status') != 'held':
                proposal.update(status='accepted', reason='The request matches a funded, scheduled record in the validated plan.')
            else:
                proposal.update(status='unresolved', reason='The requested action lacks confirmation as a safe, funded plan record.')
            proposal['evaluated_record'] = results[0][1] if constraint_day else row
            proposal['date_basis'] = 'Source date' if constraint_day else 'Undated; checked each operation day without scheduling an action.'
        proposal['checks'] = problems
        proposal['affected_areas'] = sorted({proposal['area'], COLLECTIONS[target]} & set(AREAS)) if target else [proposal['area']]
        decisions.append(proposal)
    return decisions
