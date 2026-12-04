from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from backend.planners.inputs import Inputs, Plan, number, strings


def cents(value) -> int:
    return int((Decimal(str(value)) * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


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
        return self.released(day) - sum(amount for _, amount in self.outflows)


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
            for row in inputs.rows('fund_release', name, first):
                quantity = number(row['value'])
                if quantity is None:
                    continue
                release = row['scope'].get('release_date')
                release_date = inputs.date(release)
                if release is not None and release_date is None:
                    plan.shortage('budget', 'A cash release date is unknown.', source_ids=[row['id']], fund=name)
                    continue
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
            categories = strings(self.inputs.get('permitted_categories', pool.name, day)) or pool.categories
            if category in categories or 'all' in categories:
                permitted.append((pool, categories))
        return [pool for pool, _ in sorted(permitted, key=lambda item: ('all' in item[1], len(item[1]), item[0].name.casefold()))]

    def quote(self, expenses: list[dict], day: date, tables: dict):
        reserved = {pool.name: 0 for pool in self.pools}
        entries = []
        for expense in expenses:
            cost = cents(expense['cost'])
            if cost == 0:
                row = expense | {'fund': None, 'date': self.inputs.label(day), 'amount': 0}
                if self.engine.candidate('purchases', row, tables):
                    return None
                entries.append((None, 0, row))
                continue
            for pool in self.matching(expense['category'], day):
                amount = min(cost, max(0, pool.balance(day) - reserved[pool.name]))
                if not amount:
                    continue
                row = expense | {'fund': pool.name, 'date': self.inputs.label(day), 'cost': amount / 100,
                                 'source_ids': sorted(set(expense.get('source_ids', []) + pool.sources)),
                                 'fund_categories': strings(self.inputs.get('permitted_categories', pool.name, day)) or pool.categories}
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
            self.plan.rows('funds').append({
                'fund': pool.name, 'categories': pool.categories,
                'commitment': pool.commitment / 100 if pool.commitment is not None else None,
                'released': released / 100, 'spent': spent / 100, 'remaining': (released - spent) / 100,
                'release_schedule': [{'date': self.inputs.label(day) if day else None, 'amount': amount / 100}
                                     for day, amount in pool.releases],
                'source_ids': pool.sources,
            })
        self.plan.summary('budget', funds=len(self.pools), released=sum(row['released'] for row in self.plan.rows('funds')),
                          spent=sum(row['spent'] for row in self.plan.rows('funds')),
                          remaining=sum(row['remaining'] for row in self.plan.rows('funds')))
