from collections import Counter
from math import ceil

from backend.planners.inputs import Inputs, Plan, integer, number, strings
from backend.services.resolution import name_key, vehicle_kind


def equipment(value) -> list[str]:
    reported = {name_key(item).replace('-', '_').replace(' ', '_') for item in strings(value)}
    if {'generator', 'cold_box'}.issubset(reported):
        reported.add('powered_cold_box')
    if 'powered_cold_box' in reported:
        reported.add('cold_box')
    return sorted(reported)


class Fleet:
    def __init__(self, inputs: Inputs, plan: Plan, engine):
        self.inputs, self.plan, self.engine = inputs, plan, engine
        self.used = Counter()
        self.names = inputs.entities('vehicle_capacity_kg', 'vehicle_count', 'vehicle_kind')
        self.first = plan.days[0] if plan.days else None
        for name in self.names:
            vehicle = self.vehicle(name, self.first)
            plan.rows('vehicles').append(vehicle)
            if vehicle['capacity_kg'] is None or vehicle['available'] is None:
                plan.shortage('transport', 'Vehicle capacity or availability is unconfirmed.', vehicle=name,
                              source_ids=vehicle['source_ids'])

    def vehicle(self, name: str, day) -> dict:
        described = self.inputs.get('vehicle_kind', name, day, name)
        return {'vehicle': name, 'vehicle_kind': vehicle_kind(described) if isinstance(described, str) else None,
                'capacity_kg': number(self.inputs.get('vehicle_capacity_kg', name, day)),
                'available': integer(self.inputs.get('vehicle_count', name, day)),
                'cost': number(self.inputs.get('vehicle_trip_cost', name, day)),
                'capabilities': equipment(self.inputs.get('vehicle_capabilities', name, day)),
                'routes': strings(self.inputs.get('vehicle_routes', name, day)),
                'trips_per_vehicle_day': integer(self.inputs.get('vehicle_trips_per_day', name, day), 1),
                'source_ids': self.inputs.sources('vehicle_capacity_kg', 'vehicle_count', 'vehicle_trip_cost',
                                                  'vehicle_kind', 'vehicle_capabilities', 'vehicle_routes',
                                                  'vehicle_trips_per_day', entity=name, day=day)}

    def routes(self, camp: str, day) -> list[str | None]:
        options = strings(self.inputs.get('route_options', camp, day))
        if not options:
            # An explicit empty route list is different from an unreported route.
            return [] if self.inputs.selected('route_options', camp, day) else [None]
        return [route for route in options if self.inputs.get('closed_route', route, day) is not True]

    def allowed_kinds(self, camp: str, day) -> list[str] | None:
        # None means no restriction; [] means no vehicle satisfies all restrictions.
        declared = self.inputs.selected('allowed_vehicle_kinds', camp, day)
        kinds = {vehicle_kind(kind) for kind in strings(declared['value'])} if declared else None
        test_row = {'camp': camp, 'date': self.inputs.label(day)}
        for rule in self.engine.rules:
            if (rule['target'] == 'trips' and rule['property'] == 'vehicle_kind'
                and rule['operator'] == 'allowed' and rule['hardness'] == 'hard'
                and self.engine.applies(rule, test_row)):
                allowed = {vehicle_kind(kind) for kind in strings(rule['value'])}
                kinds = allowed if kinds is None else kinds & allowed
        return None if kinds is None else sorted(kinds)

    def record(self, row: dict):
        self.plan.rows('trips').append(row)
        if row['vehicle'] is not None:
            self.used[(row['date'], row['vehicle'])] += 1

    def candidates(self, item: str, category: str, camp: str, day, cargo: float, capabilities: list[str], *, supplier=None):
        routes = self.routes(camp, day)
        kinds = self.allowed_kinds(camp, day)
        route_ids = [source for route in routes if route for source in self.inputs.sources('closed_route', entity=route, day=day)]
        route_ids += self.inputs.sources('route_options', 'allowed_vehicle_kinds', entity=camp, day=day)
        route_ids += [rule['id'] for rule in self.engine.rules if rule['target'] == 'trips'
                      and rule['property'] in {'route', 'vehicle_kind'} and self.engine.applies(rule, {'camp': camp, 'date': self.inputs.label(day), 'item': item, 'category': category})]
        base = {'item': item, 'category': category, 'camp': camp, 'date': self.inputs.label(day),
                'required_capabilities': capabilities, 'source_ids': route_ids}
        if supplier and kinds is None and not capabilities:
            destinations = strings(self.inputs.get('delivers_to', supplier, day))
            if (not self.inputs.selected('delivers_to', supplier, day) or any(name_key(camp) == name_key(name) for name in destinations)) and routes:
                yield base | {'mode': 'supplier', 'supplier': supplier, 'vehicle': None, 'vehicle_kind': 'supplier',
                              'route': routes[0], 'route_verified': routes[0] is not None, 'cost': 0,
                              'cargo_kg': cargo, 'capacity_kg': None, 'capabilities': [], 'vehicle_count': 0,
                              'rule': 'Use confirmed free supplier delivery; verify the route before dispatch.'}
        vehicles = [self.vehicle(name, day) for name in self.names]
        vehicles.sort(key=lambda row: (row['cost'] / row['capacity_kg'] if row['capacity_kg'] and row['cost'] is not None else float('inf'),
                                       -(row['capacity_kg'] or 0), name_key(row['vehicle'])))
        for vehicle in vehicles:
            if not vehicle['capacity_kg'] or not vehicle['available'] or vehicle['cost'] is None:
                continue
            used = self.used[(base['date'], vehicle['vehicle'])]
            if used >= vehicle['available'] * vehicle['trips_per_vehicle_day']:
                continue
            if kinds is not None and name_key(vehicle['vehicle_kind'] or '') not in {name_key(kind) for kind in kinds}:
                continue
            if not {name_key(value) for value in capabilities}.issubset({name_key(value) for value in vehicle['capabilities']}):
                continue
            for route in routes:
                if vehicle['routes'] and not any(route is not None and name_key(route) == name_key(allowed) for allowed in vehicle['routes']):
                    continue
                yield base | {'mode': 'fleet', 'vehicle': vehicle['vehicle'], 'vehicle_kind': vehicle['vehicle_kind'],
                              'vehicle_id': f'{vehicle["vehicle"]} #{used % vehicle["available"] + 1}',
                              'route': route, 'route_verified': route is not None, 'cost': vehicle['cost'],
                              'capacity_kg': vehicle['capacity_kg'], 'cargo_kg': min(cargo, vehicle['capacity_kg']),
                              'capabilities': vehicle['capabilities'], 'source_ids': sorted(set(route_ids + vehicle['source_ids'])),
                              'rule': 'Match cargo weight, vehicle availability, route access and required equipment.'}

    def finish(self, food_demand: float | None):
        own = [row for row in self.plan.rows('trips') if row['mode'] == 'fleet']
        for fact in self.inputs.facts:
            if fact['property'] in {'closed_route', 'allowed_vehicle_kinds', 'vehicle_routes'}:
                self.plan.rows('route_restrictions').append({'property': fact['property'], 'entity': fact['entity'],
                    'value': fact['value'], 'effective': fact['effective'], 'source_ids': [fact['id']], 'evidence': fact['evidence']})
        for rule in self.engine.rules:
            if rule['target'] == 'trips' and rule['property'] in {'route', 'vehicle_kind'}:
                self.plan.rows('route_restrictions').append({'property': rule['property'], 'entity': rule['entity'],
                    'operator': rule['operator'], 'value': rule['value'], 'effective': rule['effective'],
                    'source_ids': [rule['id']], 'evidence': rule['evidence']})
        for vehicle in self.plan.rows('vehicles'):
            capacity = vehicle['capacity_kg']
            if capacity:
                trips = ceil(food_demand / capacity) if food_demand is not None else None
                self.plan.rows('fleet_requirements').append({
                    'vehicle': vehicle['vehicle'], 'kind': vehicle['vehicle_kind'], 'available': vehicle['available'],
                    'total_ration_kg': food_demand, 'theoretical_full_load_trips': trips,
                    'vehicles_if_all_trips_same_day': ceil(trips / vehicle['trips_per_vehicle_day'])
                    if trips is not None and vehicle['trips_per_vehicle_day'] else None,
                    'basis': 'Capacity comparison before destination restrictions and supplier delivery.',
                    'source_ids': vehicle['source_ids'],
                })
        self.plan.summary('transport', vehicles=sum(row['available'] or 0 for row in self.plan.rows('vehicles')),
                          paid_trips=len(own), vehicles_assigned=len({row['vehicle_id'] for row in own}),
                          supplier_deliveries=len(self.plan.rows('trips')) - len(own),
                          awaiting_route_confirmation=sum(not row['route_verified'] for row in self.plan.rows('trips')),
                          paid_cost=sum(row['cost'] for row in own))
        if any(not row['route_verified'] for row in self.plan.rows('trips')):
            self.plan.shortage('transport', 'Some routes are unspecified. Confirm a safe route before dispatch.',
                               trips=sum(not row['route_verified'] for row in self.plan.rows('trips')))


def deliver(*, plan: Plan, fleet: Fleet, ledger, engine, tables: dict, day, camp: str, item: str,
            category: str, required: float, ready_stock: float, price: float | None, unit_kg: float,
            capabilities: list[str], source_ids: list[str], supplier: str | None = None, whole_units=False,
            destination_table: str | None = None, destination_record: dict | None = None,
            purchase_limit: float | None = None) -> dict:
    remaining, stock, bought, landed, spent = required, ready_stock, 0, 0, 0
    if unit_kg <= 0:
        raise ValueError('Cargo unit weight must be positive.')
    scale = 1 if whole_units else 1000
    while remaining > 1e-8:
        plan.inputs.check()
        progressed = False
        for trip in fleet.candidates(item, category, camp, day, remaining * unit_kg, capabilities,
                                     supplier=supplier if stock <= 1e-8 else None):
            high = int((min(remaining, trip['cargo_kg'] / unit_kg, remaining if price is not None else stock) + 1e-9) * scale)
            if purchase_limit is not None:
                high = min(high, int((stock + max(0, purchase_limit - bought) + 1e-9) * scale))
            low, selected = 0, None
            first_probe = True
            while low < high:
                plan.inputs.check()
                quantized = high if first_probe else (low + high + 1) // 2
                first_probe = False
                amount = quantized / scale
                buy = max(0, amount - stock)
                row = trip | {'cargo_kg': round(amount * unit_kg, 8), 'quantity': amount,
                              'source_ids': sorted(set(source_ids + trip['source_ids']))}
                costs = []
                if buy and price is not None:
                    costs.append({'category': category, 'item': item, 'camp': camp, 'quantity': buy,
                                  'cost': buy * price, 'source_ids': row['source_ids']})
                if trip['cost']:
                    costs.append({'category': 'transport', 'item': item, 'camp': camp, 'quantity': 1,
                                  'cost': trip['cost'], 'source_ids': row['source_ids']})
                proposed_delivery = (destination_record or {}) | {
                    'delivered_kg': round((destination_record or {}).get('delivered_before', 0) + landed + amount, 8),
                    'delivered': (destination_record or {}).get('delivered_before', 0) + landed + amount,
                }
                quote = None if engine.candidate('trips', row, tables, partial=True) or (
                    destination_table and engine.candidate(destination_table, proposed_delivery, tables, partial=True)
                ) else ledger.quote(costs, day, tables)
                if quote is None:
                    high = quantized - 1
                else:
                    low, selected = quantized, (row, quote, buy, amount)
            if selected is None:
                continue
            row, quote, buy, amount = selected
            fleet.record(row)
            ledger.record(quote, day)
            stock = max(0, stock - (amount - buy))
            bought += buy
            landed += amount
            remaining = max(0, required - landed)
            spent += sum(expense['cost'] for _, _, expense in quote if expense['category'] == category)
            progressed = True
            break
        if not progressed:
            break
    if remaining > 1e-8:
        plan.shortage('transport', 'Confirmed access, equipment, fleet capacity or funding cannot meet the delivery.',
                      camp=camp, item=item, date=plan.inputs.label(day), kg=round(remaining * unit_kg, 8), source_ids=source_ids)
    return {'delivered': round(landed, 8), 'stock': round(stock, 8), 'bought': round(bought, 8),
            'unmet': round(remaining, 8), 'procurement_cost': round(spent, 2)}
