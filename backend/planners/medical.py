from collections import defaultdict
from math import ceil

from backend.planners.inputs import Inputs, Plan, clock, hhmm, integer, number, strings
from backend.planners.transport import deliver, equipment
from backend.planners.inventory import Inventory
from backend.services.resolution import AUTHORITY, name_key, source_order


class Medicines:
    def __init__(self, inputs: Inputs, plan: Plan):
        self.inputs, self.plan = inputs, plan
        self.names = inputs.entities('medicine_price', 'units_per_person', 'units_per_family', 'medicine_quantity', 'medicine_capabilities', 'medicine_stock')
        self.landed = defaultdict(float)
        self.stock = defaultdict(float)
        self.cost = defaultdict(float)
        self.specs = {}
        self.inventory = defaultdict(Inventory)

    def day(self, day, camps: list[dict], fleet, ledger, engine, tables):
        for name in self.names:
            self.schedule(name, day, camps, fleet, ledger, engine, tables)

    def schedule(self, name: str, day, camps: list[dict], fleet, ledger, engine, tables):
        inputs, plan = self.inputs, self.plan
        inputs.check()
        rate = number(inputs.get('units_per_person', name, day))
        family_rate = number(inputs.get('units_per_family', name, day))
        demand_rows = inputs.rows('medicine_quantity', name, day)
        explicit = [row for row in demand_rows if not row['scope']]
        def rank(row):
            return (inputs.date(row.get('effective')) or day.min, AUTHORITY[row['authority']], source_order(row))
        quantity = integer(max(explicit, key=rank)['value']) if explicit else None
        scoped_demand = {}
        for row in sorted(demand_rows, key=rank):
            if row['scope'].get('camp'):
                scoped_demand[name_key(str(row['scope']['camp']))] = integer(row['value'], 0)
        if quantity is None and scoped_demand:
            quantity = sum(scoped_demand.values())
        price = number(inputs.get('medicine_price', name, day))
        unit_weight = number(inputs.get('cargo_unit_weight_kg', name, day))
        total_weight = number(inputs.get('cargo_weight_kg', name, day))
        capabilities = equipment(inputs.get('medicine_capabilities', name, day))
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
        self.stock[name] = self.inventory[name].refresh(inputs, 'medicine_stock', day, name, whole_units=True)
        self.specs[name] = {'item': name, 'required': quantity, 'unit_price': price, 'unit_weight_kg': unit_weight,
                            'estimated_required_cost': None if quantity is None or price is None else round(quantity * price, 2),
                            'required_capabilities': capabilities, 'source_ids': ids}
        if unit_weight and quantity:
            remaining = quantity
            for camp in camps:
                # Site-specific quantities govern. District-wide stock without a site split is
                # assigned by the documented camp priority and confirmed population.
                demand = (scoped_demand.get(name_key(camp['camp']), 0) if scoped_demand else
                          ceil(max(camp['population'] * (rate or 0), camp['families'] * (family_rate or 0)))
                          if rate is not None or family_rate is not None else camp['population'])
                allocated = min(remaining, demand)
                remaining -= allocated
                key = (name, camp['camp'])
                required = max(0, allocated - self.landed[key])
                if not required:
                    continue
                row = {'item': name, 'camp': camp['camp'], 'date': inputs.label(day), 'required': required,
                       'required_capabilities': capabilities, 'source_ids': sorted(set(ids + camp['source_ids']))}
                landed = deliver(plan=plan, fleet=fleet, ledger=ledger, engine=engine, tables=tables, day=day,
                                 camp=camp['camp'], item=name, category='medical', required=required, ready_stock=self.stock[name],
                                 price=price, unit_kg=unit_weight, capabilities=capabilities, source_ids=row['source_ids'],
                                 whole_units=True, destination_table='medical_deliveries', destination_record=row)
                self.landed[key] += landed['delivered']
                self.inventory[name].consume_to(landed['stock'])
                self.stock[name] = self.inventory[name].total
                self.cost[name] += landed['procurement_cost']
                plan.rows('medical_deliveries').append(row | {'delivered': landed['delivered'], 'unmet': landed['unmet']})

    def finish(self):
        for rule in self.inputs.rules:
            if rule['target'] == 'trips' and rule['property'] == 'capabilities' and rule['operator'] == 'requires' and (
                rule['area'] == 'medical' or rule['match'].get('item') or rule['match'].get('category') == 'medical'
            ):
                self.plan.rows('medical_restrictions').append({'item': rule['match'].get('item') or rule['entity'],
                    'required_capabilities': rule['value'], 'effective': rule['effective'], 'source_ids': [rule['id']],
                    'evidence': rule['evidence']})
        for name, entry in self.specs.items():
            delivered = sum(value for (item, _), value in self.landed.items() if item == name)
            self.plan.rows('medicines').append(entry | {'delivered': delivered, 'procurement_cost': round(self.cost[name], 2),
                                                       'remaining_stock': self.stock[name]})
            required = entry['required']
            if required is None or required > delivered:
                reason = ('Medicine quantity or patient count is unknown.' if required is None else
                          'No confirmed cargo weight. Medicine dispatch is held.' if not entry['unit_weight_kg'] else
                          'Medicine delivery remains unconfirmed or unmet.')
                self.plan.shortage('medical', reason, item=name, quantity=None if required is None else required - delivered,
                                   source_ids=entry['source_ids'])


def doctors(inputs: Inputs, plan: Plan, day, camps: list[dict], engine, tables: dict):
    occupied = {name_key(row['worker']) for row in plan.rows('assignments') if row['date'] == inputs.label(day) or row.get('end_date') == inputs.label(day)}
    scheduled = set()
    clinicians = inputs.entities('doctor_available_from', 'doctor_available_until', 'doctor_available_dates', 'doctor_camps')
    assignments = plan.rows('assignments')
    for doctor in clinicians:
        inputs.check()
        dates = strings(inputs.get('doctor_available_dates', doctor, day))
        allowed = strings(inputs.get('doctor_camps', doctor, day))
        if name_key(doctor) in occupied or dates and day not in {inputs.date(value) for value in dates}:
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
            if not camp['population'] or name in scheduled or (allowed and name_key(name) not in {name_key(value) for value in allowed}):
                continue
            open_at = clock(inputs.get('camp_open', name, day, inputs.get('camp_open', '', day)))
            close_at = clock(inputs.get('camp_close', name, day, inputs.get('camp_close', '', day)))
            starts = [time for time in (start, open_at) if time is not None]
            ends = [time for time in (end, close_at) if time is not None]
            if not starts or not ends:
                continue
            since, until = max(starts), min(ends)
            matched = [rule for rule in engine.rules if rule['target'] == 'assignments' and rule['property'] == 'hours'
                       and rule['operator'] in {'max', 'sum_max'} and rule['hardness'] == 'hard'
                       and engine.applies(rule, doctor_row | {'camp': name})]
            limits = [value for value in [maximum, *(number(rule['value']) for rule in matched)] if value is not None]
            if limits:
                until = min(until, since + int(min(limits) * 60))
                doctor_row['source_ids'] = sorted(set(doctor_row['source_ids'] + [rule['id'] for rule in matched]))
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
