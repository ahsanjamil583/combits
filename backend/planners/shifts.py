from collections import defaultdict
from datetime import timedelta
from math import ceil

from backend.planners.inputs import Inputs, Plan, clock, hhmm, integer, number, strings
from backend.services.resolution import name_key


def volunteers(inputs: Inputs, plan: Plan, day, camps: list[dict], engine, tables: dict):
    label = inputs.label(day)
    named = inputs.entities('volunteer_name', 'person_available_from', 'person_available_until', 'person_available_dates', 'person_camps')
    for row in inputs.rows('volunteer_name', day=day):
        for name in strings(row['value']):
            if name_key(name) not in {name_key(value) for value in named}:
                named.append(name)
    total = integer(inputs.get('volunteer_count', '', day))
    if total is not None and total < len(named):
        plan.shortage('shifts', 'Named roster exceeds the confirmed headcount. Confirm which volunteers are available.',
                      date=label, named=len(named), confirmed=total, source_ids=inputs.sources('volunteer_count', 'volunteer_name', day=day))
        named = []
        total = None
    anonymous = max(0, (total or 0) - len(named))
    ids = inputs.sources('volunteer_count', 'volunteer_name', 'worker_max_hours', day=day)
    if anonymous > 10000:
        plan.shortage('shifts', 'The staffing roster exceeds the scheduling capacity.', date=label, confirmed=anonymous, source_ids=ids)
        anonymous = 10000
    occupied = {name_key(name) for name in named}
    workers = [(name, False) for name in named]
    generated = 0
    while generated < anonymous:
        label_id = f'Volunteer {generated + 1:04}'
        generated += 1
        while name_key(label_id) in occupied:
            label_id += ' (planning ID)'
        workers.append((label_id, True))
    roster = []
    for worker, synthetic in workers:
        inputs.check()
        start = clock(inputs.get('person_available_from', worker, day))
        end = clock(inputs.get('person_available_until', worker, day))
        maximum = number(inputs.get('worker_max_hours', worker, day, inputs.get('worker_max_hours', '', day)))
        roster.append({'worker': worker, 'anonymous': synthetic, 'start': start, 'end': end, 'max': maximum,
                       'camps': {name_key(name) for name in strings(inputs.get('person_camps', worker, day))}})
    slots = []
    for camp in camps:
        inputs.check()
        name = camp['camp']
        start = clock(inputs.get('camp_open', name, day, inputs.get('camp_open', '', day)))
        end = clock(inputs.get('camp_close', name, day, inputs.get('camp_close', '', day)))
        length = number(inputs.get('shift_hours', name, day, inputs.get('shift_hours', '', day)))
        minimum = integer(inputs.get('shift_staff_min', name, day, inputs.get('shift_staff_min', '', day)))
        camp_ids = sorted(set(camp['source_ids'] + ids + inputs.sources('camp_open', 'camp_close', 'shift_hours', 'shift_staff_min', day=day)))
        if start is None or end is None or start == end or length is None or length == 0 or minimum is None:
            plan.shortage('shifts', 'Camp opening, shift length or staffing minimum is unspecified.', camp=name, date=label, source_ids=camp_ids)
            continue
        if end < start:
            end += 1440
        length_minutes = max(1, round(length * 60))
        for begin in range(start, end, length_minutes):
            finish = min(begin + length_minutes, end)
            start_day = day if begin < 1440 else type(day).fromordinal(day.toordinal() + 1)
            slot = {'camp': name, 'date': inputs.label(start_day), 'start': hhmm(begin % 1440),
                    'end': hhmm(finish if finish <= 1440 else finish % 1440),
                    'end_date': inputs.label(day + timedelta(days=1)) if begin < 1440 < finish else None,
                    'needed': minimum, 'hours': round((finish - begin) / 60, 8), 'source_ids': camp_ids}
            inputs.check()
            for rule in engine.rules:
                if (rule['target'] == 'slots' and rule['property'] == 'staff' and rule['operator'] == 'min'
                    and rule['hardness'] == 'hard' and engine.applies(rule, slot)):
                    slot['needed'] = max(slot['needed'], integer(rule['value'], slot['needed']))
                    slot['source_ids'] = sorted(set(slot['source_ids'] + [rule['id']]))
            slots.append((begin, finish, camp['priority'], slot))

    def eligible(worker, begin, finish, camp):
        return ((not worker['camps'] or name_key(camp) in worker['camps'])
                and (worker['start'] is None or begin >= worker['start'])
                and (worker['end'] is None or finish <= worker['end']))

    # Absolute intervals also include assignments made by a previous overnight shift.
    work = defaultdict(list)
    origin = day.toordinal() * 1440
    for row in plan.rows('assignments'):
        assigned_day = inputs.date(row.get('date'))
        existing_start, existing_end = clock(row.get('start')), clock(row.get('end'))
        if assigned_day is None or existing_start is None or existing_end is None:
            continue
        end_day = inputs.date(row.get('end_date')) or assigned_day
        first = assigned_day.toordinal() * 1440 + existing_start - origin
        last = end_day.toordinal() * 1440 + existing_end - origin
        if first < 2880 and last > 0:
            work[name_key(row['worker'])].append((first, last))

    def available_on(worker, begin, finish, taken):
        name = worker['worker']
        if any(begin < end and start < finish for start, end in taken):
            return False
        for offset in range(begin // 1440, (finish - 1) // 1440 + 1):
            actual_day = day + timedelta(days=offset)
            boundary = offset * 1440
            start, end = max(begin, boundary) - boundary, min(finish, boundary + 1440) - boundary
            dates = strings(inputs.get('person_available_dates', name, actual_day))
            if dates and actual_day not in {inputs.date(value) for value in dates}:
                return False
            opens = clock(inputs.get('person_available_from', name, actual_day))
            closes = clock(inputs.get('person_available_until', name, actual_day))
            if opens is not None and start < opens or closes is not None and end > closes:
                return False
            permitted = number(inputs.get('worker_max_hours', name, actual_day, inputs.get('worker_max_hours', '', actual_day)))
            used = sum(max(0, min(last, boundary + 1440) - max(first, boundary)) for first, last in taken)
            if permitted is not None and used + end - start > permitted * 60 + 1e-8:
                return False
            if permitted is None and used:
                return False
        return True

    slots.sort(key=lambda slot: (slot[0], -slot[2], sum(eligible(worker, slot[0], slot[1], slot[3]['camp']) for worker in roster)))
    for begin, finish, _, slot in slots:
        inputs.check()
        count = 0
        candidates = sorted(roster, key=lambda worker: (
            sum(end - start for start, end in work[name_key(worker['worker'])]),
            len(worker['camps']) or len(camps) + 1, worker['anonymous'], name_key(worker['worker']),
        ))
        for worker in candidates:
            inputs.check()
            if count >= slot['needed']:
                break
            name = worker['worker']
            if worker['camps'] and name_key(slot['camp']) not in worker['camps']:
                continue
            taken = work[name_key(name)]
            if not available_on(worker, begin, finish, taken):
                continue
            minutes = finish - begin
            row = {key: slot[key] for key in ('camp', 'date', 'start', 'end', 'end_date')}
            row.update(worker=name, role='volunteer', planning_id=worker['anonymous'], hours=round(minutes / 60, 8),
                       source_ids=sorted(set(slot['source_ids'] + inputs.sources('person_available_from', 'person_available_until',
                                                                               'person_available_dates', 'person_camps', 'worker_max_hours', entity=name, day=day))),
                       rule='Assign a distinct available volunteer within their daily working-hour and camp limits.')
            if engine.candidate('assignments', row, tables, partial=True):
                continue
            plan.rows('assignments').append(row)
            taken.append((begin, finish))
            count += 1
        plan.rows('slots').append(slot | {'staff': count, 'shortage': max(0, slot['needed'] - count)})
        if count < slot['needed']:
            plan.shortage('shifts', 'Staffing minimum is unmet.', camp=slot['camp'], date=slot['date'], start=slot['start'],
                          needed=slot['needed'], assigned=count, source_ids=slot['source_ids'])


def finish(plan: Plan):
    assignments = plan.rows('assignments')
    slots = plan.rows('slots')
    plan.summary('shifts', volunteers=len({row['worker'] for row in assignments if row['role'] == 'volunteer'}),
                 doctors=len({row['worker'] for row in assignments if row['role'] == 'doctor'}),
                 covered_shifts=sum(row['shortage'] == 0 for row in slots), total_shifts=len(slots),
                 unfilled_positions=sum(row['shortage'] for row in slots))
