import json
from collections import defaultdict
from datetime import date, timedelta

from backend.schemas.reading import Extraction, fingerprint, message_spans

AUTHORITY = {'unknown': 0, 'reporter': 1, 'operator': 2, 'authority': 3, 'owner': 4}
PRECEDENCE = {'prefer_max', 'prefer_min', 'prefer_source'}


def name_key(value: str) -> str:
    return ' '.join(value.casefold().split())


def parse_date(value: str | None, year: int = 2000) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value if len(value) != 5 else f'{year}-{value}')
    except ValueError:
        return None


def effective_date(value: str | None, sent: str | None) -> str | None:
    if value and value.startswith('+') and value.endswith('d'):
        start = parse_date(sent)
        try:
            result = start + timedelta(days=int(value[1:-1])) if start else None
        except (ValueError, OverflowError):
            result = None
        if result:
            return result.isoformat()[5:] if len(sent) == 5 else result.isoformat()
        return value
    return value


def collect_sources(extraction: Extraction, raw: str, run_id: int, previous: list[dict] | None = None) -> list[dict]:
    chronology = [source.get('date') or source.get('inferred_date') for source in previous or []]
    last = max((value for value in chronology if parse_date(value)), key=temporal_key, default=None)
    return [
        {'id': f'{run_id}.{index}', 'raw': body, 'fingerprint': fingerprint(body),
         'inferred_date': last if message.date is None else None,
         **message.model_dump(mode='json')}
        for index, (message, body) in enumerate(zip(extraction.messages, message_spans(extraction.messages, raw)), 1)
    ]


def claim_rows(sources: list[dict]) -> list[dict]:
    claims = []
    for source in sources:
        if source.get('duplicate_of'):
            continue
        for kind, key in (('fact', 'facts'), ('constraint', 'constraints'), ('proposal', 'proposals')):
            for index, claim in enumerate(source[key], 1):
                parsed = dict(claim)
                if 'effective' in parsed:
                    relative_base = source['date'] or source.get('inferred_date')
                    parsed['effective'] = effective_date(parsed['effective'], relative_base)
                    parsed['expires'] = effective_date(parsed['expires'], relative_base)
                    if source.get('inferred_date') and claim.get('effective', None) != parsed['effective']:
                        parsed['date_basis'] = 'Relative date anchored to the last known message date in this session.'
                claims.append({
                    **parsed, 'id': f'{source["id"]}.{kind}.{index}', 'source_id': source['id'],
                    'claim_type': kind, 'sender': source['sender'], 'sent': source['date'], 'inferred_date': source.get('inferred_date'),
                    'authority': source['authority'], 'status': 'unresolved' if kind == 'proposal' else 'accepted',
                    'reason': 'Proposal awaiting validation.' if kind == 'proposal' else 'Source evidence accepted.',
                })
    return claims


def temporal_key(value: str | None) -> tuple:
    parsed = parse_date(value)
    return (parsed.month, parsed.day, parsed.year if len(value) > 5 else 0) if parsed else (0, 0, 0)


def source_order(claim: dict) -> tuple:
    value = claim.get('sent') or claim.get('inferred_date')
    sent = parse_date(value)
    return (sent is not None, temporal_key(value), int(claim['source_id'].split('.')[0]),
            int(claim['source_id'].split('.')[1]))


def identity(row: dict) -> tuple:
    return row['area'], row['property'], name_key(row.get('entity', '')), json.dumps(row['scope'], sort_keys=True)


def apply_precedence(group: list[dict], rules: list[dict]) -> tuple[dict, str]:
    latest = max(group, key=source_order)
    for rule in sorted(rules, key=source_order, reverse=True):
        if rule['property'] != latest['property'] or (rule['entity'] and name_key(rule['entity']) != name_key(latest['entity'])):
            continue
        operator = rule['operator']
        if operator in {'prefer_max', 'prefer_min'} and all(type(row['value']) in (int, float) for row in group):
            selector = max if operator == 'prefer_max' else min
            selected = selector(row['value'] for row in group)
            return max((row for row in group if row['value'] == selected), key=source_order), rule['id']
        if operator == 'prefer_source' and isinstance(rule['value'], str):
            preferred = [row for row in group if name_key(row['sender'] or '') == name_key(rule['value'])]
            if preferred:
                return max(preferred, key=source_order), rule['id']
    corrections = [row for row in group if row['supersedes']]
    if corrections:
        newest_correction = max(corrections, key=source_order)
        if source_order(newest_correction) >= source_order(latest) and (
            name_key(newest_correction['sender'] or '') == name_key(latest['sender'] or '') or
            AUTHORITY[newest_correction['authority']] >= AUTHORITY[latest['authority']]
        ):
            if all(row is newest_correction or name_key(row['sender'] or '') == name_key(newest_correction['sender'] or '')
                   or AUTHORITY[newest_correction['authority']] >= AUTHORITY[row['authority']] for row in group):
                return newest_correction, 'explicit replacement with sufficient authority'
    return max(group, key=lambda row: (AUTHORITY[row['authority']], row['kind'] == 'fact', source_order(row))), 'authority, evidence type and recency'


def resolve(sources: list[dict]) -> list[dict]:
    claims = claim_rows(sources)
    rules = [row for row in claims if row['claim_type'] == 'constraint']
    rule_groups = defaultdict(list)
    for row in rules:
        key = (*identity(row), row['target'], json.dumps(row['match'], sort_keys=True),
               json.dumps(row['when'], sort_keys=True), row['operator'], tuple(row['group_by']))
        rule_groups[key].append(row)
    for group in rule_groups.values():
        for candidate in sorted(group, key=source_order):
            for older in group:
                if source_order(candidate) <= source_order(older):
                    continue
                if candidate['value'] == older['value'] and candidate['effective'] == older['effective'] and candidate['expires'] == older['expires'] and candidate['hardness'] == older['hardness']:
                    older.update(status='duplicate', reason=f'Same rule in {candidate["id"]}.')
                elif (candidate['supersedes'] and candidate['effective'] == older['effective'] and
                      ((candidate['sender'] and candidate['sender'] == older['sender']) or AUTHORITY[candidate['authority']] == AUTHORITY['owner'])):
                    older.update(status='stale', reason=f'Binding rule explicitly superseded by {candidate["id"]}.')

    active_rules = [row for row in rules if row['status'] == 'accepted' and row['operator'] in PRECEDENCE]
    groups = defaultdict(list)
    for row in claims:
        if row['claim_type'] != 'fact':
            continue
        if row['kind'] == 'unknown' or row['value'] is None:
            row.update(status='unresolved', reason='Source does not establish a usable value.')
        elif row['effective'] and parse_date(row['effective']) is None:
            row.update(status='unresolved', reason='Effective date cannot be resolved from the source date.')
        else:
            groups[(*identity(row), row['effective'], row['expires'])].append(row)
    for group in groups.values():
        winner, rule = apply_precedence(group, active_rules)
        if len(group) > 1:
            winner['reason'] = f'Selected by {rule}.'
        for row in group:
            if row is winner:
                continue
            equal = row['value'] == winner['value']
            status = 'duplicate' if equal else 'stale' if winner['supersedes'] or source_order(row) < source_order(winner) else 'conflicting'
            row.update(status=status, reason=f'{winner["id"]} governs this value under {rule}.')
    return claims
