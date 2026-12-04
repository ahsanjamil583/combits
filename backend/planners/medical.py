from math import ceil

from backend.planners.inputs import Inputs, Plan, clock, hhmm, integer, number, strings
from backend.planners.transport import deliver
from backend.services.resolution import name_key


def supplies(inputs: Inputs, plan: Plan, day, camps: list[dict], fleet, ledger, engine, tables):
    names = inputs.entities('medicine_price', 'units_per_person', 'units_per_family', 'medicine_quantity', 'medicine_capabilities')
    for name in names:
        inputs.check()
        rate = number(inputs.get('units_per_person', name, day))
        family_rate = number(inputs.get('units_per_family', name, day))
        quantity = integer(inputs.get('medicine_quantity', name, day))
        price = number(inputs.get('medicine_price', name, day))
        unit_weight = number(inputs.get('cargo_unit_weight_kg', name, day))
        total_weight = number(inputs.get('cargo_weight_kg', name, day))
        capabilities = strings(inputs.get('medicine_capabilities', name, day))
        for rule in inputs.rules:
            if rule['target'] == 'trips' and rule['property'] == 'capabilities' and rule['operator'] == 'requires':
                probe = {'item': name, 'category': 'medical', 'date': inputs.label(day)}
                if engine.applies(rule, probe):
                    capabilities = sorted(set(capabilities + strings(rule['value'])))
        ids = inputs.sources('medicine_price', 'units_per_person', 'units_per_family', 'medicine_quantity',
                             'medicine_capabilities', 'medicine_stock', 'cargo_unit_weight_kg', 'cargo_weight_kg', entity=name, day=day)
        shelter = plan.sections['shelter']['summary']
        if quantity is None and (rate is not None and shelter.get('population') is not None or
                                 family_rate is not None and shelter.get('families') is not None):
            quantity = ceil(max((shelter.get('population') or 0) * (rate or 0), (shelter.get('families') or 0) * (family_rate or 0)))
        if unit_weight is None and total_weight is not None and quantity:
            unit_weight = total_weight / quantity
        stock = integer(inputs.get('medicine_stock', name, day), 0)
        remaining = quantity
        total_delivered = 0
        total_cost = 0
        if quantity is None:
            plan.shortage('medical', 'Medicine quantity or patient count is unknown.', item=name, source_ids=ids)
        elif not unit_weight and quantity:
            plan.shortage('medical', 'No confirmed cargo weight. Medicine dispatch is held.', item=name, quantity=quantity, source_ids=ids)
        if unit_weight and quantity:
            for camp in camps:
                by_rate = (rate is not None or family_rate is not None)
                demand = ceil(max(camp['population'] * (rate or 0), camp['families'] * (family_rate or 0))) if by_rate else 0
                if not by_rate:
                    assigned = [row for row in inputs.rows('medicine_quantity', name, day)
                                if name_key(str(row['scope'].get('camp', ''))) == name_key(camp['camp'])]
                    demand = sum(integer(row['value'], 0) for row in assigned)
                required = min(remaining, demand)
                if not required:
                    continue
                row = {'item': name, 'camp': camp['camp'], 'date': inputs.label(day), 'required': required,
                       'required_capabilities': capabilities, 'source_ids': sorted(set(ids + camp['source_ids']))}
                landed = deliver(plan=plan, fleet=fleet, ledger=ledger, engine=engine, tables=tables, day=day,
                                 camp=camp['camp'], item=name, category='medical', required=required, ready_stock=stock,
                                 price=price, unit_kg=unit_weight, capabilities=capabilities, source_ids=row['source_ids'],
                                 whole_units=True, destination_table='medical_deliveries', destination_record=row)
                total_delivered += landed['delivered']
                remaining -= required
                stock = landed['stock']
                total_cost += landed['procurement_cost']
                plan.rows('medical_deliveries').append(row | {'delivered': landed['delivered'], 'unmet': landed['unmet']})
        plan.rows('medicines').append({'item': name, 'required': quantity, 'delivered': total_delivered,
                                        'unit_price': price, 'unit_weight_kg': unit_weight,
                                        'estimated_required_cost': None if quantity is None or price is None else round(quantity * price, 2),
                                        'procurement_cost': round(total_cost, 2), 'remaining_stock': stock,
                                        'required_capabilities': capabilities, 'source_ids': ids})
        if quantity is not None and quantity > total_delivered:
            plan.shortage('medical', 'Medicine delivery remains unconfirmed or unmet.', item=name,
                          quantity=quantity - total_delivered, source_ids=ids)


def doctors(inputs: Inputs, plan: Plan, day, camps: list[dict], engine, tables: dict):
    occupied = {row['worker'] for row in plan.rows('assignments') if row['date'] == inputs.label(day)}
    scheduled = set()
    clinicians = inputs.entities('doctor_available_from', 'doctor_available_until', 'doctor_available_dates', 'doctor_camps')
    assignments = plan.rows('assignments')
    for doctor in clinicians:
        inputs.check()
        dates = strings(inputs.get('doctor_available_dates', doctor, day))
        allowed = strings(inputs.get('doctor_camps', doctor, day))
        if doctor in occupied or dates and day not in {inputs.date(value) for value in dates}:
            continue
        start = clock(inputs.get('doctor_available_from', doctor, day))
        end = clock(inputs.get('doctor_available_until', doctor, day))
        ids = inputs.sources('doctor_available_from', 'doctor_available_until', 'doctor_available_dates', 'doctor_camps', 'doctor_max_hours', entity=doctor, day=day)
        maximum = number(inputs.get('doctor_max_hours', doctor, day), number(inputs.get('worker_max_hours', '', day)))
        doctor_row = {'worker': doctor, 'role': 'doctor', 'date': inputs.label(day), 'source_ids': ids,
                      'available_from': hhmm(start) if start is not None else None,
                      'available_until': hhmm(end) if end is not None else None}
        candidates = []
        for camp in camps:
            name = camp['camp']
            if name in scheduled or (allowed and name_key(name) not in {name_key(value) for value in allowed}):
                continue
            open_at = clock(inputs.get('camp_open', name, day, inputs.get('camp_open', '', day)))
            close_at = clock(inputs.get('camp_close', name, day, inputs.get('camp_close', '', day)))
            starts = [time for time in (start, open_at) if time is not None]
            ends = [time for time in (end, close_at) if time is not None]
            if not starts or not ends:
                continue
            since, until = max(starts), min(ends)
            if maximum is not None:
                until = min(until, since + int(maximum * 60))
            if since < until:
                candidates.append((name, since, until))
        if candidates and not allowed:
            offset = plan.days.index(day) % len(candidates)
            candidates = candidates[offset:] + candidates[:offset]
        for name, since, until in candidates:
            row = doctor_row | {'camp': name, 'start': hhmm(since), 'end': hhmm(until), 'hours': round((until - since) / 60, 8),
                                'rule': 'Intersect stated availability with camp opening and applicable working-hour limits.'}
            if engine.candidate('assignments', row, tables, partial=True) or engine.candidate('appointments', row, tables, partial=True):
                continue
            assignments.append(row)
            plan.rows('appointments').append(row | {'status': 'scheduled'})
            scheduled.add(name)
            break
        else:
            plan.rows('appointments').append(doctor_row | {'status': 'availability only'})
            plan.shortage('medical', 'No compatible doctor assignment or complete availability window.', worker=doctor,
                          date=inputs.label(day), source_ids=ids)
    for camp in camps:
        if camp['population'] and camp['camp'] not in scheduled:
            plan.shortage('medical', 'No scheduled doctor at this camp on this day.', camp=camp['camp'], date=inputs.label(day))
