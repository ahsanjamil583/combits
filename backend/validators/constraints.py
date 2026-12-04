from collections import defaultdict

from backend.planners.inputs import AREAS, COLLECTIONS, Inputs, clock
from backend.services.resolution import PRECEDENCE, name_key

MISSING = object()
AGGREGATES = {'sum_max', 'sum_min'}


def field(row: dict, key: str):
    node = row
    for part in key.split('.'):
        if not isinstance(node, dict) or part not in node:
            return MISSING
        node = node[part]
    return node


def equal(actual, permitted):
    if isinstance(actual, str) and isinstance(permitted, str):
        return name_key(actual) == name_key(permitted)
    return type(actual) is type(permitted) and actual == permitted or (
        type(actual) in (int, float) and type(permitted) in (int, float) and actual == permitted
    )


def selector(row: dict, criteria: dict, context: dict | None = None):
    """Three-valued matching: a definite mismatch wins; missing data is unknown."""
    unknown = False
    for key, expected in criteria.items():
        actual = field(row, key)
        if context is not None and isinstance(expected, str) and expected.startswith('$'):
            expected = field(context, expected[1:])
        if actual is MISSING or actual is None or expected is MISSING:
            unknown = True
            continue
        if isinstance(expected, dict):
            operation, value = expected.get('op'), expected.get('value', MISSING)
            if operation in {'eq', 'neq'} and value is not MISSING:
                if equal(actual, value) != (operation == 'eq'):
                    return False
            elif operation in {'lt', 'lte', 'gt', 'gte'} and type(actual) in (int, float) and type(value) in (int, float):
                if not {'lt': actual < value, 'lte': actual <= value, 'gt': actual > value,
                        'gte': actual >= value}[operation]:
                    return False
            else:
                unknown = True
            continue
        options = expected if isinstance(expected, list) else [expected]
        if not any(equal(actual, option) for option in options):
            return False
    return None if unknown else True


def matches(row: dict, criteria: dict, context: dict | None = None) -> bool:
    return selector(row, criteria, context) is True


def unknown_selector(row: dict, criteria: dict) -> bool:
    return selector(row, criteria) is None


def evaluates(operator: str, actual, expected):
    if actual is MISSING or actual is None:
        return None
    if operator in {'min', 'max', *AGGREGATES}:
        if type(actual) not in (int, float) or type(expected) not in (int, float):
            return None
        return actual <= expected + 1e-8 if operator in {'max', 'sum_max'} else actual >= expected - 1e-8
    if operator == 'eq':
        return equal(actual, expected)
    if operator == 'neq':
        return not equal(actual, expected)
    if operator in {'allowed', 'forbidden', 'requires'}:
        values = actual if isinstance(actual, list) else [actual]
        options = expected if isinstance(expected, list) else [expected]
        if operator == 'requires':
            return all(any(equal(required, value) for value in values) for required in options)
        if operator == 'allowed':
            return bool(values) and all(any(equal(value, option) for option in options) for value in values)
        return all(not equal(value, option) for value in values for option in options)
    if operator == 'window' and isinstance(expected, list) and len(expected) == 2:
        if isinstance(actual, dict):
            start, end = clock(actual.get('start')), clock(actual.get('end'))
        else:
            start = end = clock(actual)
        opens, closes = map(clock, expected)
        return opens <= start <= end <= closes if None not in (opens, start, end, closes) else None
    if operator == 'separate' and isinstance(actual, list) and isinstance(expected, (str, list)):
        groups = expected if isinstance(expected, list) else [expected]
        return all(any(isinstance(group, dict) and equal(group.get('group'), name) and group.get('separate') is True
                       for group in actual) for name in groups)
    return None


class ConstraintEngine:
    def __init__(self, inputs: Inputs):
        self.inputs = inputs
        self.rules = [row for row in inputs.rules if row['operator'] not in PRECEDENCE]

    def scope_state(self, rule: dict, row: dict):
        uncertain = False
        if rule['effective'] or rule['expires']:
            day = self.inputs.date(row.get('date'))
            if day is None:
                uncertain = True
            elif any(rule.get(key) and self.inputs.date(rule[key]) is None for key in ('effective', 'expires')):
                uncertain = True
            elif not self.inputs.applicable(rule, day):
                return False
        names = [row.get(key) for key in ('entity', 'camp', 'fund', 'vehicle', 'worker', 'item', 'route')]
        if rule['entity'] and not rule['match'] and not any(equal(name, rule['entity']) for name in names):
            if any(name is not None for name in names):
                return False
            uncertain = True
        match = selector(row, rule['match'])
        if match is False:
            return False
        return None if uncertain or match is None else True

    def scoped(self, rule: dict, row: dict) -> bool:
        return self.scope_state(rule, row) is True

    def applicability(self, rule: dict, row: dict):
        scope = self.scope_state(rule, row)
        condition = selector(row, rule['when'])
        if scope is False or condition is False:
            return False
        return None if scope is None or condition is None else True

    def applies(self, rule: dict, row: dict) -> bool:
        return self.applicability(rule, row) is True

    def issue(self, rule: dict, actual, reason: str, **extra):
        return {'constraint_id': rule['id'], 'source_id': rule['source_id'], 'evidence': rule['evidence'],
                'area': rule['area'], 'target': rule['target'], 'property': rule['property'],
                'operator': rule['operator'], 'permitted': rule['value'],
                'actual': None if actual is MISSING else actual, 'hardness': rule['hardness'], 'reason': reason, **extra}

    def record_check(self, rule: dict, row: dict, tables: dict):
        if rule['operator'] == 'unresolved':
            return self.issue(rule, None, 'Rule requires facts or semantics outside the available representation.', status='unresolved')
        actual = field(row, rule['property'])
        if rule['operator'] == 'window' and actual is MISSING and 'start' in row and 'end' in row:
            actual = {'start': row['start'], 'end': row['end']}
        if rule['operator'] == 'dependency':
            expected = rule['value']
            if isinstance(expected, dict) and expected.get('target') in tables and isinstance(expected.get('match'), dict):
                states = [selector(candidate, expected['match'], row) for candidate in tables[expected['target']]]
                passed = True if True in states else None if None in states else False
            else:
                passed = None
        else:
            passed = evaluates(rule['operator'], actual, rule['value'])
        if passed is None:
            return self.issue(rule, actual, 'Required measurement, unit or rule representation is missing.', status='unresolved')
        if not passed:
            return self.issue(rule, actual, 'Proposed value violates the source rule.', status='violation')
        return None

    def aggregates(self, rule: dict, rows: list[dict]) -> list[dict]:
        groups = defaultdict(list)
        for row in rows:
            key = tuple(field(row, name) for name in rule['group_by'])
            value = field(row, rule['property'])
            if any(entry is MISSING or isinstance(entry, (dict, list)) for entry in key) or type(value) not in (int, float):
                return [self.issue(rule, None, 'Aggregate needs numeric values and complete grouping keys.', status='unresolved')]
            groups[key].append(value)
        if not groups and rule['operator'] == 'sum_min' and not rule['group_by'] and not rule['when'] and not rule['match'] and not rule['entity']:
            groups[()] = []
        failures = []
        for key, values in groups.items():
            total = sum(values)
            if evaluates(rule['operator'], total, rule['value']) is not True:
                failures.append(self.issue(rule, total, 'Aggregate exceeds or falls short of the source rule.',
                                           status='violation', group=dict(zip(rule['group_by'], key))))
        return failures

    def candidate(self, table: str, row: dict, tables: dict, *, partial=False) -> list[dict]:
        blocked = []
        for rule in self.rules:
            self.inputs.check()
            if rule['hardness'] != 'hard':
                continue
            state = self.applicability(rule, row)
            if rule['target'] != table:
                if rule['area'] == COLLECTIONS.get(table) and rule['target'] not in COLLECTIONS and state is not False:
                    blocked.append(self.issue(rule, None, 'The affected operation cannot be checked against the active rule.', status='unresolved'))
                continue
            if state is None:
                blocked.append(self.issue(rule, None, 'The scope or condition cannot be checked from this record.', status='unresolved'))
                continue
            if state is False:
                continue
            if any(rule.get(key) and self.inputs.date(rule[key]) is None for key in ('effective', 'expires')):
                blocked.append(self.issue(rule, None, 'The effective time of this hard rule is unresolved.', status='unresolved'))
                continue
            if rule['operator'] == 'sum_min':
                continue
            if rule['operator'] == 'sum_max':
                past = tables.get(table, [])
                blocked.extend(self.aggregates(rule, [item for item in [*past, row] if self.applies(rule, item)]))
            elif not (partial and rule['operator'] == 'dependency'):
                issue = self.record_check(rule, row, tables)
                if issue:
                    blocked.append(issue)
        return blocked

    def validate(self, tables: dict) -> list[dict]:
        results = []
        for rule in self.rules:
            self.inputs.check()
            target = rule['target']
            unknown = [row for row in tables.get(target, []) if self.applicability(rule, row) is None]
            applicable = [row for row in tables.get(target, []) if self.applies(rule, row)]
            if target not in tables or rule['operator'] == 'unresolved' or any(
                rule.get(key) and self.inputs.date(rule[key]) is None for key in ('effective', 'expires')
            ):
                results.append(self.issue(rule, None, 'Rule cannot be evaluated from the available plan records.', status='unresolved'))
                continue
            if rule['operator'] in AGGREGATES:
                failed = self.aggregates(rule, applicable)
            else:
                failed = [problem for row in applicable if (problem := self.record_check(rule, row, tables))]
            if unknown:
                failed.append(self.issue(rule, None, 'The condition could not be checked for some operations.', status='unresolved', records=len(unknown)))
            results.extend(failed or [self.issue(rule, None, 'All applicable records passed.' if applicable else 'No matching operation was planned.',
                                                 status='passed' if applicable else 'not_applicable', records=len(applicable))])
        return results
