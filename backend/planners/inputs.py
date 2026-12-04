from __future__ import annotations

from datetime import date, timedelta
from math import isfinite
from time import monotonic

from backend.services.resolution import AUTHORITY, name_key, parse_date, source_order

AREAS = ('shelter', 'food', 'transport', 'medical', 'budget', 'shifts')
COLLECTIONS = {
    'camps': 'shelter', 'camp_schedule': 'shelter', 'bedding': 'shelter', 'distributions': 'food', 'procurement': 'food',
    'vehicles': 'transport', 'trips': 'transport', 'fleet_requirements': 'transport', 'route_restrictions': 'transport',
    'medicines': 'medical', 'medical_deliveries': 'medical', 'appointments': 'medical', 'medical_restrictions': 'medical',
    'funds': 'budget', 'purchases': 'budget', 'transfers': 'budget', 'slots': 'shifts', 'assignments': 'shifts',
}


def number(value, default=None):
    if type(value) not in (float, int) or value < 0 or value > 10**12 or not isfinite(value):
        return default
    return value


def integer(value, default=None):
    count = number(value)
    return int(count) if count is not None and int(count) == count else default


def strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    return [entry for entry in value if isinstance(entry, str)] if isinstance(value, list) else []


def clock(value) -> int | None:
    if not isinstance(value, str):
        return None
    try:
        hour, minute = [int(part) for part in value.split(':')]
    except ValueError:
        return None
    if (0 <= hour < 24 and 0 <= minute < 60) or (hour == 24 and minute == 0):
        return hour * 60 + minute
    return None


def hhmm(minutes: int) -> str:
    return f'{minutes // 60:02}:{minutes % 60:02}'


class Inputs:
    def __init__(self, claims: list[dict], deadline: float):
        self.deadline = deadline
        self.facts = [item for item in claims if item['claim_type'] == 'fact' and item['status'] == 'accepted']
        self.rules = [item if item['status'] == 'accepted' else item | {'operator': 'unresolved'}
                      for item in claims if item['claim_type'] == 'constraint' and item['status'] in {'accepted', 'unresolved'}]
        self.index: dict[str, list[dict]] = {}
        for item in self.facts:
            self.index.setdefault(item['property'], []).append(item)
        self.year = 2000
        self.year_known = False
        for key in ('operation_start', 'operation_end'):
            value = self.get(key)
            if isinstance(value, str) and len(value) == 10 and (parsed := parse_date(value)):
                self.year, self.year_known = parsed.year, True
                break

    def check(self):
        if monotonic() >= self.deadline:
            raise TimeoutError('Planning deadline reached.')

    def date(self, value) -> date | None:
        return parse_date(value, self.year) if isinstance(value, str) else None

    def label(self, value: date) -> str:
        label = value.isoformat()
        return label if self.year_known else label[5:]

    def days(self) -> list[date]:
        start, end = self.date(self.get('operation_start')), self.date(self.get('operation_end'))
        count = integer(self.get('operation_days'))
        if start and end:
            if end < start and not self.year_known:
                end = end.replace(year=start.year + 1)
            count = (end - start).days + 1
        count = count if count is not None else 5  # Competition operation horizon.
        if start is None and end and 0 < count <= 366:
            start = end - timedelta(days=count - 1)
        return [start + timedelta(days=offset) for offset in range(count)] if start and 0 < count <= 366 else []

    def rows(self, property_name: str, entity: str | None = None, day: date | None = None) -> list[dict]:
        values = self.index.get(property_name, [])
        return [row for row in values if (entity is None or name_key(row['entity']) == name_key(entity))
                and self.applicable(row, day)]

    def applicable(self, row: dict, day: date | None) -> bool:
        if day is None:
            return not row.get('effective') and not row.get('expires')
        start, end = self.date(row.get('effective')), self.date(row.get('expires'))
        return ((not row.get('effective') or start is not None and start <= day)
                and (not row.get('expires') or end is not None and end >= day))

    def selected(self, property_name: str, entity: str | None = None, day: date | None = None) -> dict | None:
        return max(self.rows(property_name, entity, day), key=lambda row: (
            self.date(row['effective']) or date.min, AUTHORITY[row['authority']], row['kind'] == 'fact', source_order(row),
        ), default=None)

    def get(self, property_name: str, entity: str | None = None, day: date | None = None, default=None):
        row = self.selected(property_name, entity, day)
        return row['value'] if row is not None else default

    def entities(self, *properties: str) -> list[str]:
        names = {name_key(row['entity']): row['entity'] for key in properties
                 for row in self.index.get(key, []) if row['entity']}
        return sorted(names.values(), key=name_key)

    def sources(self, *properties: str, entity: str | None = None, day: date | None = None) -> list[str]:
        rows = (row for key in properties for row in self.rows(key, entity, day))
        return sorted({row['id'] for row in rows})


class Plan:
    def __init__(self, inputs: Inputs):
        self.inputs = inputs
        self.days = inputs.days()
        self.sections = {area: {'area': area, 'summary': {}, 'tables': {}, 'shortages': []} for area in AREAS}
        for table, area in COLLECTIONS.items():
            self.sections[area]['tables'][table] = []

    def rows(self, table: str) -> list[dict]:
        return self.sections[COLLECTIONS[table]]['tables'][table]

    def summary(self, area: str, **fields):
        self.sections[area]['summary'].update(fields)

    def shortage(self, area: str, reason: str, *, source_ids=(), **fields):
        self.sections[area]['shortages'].append({'reason': reason, 'source_ids': list(source_ids), **fields})

    def data(self) -> dict:
        return {'operation_dates': [self.inputs.label(day) for day in self.days], 'areas': self.sections}
