from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP

from backend.planners.inputs import Inputs, Plan, number, strings
from backend.services.resolution import name_key, source_order


def cents(value, *, expense=False) -> int:
    rounding = ROUND_CEILING if expense else ROUND_HALF_UP
    return int((Decimal(str(round(value, 8))) * 100).quantize(Decimal('1'), rounding=rounding))


@dataclass
class Pool:
    name: str
    categories: list[str]
    commitment: int | None
    releases: list[tuple[date | None, int]]
    sources: list[str]
    outflows: list[tuple[date, int]] = field(default_factory=list)

    def released(self, day: date) -> int:
        return sum(amount for release, amount in self.releases if release is None or release <= day)

    def balance(self, day: date) -> int:
        released = self.released(day)
        if self.commitment is not None:
            released = min(released, self.commitment)
        return released - sum(amount for _, amount in self.outflows)


class Ledger:
    def __init__(self, inputs: Inputs, plan: Plan, engine):
        self.inputs, self.plan, self.engine = inputs, plan, engine
        self.pools = []
        first = plan.days[0] if plan.days else None
        names = inputs.entities('fund_commitment', 'fund_release', 'permitted_categories')
        for name in names:
            commitment = number(inputs.get('fund_commitment', name, first))
            allowed = strings(inputs.get('permitted_categories', name, first))
            releases = []
            release_sources = []
            selected = {}
            for row in inputs.index.get('fund_release', []):
                if name_key(row['entity']) != name_key(name):
                    continue
                key = row['scope'].get('release_date')
                if not isinstance(key, (str, type(None))):
                    key = 'unknown'
                effective = inputs.date(row['effective'])
                if row['effective'] and effective is None:
                    plan.shortage('budget', 'A cash release has no confirmed effective date.', fund=name, source_ids=[row['id']])
                    continue
                ordering = (effective or date.min, source_order(row))
                if key not in selected or ordering > selected[key][0]:
                    selected[key] = (ordering, row)
            for release, (_, row) in selected.items():
                quantity = number(row['value'])
                if quantity is None:
                    continue
                release_date = inputs.date(release)
                if release is not None and release_date is None:
                    plan.shortage('budget', 'A cash release date is unknown.', source_ids=[row['id']], fund=name)
                    continue
                effective = inputs.date(row['effective'])
                if effective and (release_date is None or effective > release_date):
                    release_date = effective
                releases.append((release_date, cents(quantity)))
                release_sources.append(row['id'])
            if not allowed:
                plan.shortage('budget', 'Permitted expenses are unspecified. The account is held.', fund=name)
            sources = list(set(release_sources + inputs.sources('fund_commitment', 'permitted_categories', entity=name, day=first)))
            self.pools.append(Pool(name, allowed, cents(commitment) if commitment is not None else None,
                                   sorted(releases, key=lambda item: item[0] or date.min), sorted(sources)))

    def matching(self, category: str, day: date) -> list[Pool]:
        permitted = []
        for pool in self.pools:
            categories = strings(self.inputs.get('permitted_categories', pool.name, day))
            if category in categories or 'all' in categories:
                permitted.append((pool, categories))
        return [pool for pool, _ in sorted(permitted, key=lambda item: ('all' in item[1], len(item[1]), item[0].name.casefold()))]

    def quote(self, expenses: list[dict], day: date, tables: dict):
        reserved = {pool.name: 0 for pool in self.pools}
        entries = []
        for expense in expenses:
            cost = cents(expense['cost'], expense=True)
            total_cost = cost
            if cost == 0:
                row = expense | {'fund': None, 'date': self.inputs.label(day), 'amount': 0, 'funded_quantity': expense['quantity'], 'rule': 'Zero-cost operation; no donor cash charged.'}
                if self.engine.candidate('purchases', row, tables):
                    return None
                entries.append((None, 0, row))
                continue
            for pool in self.matching(expense['category'], day):
                commitment = number(self.inputs.get('fund_commitment', pool.name, day))
                ceiling = pool.released(day) if commitment is None else min(pool.released(day), cents(commitment))
                available = ceiling - sum(posted for _, posted in pool.outflows)
                amount = min(cost, max(0, available - reserved[pool.name]))
                if not amount:
                    continue
                row = expense | {'fund': pool.name, 'date': self.inputs.label(day), 'cost': amount / 100,
                                 'funded_quantity': round(expense['quantity'] * amount / total_cost, 8),
                                 'source_ids': sorted(set(expense.get('source_ids', []) + pool.sources + self.inputs.sources('fund_commitment', 'permitted_categories', entity=pool.name, day=day))),
                                 'fund_categories': strings(self.inputs.get('permitted_categories', pool.name, day)),
                                 'rule': 'Use only eligible cash released by the purchase date.'}
                issued = [posted for _, _, posted in entries]
                if self.engine.candidate('purchases', row, tables | {'purchases': [*tables['purchases'], *issued]}):
                    continue
                reserved[pool.name] += amount
                cost -= amount
                entries.append((pool, amount, row))
                if cost == 0:
                    break
            if cost:
                return None
        return entries

    def record(self, entries, day: date):
        for pool, amount, row in entries:
            if pool is not None:
                pool.outflows.append((day, amount))
            self.plan.rows('purchases').append(row)

    def finish(self):
        end = self.plan.days[-1] if self.plan.days else date.min
        for pool in self.pools:
            released = pool.released(end)
            spent = sum(amount for _, amount in pool.outflows)
            commitment = number(self.inputs.get('fund_commitment', pool.name, end))
            self.plan.rows('funds').append({
                'fund': pool.name, 'categories': strings(self.inputs.get('permitted_categories', pool.name, end)),
                'commitment': commitment,
                'released': released / 100, 'spent': spent / 100, 'remaining': (released - spent) / 100,
                'release_schedule': [{'date': self.inputs.label(day) if day else None, 'amount': amount / 100}
                                     for day, amount in pool.releases],
                'source_ids': pool.sources,
            })
        self.plan.summary('budget', funds=len(self.pools),
                          committed=sum(row['commitment'] or 0 for row in self.plan.rows('funds')), released=sum(row['released'] for row in self.plan.rows('funds')),
                          spent=sum(row['spent'] for row in self.plan.rows('funds')),
                          remaining=sum(row['remaining'] for row in self.plan.rows('funds')))
