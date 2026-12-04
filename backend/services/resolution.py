import json
import re
from collections import defaultdict
from datetime import date, timedelta

from backend.schemas.reading import Extraction, fingerprint, locate_quote, message_spans
from backend.services.normalization import normalize_constraints, normalize_date, normalize_facts

AUTHORITY = {'unknown': 0, 'reporter': 1, 'operator': 2, 'authority': 3, 'owner': 4}
PRECEDENCE = {'prefer_max', 'prefer_min', 'prefer_source'}
RESTRICTED_FACTS = {'fund_commitment', 'fund_release', 'permitted_categories', 'closed_route', 'vehicle_capacity_kg',
                    'allowed_vehicle_kinds', 'vehicle_capabilities', 'worker_max_hours'}
VEHICLE_PROPERTIES = {'vehicle_capacity_kg', 'vehicle_count', 'vehicle_kind', 'vehicle_trip_cost',
                      'vehicle_capabilities', 'vehicle_trips_per_day', 'vehicle_routes'}
RULE_KEYS = {
    'vehicle_capabilities': ('trips', 'capabilities'), 'vehicle_kind': ('trips', 'vehicle_kind'),
    'vehicle_capacity_kg': ('trips', 'cargo_kg'), 'closed_route': ('trips', 'route'),
    'camp_capacity': ('camps', 'population'), 'separate_sections': ('camps', 'groups'),
    'shift_staff_min': ('slots', 'staff'), 'transfers': ('transfers', 'action'),
}


def name_key(value: str) -> str:
    return ' '.join(value.casefold().split())


def vehicle_kind(value: str) -> str:
    normalized = name_key(value).replace('-', ' ').replace('_', ' ')
    words = normalized.split()
    for kind in ('pickup', 'truck', 'van', 'boat', 'tractor', 'bus', 'helicopter', 'motorcycle', 'ambulance'):
        if kind in words or f'{kind}s' in words:
            return kind
    return normalized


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
    sources = []
    for index, (message, body) in enumerate(zip(extraction.messages, message_spans(extraction.messages, raw)), 1):
        record = message.model_dump(mode='json')
        for key in ('facts', 'constraints', 'proposals'):
            for item, parsed in zip(record[key], getattr(message, key)):
                item['grounded'] = parsed._grounded
        # An invented sender must not grant authority to a new claim. Preserve
        # the model's label separately for audit rather than silently trusting it.
        if message.sender and locate_quote(message.sender, body) is None:
            record.update(unverified_sender=message.sender, sender=None, authority='unknown')
        sent = normalize_date(message.date, body)
        sources.append(record | {'id': f'{run_id}.{index}', 'raw': body, 'fingerprint': fingerprint(body),
                                 'inferred_date': last if message.date is None else None, 'date': sent})
        if parse_date(sent) and (last is None or temporal_key(sent) > temporal_key(last)):
            last = sent
    return sources


def claim_rows(sources: list[dict]) -> list[dict]:
    claims = []
    camps = {item['entity'] for source in sources if not source.get('duplicate_of') for item in source['facts']
             if item['property'] == 'camp_capacity' and item['entity'] and item.get('grounded', True)}
    for source in sources:
        if source.get('duplicate_of'):
            continue
        group_vehicle = ''
        facts = normalize_facts(source)
        constraints = normalize_constraints(source, facts, camps)
        sent_date = normalize_date(source['date'], source['raw'])
        for kind, items in (('fact', facts), ('constraint', constraints), ('proposal', source['proposals'])):
            for index, claim in enumerate(items, 1):
                parsed = dict(claim)
                if kind == 'fact' and parsed['property'] in VEHICLE_PROPERTIES:
                    if parsed['property'] == 'vehicle_kind' and isinstance(parsed['value'], str):
                        group_vehicle = parsed['entity'] or parsed['value'].replace('_', ' ')
                        parsed['value'] = vehicle_kind(parsed['value'])
                    if not parsed['entity'] and group_vehicle:
                        parsed['entity'] = group_vehicle
                if kind == 'constraint':
                    canonical = RULE_KEYS.get(parsed['property'])
                    if canonical and parsed['target'] in {'', canonical[0]}:
                        parsed['target'], parsed['property'] = canonical
                    if parsed['target'] == 'transfers' and parsed['property'] == 'action':
                        if parsed['operator'] == 'forbidden' and parsed['value'] in ('all', True):
                            parsed['value'] = 'transfer'
                    if parsed['target'] == 'facts' and parsed['property'] == 'family_count' and parsed['operator'] == 'max' and not isinstance(parsed['value'], (float, int)):
                        parsed['operator'] = 'prefer_max'
                if 'effective' in parsed:
                    relative_base = sent_date or source.get('inferred_date')
                    parsed['effective'] = effective_date(parsed['effective'], relative_base)
                    parsed['expires'] = effective_date(parsed['expires'], relative_base)
                    if source.get('inferred_date') and claim.get('effective', None) != parsed['effective']:
                        parsed['date_basis'] = 'Relative date anchored to the last known message date in this session.'
                claims.append({
                    **parsed, 'id': f'{source["id"]}.{kind}.{index}', 'source_id': source['id'],
                    'claim_type': kind, 'sender': source['sender'], 'sent': sent_date, 'inferred_date': source.get('inferred_date'),
                    'authority': source['authority'], 'status': 'unresolved' if kind == 'proposal' else 'accepted',
                    'reason': 'Proposal awaiting validation.' if kind == 'proposal' else 'Source evidence accepted.',
                })
    return claims


def temporal_key(value: str | None) -> tuple:
    parsed = parse_date(value)
    return (parsed.year, parsed.month, parsed.day) if parsed else (0, 0, 0)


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
        if (rule['area'] != latest['area'] or rule['property'] != latest['property']
                or rule['target'] not in {'', 'facts'}
                or rule['scope'] and rule['scope'] != latest['scope']
                or rule['when'] or rule['match']
                or rule['effective'] or rule['expires']
                or (rule['entity'] and name_key(rule['entity']) != name_key(latest['entity']))):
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
    if latest['property'] in RESTRICTED_FACTS:
        return max(group, key=lambda row: (AUTHORITY[row['authority']], row['kind'] == 'fact', source_order(row))), 'source authority, evidence type and recency'
    return max(group, key=lambda row: (row['kind'] == 'fact', row['authority'] != 'unknown', source_order(row),
                                       AUTHORITY[row['authority']])), 'evidence type and recency among attributed reports'


def resolve(sources: list[dict]) -> list[dict]:
    claims = claim_rows(sources)
    rules = [row for row in claims if row['claim_type'] == 'constraint']
    rule_groups = defaultdict(list)
    for row in rules:
        if row.get('grounded') is False:
            row.update(status='unresolved', reason='The extracted source quotation could not be verified.')
            continue
        key = (*identity(row), row['target'], json.dumps(row['match'], sort_keys=True),
               json.dumps(row['when'], sort_keys=True), row['operator'], tuple(row['group_by']))
        rule_groups[key].append(row)
    def rule_order(row):
        return (*source_order(row), int(row['id'].rsplit('.', 1)[-1]))

    for group in rule_groups.values():
        for candidate in sorted(group, key=rule_order):
            for older in group:
                if rule_order(candidate) <= rule_order(older):
                    continue
                if candidate['value'] == older['value'] and candidate['effective'] == older['effective'] and candidate['expires'] == older['expires'] and candidate['hardness'] == older['hardness']:
                    older.update(status='duplicate', reason=f'Same rule in {candidate["id"]}.')
                elif (candidate['supersedes'] and candidate['effective'] == older['effective'] and
                      candidate['sender'] and older['sender'] and name_key(candidate['sender']) == name_key(older['sender'])):
                    older.update(status='stale', reason=f'Binding rule explicitly superseded by {candidate["id"]}.')

    active_rules = [row for row in rules if row['status'] == 'accepted' and row['operator'] in PRECEDENCE]
    groups = defaultdict(list)
    for row in claims:
        if row['claim_type'] != 'fact':
            continue
        if row.get('grounded') is False:
            row.update(status='unresolved', reason='The extracted source quotation could not be verified.')
        elif row['kind'] == 'unknown' or row['value'] is None:
            row.update(status='unresolved', reason='Source does not establish a usable value.')
        elif row['property'] in DIRECT_NUMERIC_PROPERTIES and numeric_contradiction(row):
            row.update(status='unresolved', reason='The extracted numeric value does not match the explicit source measurement.')
        elif row['property'] == 'population' and not population_grounded(row):
            row.update(status='unresolved', reason='The population estimate is not explicitly stated. Calculate it from supported family figures instead.')
        elif any(row[key] and parse_date(row[key]) is None for key in ('effective', 'expires')):
            row.update(status='unresolved', reason='Effective or expiry date cannot be resolved from the source date.')
        elif row['effective'] and row['expires'] and parse_date(row['expires']) < parse_date(row['effective']):
            row.update(status='unresolved', reason='Expiry date precedes the effective date.')
        else:
            groups[(*identity(row), row['effective'], row['expires'])].append(row)
    for group in groups.values():
        latest_replacement = {}
        for row in sorted(group, key=source_order):
            if row['supersedes'] and row['sender']:
                latest_replacement[name_key(row['sender'])] = row
        competing = []
        for row in group:
            replacement = latest_replacement.get(name_key(row['sender'] or ''))
            if replacement is not None and source_order(row) < source_order(replacement):
                row.update(status='stale', reason=f'The same source explicitly replaced this claim in {replacement["id"]}.')
            else:
                competing.append(row)
        winner, rule = apply_precedence(competing, active_rules)
        if len(competing) > 1:
            winner['reason'] = f'Selected by {rule}.'
        for row in competing:
            if row is winner:
                continue
            equal = row['value'] == winner['value']
            status = ('duplicate' if equal else 'stale' if winner['supersedes'] or
                      not re.fullmatch(r'\d+\.\d+\.constraint\.\d+', rule) and source_order(row) < source_order(winner)
                      else 'conflicting')
            row.update(status=status, reason=f'{winner["id"]} governs this value under {rule}.')
    return claims


def population_grounded(row: dict) -> bool:
    value = row['value']
    if type(value) not in (int, float):
        return False
    text = re.sub(r'(?<=\d),(?=\d{3}\b)', '', row['evidence'])
    sources = [float(token) for token in re.findall(r'\b\d+(?:\.\d+)?\b', text)]
    if value in sources:
        return True
    numerals = {'one': 1, 'ek': 1, 'two': 2, 'do': 2, 'three': 3, 'teen': 3, 'four': 4, 'char': 4,
                'five': 5, 'paanch': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10}
    return any(numerals.get(word) == value for word in re.findall(r'\b[a-z]+\b', text.casefold()))


# Only apply the extra numerical guard to simple, directly reported quantities.
# Conversions and composite expressions require their own semantic interpretation.
DIRECT_NUMERIC_PROPERTIES = {'family_count', 'people_per_family', 'camp_capacity', 'vehicle_count',
                             'volunteer_count', 'operation_days', 'ration_price', 'fund_commitment',
                             'fund_release', 'vehicle_capacity_kg', 'vehicle_trip_cost', 'medicine_price',
                             'bedding_price', 'worker_max_hours', 'shift_hours', 'shift_staff_min',
                             'ration_kg_per_family_day', 'ration_kg_per_person_day'}


def numeric_contradiction(row: dict) -> bool:
    value = row['value']
    if type(value) not in (int, float):
        return True
    if value < 0:
        return True
    text = re.sub(r'(?<=\d),(?=\d{3}\b)', '', row['evidence']).casefold()
    # Leave scaled, converted, approximate composite and word-based values to
    # the planner/schema. A simple digit check cannot establish their meaning.
    if re.search(r'\b(?:lakh|lac|crore|thousand|million|billion|hundred|dozen|tonne?s?|grams?|pounds?|lbs?|minutes?|mins?)\b|\d\s*(?:k|m|g|t)\b|[+*/]', text):
        return False
    nums = [float(token) for token in re.findall(r'(?<![\w.])\d+(?:\.\d+)?(?![\w.])', text)]
    if not nums:
        return False
    from backend.services.normalization import CARDINALS
    nums.extend(CARDINALS[word] for word in re.findall(r'\b[a-z]+\b', text) if word in CARDINALS and word not in {'a', 'an'})
    return value not in nums
