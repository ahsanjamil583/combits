from backend.planners.inputs import Inputs, Plan, number
from backend.planners.transport import deliver
from backend.planners.inventory import Inventory


class Food:
    def __init__(self, inputs: Inputs, plan: Plan):
        self.inputs, self.plan = inputs, plan
        self.stock = 0
        self.inventory = Inventory()
        self.supplier_used = {}
        self.total_demand = 0
        self.missing_demand = False

    def day(self, day, camps: list[dict], fleet, ledger, engine, tables: dict):
        inputs, plan = self.inputs, self.plan
        label = inputs.label(day)
        by_family = number(inputs.get('ration_kg_per_family_day', day=day))
        by_person = number(inputs.get('ration_kg_per_person_day', day=day))
        status = plan.sections['shelter']['summary']
        family_count, population = status.get('families'), status.get('population')
        ids = inputs.sources('ration_kg_per_family_day', 'ration_kg_per_person_day', 'family_count', 'population',
                             'people_per_family', day=day)
        if (by_family is None or family_count is None) and (by_person is None or population is None):
            self.missing_demand = True
            plan.shortage('food', 'Ration rate or eligible population is missing.', date=label, source_ids=ids)
            return
        by_family = by_family if family_count is not None else None
        by_person = by_person if population is not None else None
        day_demand = max((family_count or 0) * (by_family or 0), (population or 0) * (by_person or 0))
        self.total_demand += day_demand
        self.stock = self.inventory.refresh(inputs, 'ration_stock', day)
        quotes = []
        for name in inputs.entities('ration_price'):
            price = number(inputs.get('ration_price', name, day))
            if price is not None:
                quotes.append((name, price, inputs.get('free_delivery', name, day) is True))
        price = number(inputs.get('ration_price', '', day))
        if price is not None:
            quotes.append(('', price, False))
        quotes.sort(key=lambda quote: (quote[1], not quote[2], quote[0].casefold()))
        plan.rows('procurement').extend({'date': label, 'supplier': supplier or None, 'price_per_kg': price,
                                         'free_delivery': free, 'status': 'quote',
                                         'source_ids': inputs.sources('ration_price', 'free_delivery', entity=supplier, day=day)}
                                        for supplier, price, free in quotes)
        required_at_camps = 0
        for camp in camps:
            inputs.check()
            required = max(camp['families'] * (by_family or 0), camp['population'] * (by_person or 0))
            required_at_camps += required
            landed = 0
            camp_ids = sorted(set(ids + camp['source_ids']))
            row = {'camp': camp['camp'], 'date': label, 'required_kg': required, 'source_ids': camp_ids,
                   'rule': 'Allocate rations by source rates. Serve higher-priority camps before using scarce stock or cash elsewhere.'}
            options = quotes or [('', None, False)]
            for supplier, unit_price, free in options:
                if landed >= required - 1e-8:
                    break
                supplier_ids = inputs.sources('ration_price', 'free_delivery', 'available_quantity', 'delivers_to', entity=supplier, day=day)
                limit_claim = inputs.selected('available_quantity', supplier, day)
                supplier_limit = number(limit_claim['value']) if limit_claim else None
                # An undated supply limit is for the operation, not replenished daily.
                daily_limit = limit_claim and str(limit_claim.get('scope', {}).get('period', '')).casefold() in {'day', 'daily', 'per_day'}
                limit_key = (supplier, limit_claim['id'], label if daily_limit else None) if limit_claim else None
                allowance = None if supplier_limit is None else max(0, supplier_limit - self.supplier_used.get(limit_key, 0))
                remaining = required - landed
                if supplier_limit is not None:
                    remaining = min(remaining, allowance + self.stock)
                if remaining <= 0:
                    continue
                shipped = deliver(plan=plan, fleet=fleet, ledger=ledger, engine=engine, tables=tables, day=day,
                                  camp=camp['camp'], item='ration', category='food', required=remaining, ready_stock=self.stock,
                                  price=unit_price, unit_kg=1, capabilities=[], source_ids=sorted(set(camp_ids + supplier_ids)),
                                  supplier=supplier if free and supplier else None,
                                  destination_table='distributions', destination_record=row | {'delivered_before': landed},
                                  purchase_limit=allowance)
                landed += shipped['delivered']
                self.inventory.consume_to(shipped['stock'])
                self.stock = self.inventory.total
                if limit_key is not None:
                    self.supplier_used[limit_key] = self.supplier_used.get(limit_key, 0) + shipped['bought']
                if shipped['bought']:
                    plan.rows('procurement').append({'date': label, 'supplier': supplier or None, 'camp': camp['camp'],
                                                      'price_per_kg': unit_price, 'purchased_kg': shipped['bought'],
                                                      'cost': shipped['procurement_cost'], 'status': 'scheduled', 'source_ids': supplier_ids})
            missing = max(0, required - landed)
            plan.rows('distributions').append(row | {'delivered_kg': round(landed, 8), 'unmet_kg': round(missing, 8),
                                                       'remaining_stock_kg': self.stock})
            if missing > 1e-8:
                plan.shortage('food', 'Rations remain unmet after applying funding and delivery limits.',
                              camp=camp['camp'], date=label, kg=round(missing, 8), source_ids=camp_ids)
        if day_demand > required_at_camps:
            plan.shortage('food', 'People without a camp allocation have no confirmed ration delivery location.',
                          date=label, kg=day_demand - required_at_camps, source_ids=ids)

    def finish(self):
        distributions = self.plan.rows('distributions')
        landed = round(sum(row['delivered_kg'] for row in distributions), 8)
        demand = None if self.missing_demand or not self.plan.days else round(self.total_demand, 8)
        self.plan.summary('food', required_kg=demand, delivered_kg=landed,
                          unmet_kg=None if demand is None else round(max(0, demand - landed), 8),
                          remaining_stock_kg=self.stock,
                          procurement_cost=round(sum(row.get('cost', 0) for row in self.plan.rows('procurement')), 2))
