import re
from collections import deque

from backend.planners.inputs import AREAS, COLLECTIONS, Inputs, clock, number, strings
from backend.services.resolution import name_key, vehicle_kind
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
    changed = list((before | after)[key] for key in sorted(before.keys() ^ after.keys()))
    direct = set()
    staff = bool(changed)
    for row in changed:
        target = row.get('target')
        area = COLLECTIONS.get(target, row['area'])
        if row['property'] in PERSONNEL or target in {'assignments', 'slots', 'appointments'}:
            direct.update({'medical', 'shifts'})
        else:
            direct.add(area)
            staff &= area == 'shifts'
        if row['claim_type'] == 'constraint' and row['operator'] == 'dependency' and isinstance(row['value'], dict):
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
                                inputs.sources('closed_route', entity=route, day=day)))
    cargo = number(row.get('cargo_kg', row.get('weight_kg', row.get('load_kg'))))
    kind = row.get('vehicle_kind')
    vehicle = row.get('vehicle')
    if isinstance(kind, str):
        kind = row['vehicle_kind'] = vehicle_kind(kind)
    item = row.get('item') or row.get('cargo_item') or row.get('cargo')
    if isinstance(item, str):
        row['item'] = 'ration' if name_key(item) in {'ration', 'rations'} else item
    matched = [entry for entry in tables['vehicles'] if (not kind or equal(entry['vehicle_kind'], kind)) and
               (not vehicle or equal(entry['vehicle'], vehicle) or equal(entry['vehicle_kind'], vehicle))]
    if matched and all(entry['available'] == 0 for entry in matched):
        problems.append(builtin(proposal, 'The requested vehicle type is confirmed unavailable.', vehicle or kind, 0,
                                [source for entry in matched for source in entry['source_ids']]))
    candidates = [entry for entry in matched if entry['capacity_kg']]
    scope = row.get('cargo_scope', row.get('quantity_scope'))
    if not scope and re.search(r'\b(?:whole|all|entire|full|poora|saara)\b[^.!?]{0,55}\b(?:month|week|operation|period|ration|rations|mahina)\b',
                               proposal['evidence'], re.IGNORECASE):
        scope = 'whole stated period'
        row['cargo_scope'] = scope
    if scope and not row.get('item') and re.search(r'\brations?\b', proposal['evidence'], re.IGNORECASE):
        row['item'] = 'ration'
    scoped_ration = isinstance(scope, str) and ('ration' in scope.casefold() or equal(row.get('item'), 'ration'))
    if cargo is None and scoped_ration:
        area = plan.get('areas', {}).get('food', {}).get('summary', {})
        if any(word in scope.casefold() for word in ('operation', 'whole', 'all', 'month', 'entire', 'period')):
            cargo = number(area.get('required_kg'))
    if cargo is not None:
        row['cargo_kg'] = cargo
    if cargo is not None and candidates:
        capacity = max(entry['capacity_kg'] for entry in candidates)
        compatible = [entry for entry in candidates if entry['capacity_kg'] >= cargo]
        if not compatible:
            problems.append(builtin(proposal, 'The requested single trip exceeds the confirmed vehicle payload limit.',
                                    cargo, capacity, [source for entry in candidates for source in entry['source_ids']],
                                    measurement='kg', lower_bound=scoped_ration and number(proposal['record'].get('cargo_kg')) is None))
        else:
            candidate_caps = compatible[0]['capabilities']
            if all(entry['capabilities'] == candidate_caps for entry in compatible):
                row.setdefault('capabilities', candidate_caps)
    camp = row.get('camp')
    if isinstance(camp, str):
        kinds = strings(inputs.get('allowed_vehicle_kinds', camp, day))
        if kinds and kind and not any(equal(kind, permitted) for permitted in kinds):
            problems.append(builtin(proposal, 'Destination access excludes the proposed vehicle type.', kind, kinds,
                                    inputs.sources('allowed_vehicle_kinds', entity=camp, day=day)))
    return problems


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
            proposal.update(status='unresolved', reason='The extracted source quotation could not be verified.', checks=[])
            decisions.append(proposal)
            continue
        action = proposal['action'].strip().casefold().replace(' ', '_')
        row = dict(proposal['record'])
        provided = row.get('target')
        target = action if action in COLLECTIONS else ACTION_TARGETS.get(action)
        if target is None and isinstance(provided, str):
            label = provided.strip().casefold().replace(' ', '_')
            target = label if label in COLLECTIONS else ACTION_TARGETS.get(label)
        if target is None:
            target = ACTION_TARGETS.get(action.partition('_')[0])
        constraint_day = inputs.date(row.get('date'))
        day = constraint_day or (inputs.days()[0] if inputs.days() else None)
        problems = []
        if not target:
            proposal.update(status='unresolved', reason='The action does not identify a supported plan record.')
        else:
            if target == 'trips':
                problems.extend(trip_checks(proposal, row, inputs, current, tables, day))
            if target == 'transfers':
                row['action'] = 'transfer'
                explicit = [rule for rule in engine.rules if rule['target'] == 'transfers' and rule['hardness'] == 'hard']
                if not explicit and not row.get('authorization'):
                    accounts = [entry for entry in tables['funds'] if entry['fund'] in (row.get('from_fund'), row.get('to_fund'))]
                    if accounts and any('all' not in entry['categories'] for entry in accounts):
                        problems.append(builtin(proposal, 'Named restricted accounts have no documented transfer authorization.',
                                                row, 'explicit authorization', [source for entry in accounts for source in entry['source_ids']]))
            if target == 'camps' and isinstance(row.get('camp'), str):
                requested = number(row.get('population'))
                for camp in tables['camps']:
                    if equal(camp['camp'], row['camp']) and requested is not None and camp['capacity'] is not None and requested > camp['capacity']:
                        problems.append(builtin(proposal, 'The requested occupancy exceeds camp capacity.', requested, camp['capacity'], camp['source_ids']))
            if target == 'assignments':
                start, end = clock(row.get('start')), clock(row.get('end'))
                if None not in (start, end) and end > start:
                    row['hours'] = (end - start) / 60
                    worker = row.get('worker')
                    for assignment in tables['assignments']:
                        if row.get('date') != assignment['date'] or not equal(worker, assignment['worker']):
                            continue
                        if row.get('start') == assignment['start'] and row.get('end') == assignment['end'] and equal(row.get('camp'), assignment['camp']):
                            continue
                        existing_start, existing_end = clock(assignment['start']), clock(assignment['end'])
                        if None not in (existing_start, existing_end) and start < existing_end and existing_start < end:
                            problems.append(builtin(proposal, 'The worker already has an overlapping assignment.', row, assignment,
                                                    assignment['source_ids']))
            if target == 'purchases' and row.get('fund') and row.get('category'):
                for pool in tables['funds']:
                    if equal(pool['fund'], row['fund']) and row['category'] not in pool['categories'] and 'all' not in pool['categories']:
                        problems.append(builtin(proposal, 'This donor fund cannot pay for the proposed category.',
                                                row['category'], pool['categories'], pool['source_ids']))
            problems.extend(engine.candidate(target, row, tables))
            if any(problem['status'] == 'violation' for problem in problems):
                proposal.update(status='rejected', reason=next(problem['reason'] for problem in problems if problem['status'] == 'violation'))
            elif not problems and target != 'transfers' and any(
                all(key in existing and equal(existing[key], value) for key, value in row.items())
                for existing in tables.get(target, [])
            ) and row and constraint_day is not None:
                proposal.update(status='accepted', reason='The request matches a funded, scheduled record in the validated plan.')
            else:
                proposal.update(status='unresolved', reason='The requested action lacks confirmation as a safe, funded plan record.')
        proposal['checks'] = problems
        proposal['affected_areas'] = sorted({proposal['area'], COLLECTIONS[target]} & set(AREAS)) if target else [proposal['area']]
        decisions.append(proposal)
    return decisions
