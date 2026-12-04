"""Deterministic inventory balances; a new stock count is not another delivery."""
import json
from collections import defaultdict
from datetime import date

from backend.planners.inputs import number
from backend.services.resolution import AUTHORITY, name_key, source_order


class Inventory:
    def __init__(self):
        self.balances = defaultdict(float)
        self.applied = set()
        self.snapshots = {}

    def refresh(self, inputs, prop, day, entity=None, *, whole_units=False):
        snapshots, additions = {}, []
        for row in inputs.rows(prop, entity, day):
            inputs.check()
            amount = number(row['value'])
            if amount is None or whole_units and amount != int(amount):
                continue
            scope = {key: value for key, value in row.get('scope', {}).items() if key != 'stock_mode'}
            bucket = (name_key(row['entity']), json.dumps(scope, sort_keys=True))
            ordering = (inputs.date(row.get('effective')) or date.min, AUTHORITY[row['authority']],
                        row['kind'] == 'fact', source_order(row))
            entry = (ordering, row, amount, bucket)
            if row.get('scope', {}).get('stock_mode') == 'increment':
                additions.append(entry)
            elif bucket not in snapshots or ordering > snapshots[bucket][0]:
                snapshots[bucket] = entry
        for ordering, row, amount, bucket in snapshots.values():
            if bucket not in self.snapshots or ordering > self.snapshots[bucket]:
                self.balances[bucket] = amount
                self.snapshots[bucket] = ordering
        for ordering, row, amount, bucket in sorted(additions, key=lambda item: item[0]):
            if row['id'] not in self.applied:
                self.applied.add(row['id'])
                if bucket not in self.snapshots or ordering > self.snapshots[bucket]:
                    self.balances[bucket] += amount
        return self.total

    @property
    def total(self):
        return round(sum(self.balances.values()), 8)

    def consume_to(self, remaining):
        """Consume stock actually used by the delivery/procurement planner."""
        used = max(0, self.total - remaining)
        for bucket in sorted(self.balances):
            consumed = min(self.balances[bucket], used)
            self.balances[bucket] -= consumed
            used -= consumed
            if used <= 1e-8:
                break
