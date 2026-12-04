import re

from backend.schemas.reading import locate_quote

FACT_SCOPE = {'ration_price', 'free_delivery', 'delivers_to', 'available_quantity'}
MEDICINE = {'medicine_price', 'medicine_quantity', 'units_per_person', 'units_per_family', 'medicine_stock',
            'medicine_capabilities'}
TIME_RANGE = re.compile(r'\b(\d{1,2})(?::(\d\d))?\s*(am|pm)?\s*(?:\bto\b|\buntil\b|[-–])\s*(\d{1,2})(?::(\d\d))?\s*(am|pm)?\b', re.IGNORECASE)
SHIFT_LENGTH = re.compile(r'\b(\d+(?:\.\d+)?)\s*(?:-\s*)?hours?\s+shifts?\b', re.IGNORECASE)
WORK_LIMIT = re.compile(r'\b(?:work\w*|duty)\b[\s\S]{0,75}\b(?:each day|daily|a day|per day)\b', re.IGNORECASE)
CARDINALS = {'a': 1, 'an': 1, 'one': 1, 'single': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5,
             'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'ek': 1, 'do': 2, 'teen': 3}
GENERAL_CAMPS = {'camp', 'camps', 'each camp', 'all camps', 'every camp', 'any camp', 'all sites', 'each site'}
GENERAL_STAFF = {'person', 'people', 'staff', 'volunteer', 'volunteers', 'worker', 'workers', 'each volunteer', 'everyone'}
EXPENSE_CATEGORIES = {'food': 'food|rations?', 'medical': 'medical|medicine|health', 'shelter': 'shelter|bedding',
                      'transport': 'transport|logistics', 'shifts': 'volunteers?|staffing|shifts'}
MONTHS = {month: index for index, month in enumerate(
    ('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'), 1)}


def normalize_date(value, evidence: str):
    if isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', value) and value[:4] not in evidence:
        return value[5:]
    if isinstance(value, str) and re.fullmatch(r'\d{2}-\d{2}', value):
        first, second = value.split('-')
        if int(first) > 12 and 1 <= int(second) <= 12:
            return f'{second}-{first}'
    if isinstance(value, str):
        words = re.fullmatch(r'\s*(\d{1,2})\s+([A-Za-z]{3,9})(?:\s+(\d{4}))?\s*', value)
        if words:
            day, name, year = words.groups()
            month = MONTHS.get(name[:3].casefold())
            if month and 1 <= int(day) <= 31:
                date_key = f'{month:02}-{int(day):02}'
                return f'{year}-{date_key}' if year and year in evidence else date_key
    return value


def release_scope(fact: dict) -> None:
    quote = fact['evidence']
    if 'release_date' in fact['scope']:
        fact['scope']['release_date'] = normalize_date(fact['scope']['release_date'], quote)
        return
    pattern = r'\b(?:on|from)\s+((?:\d{4}-)?\d{2}-\d{2}|\d{1,2}\s+[A-Za-z]{3,9}(?:\s+\d{4})?)\b'
    matched = re.search(pattern, quote, re.IGNORECASE)
    if matched:
        value = normalize_date(matched.group(1), quote)
        if re.fullmatch(r'(?:\d{4}-)?\d{2}-\d{2}', value):
            fact['scope']['release_date'] = value
    elif re.search(r'\b(?:will|scheduled|due|pending|later)\b', quote, re.IGNORECASE):
        fact['scope']['release_date'] = 'unknown'


def time_value(hour: str, minute: str | None, period: str | None) -> str | None:
    hour_num, minute_num = int(hour), int(minute or 0)
    if period:
        if not 1 <= hour_num <= 12:
            return None
        hour_num = hour_num % 12 + (12 if period.casefold() == 'pm' else 0)
    return f'{hour_num:02}:{minute_num:02}' if 0 <= hour_num < 24 and 0 <= minute_num < 60 else None


def measure(area: str, key: str, value, evidence: str, subject: str = '', **values):
    return {'area': area, 'property': key, 'value': value, 'entity': subject, 'unit': '', 'scope': {},
            'effective': None, 'expires': None, 'kind': 'fact', 'supersedes': False, 'evidence': evidence,
            'grounded': True, **values}


def align_staff(source: dict, facts: list[dict]) -> list[dict]:
    staff_facts = [value for value in facts if value['area'] == 'shifts']
    staff_rules = [value for value in source['constraints'] if value['area'] == 'shifts' and value.get('grounded', True)]
    if not staff_facts and not staff_rules:
        return facts
    distinct = {fact['property'] for fact in staff_facts}
    for rule in staff_rules:
        quote = rule['evidence']
        key = rule['property']
        if type(rule['value']) not in (int, float):
            continue
        if key == 'shift_staff_min' and key not in distinct:
            name = '' if rule['entity'].casefold() in GENERAL_CAMPS else rule['entity']
            facts.append(measure('shifts', key, rule['value'], quote, name))
        if key in {'worker_max_hours', 'volunteer_max_hours', 'person_max_hours'} or (
            key in {'shift_hours', 'max', 'hours', 'max_hours'} and WORK_LIMIT.search(quote)
        ):
            if 'worker_max_hours' not in distinct:
                name = '' if rule['entity'].casefold() in GENERAL_STAFF else rule['entity']
                facts.append(measure('shifts', 'worker_max_hours', rule['value'], quote, name))
    raw = source['raw']
    if 'shift_hours' not in distinct and (duration := SHIFT_LENGTH.search(raw)):
        facts.append(measure('shifts', 'shift_hours', float(duration.group(1)), duration.group()))
    if {'camp_open', 'camp_close'} - distinct:
        for schedule in TIME_RANGE.finditer(raw):
            sh, sm, sp, eh, em, ep = schedule.groups()
            if not ((sp and ep) or (sm is not None and em is not None)):
                continue
            context = raw[max(0, schedule.start() - 50):schedule.start()].casefold()
            if not re.search(r'\b(?:camps?|sites?|shelters?|centres?|centers?)\b', context):
                continue
            for key, time in (('camp_open', time_value(sh, sm, sp)), ('camp_close', time_value(eh, em, ep))):
                if key not in distinct and time is not None:
                    facts.append(measure('shifts', key, time, schedule.group()))
            break
    return facts


def split_funds(facts: list[dict]) -> list[dict]:
    accounts = {}
    for index, fact in enumerate(facts):
        if fact['property'] == 'fund_commitment':
            accounts.setdefault(fact['entity'], []).append(index)
    for name, indexes in accounts.items():
        if len(indexes) < 2:
            continue
        bounds = list(zip(indexes, indexes[1:] + [len(facts)]))
        categories = [next((tuple(item['value']) for item in facts[start:end] if item['entity'] == name
                            and item['property'] == 'permitted_categories' and isinstance(item['value'], list)), ())
                      for start, end in bounds]
        if (not all(categories) or not all(all(isinstance(value, str) for value in group) for group in categories)
            or len({tuple(sorted(group)) for group in categories}) != len(indexes)):
            continue
        for (start, end), group in zip(bounds, categories):
            label = f'{name} | {" and ".join(group).title()} fund' if name else f'{" and ".join(group).title()} fund'
            for item in facts[start:end]:
                if item['area'] == 'budget' and item['entity'] == name:
                    item['entity'] = label
    return facts


def recover_categories(facts: list[dict]) -> list[dict]:
    completed = []
    for index, record in enumerate(facts):
        completed.append(record)
        if record['property'] != 'fund_commitment' or not record.get('grounded', True):
            continue
        entity = record['entity']
        upcoming = []
        for entry in facts[index + 1:]:
            if entry['property'] == 'fund_commitment' and entry['entity'] == entity:
                break
            upcoming.append(entry)
        if any(item['property'] == 'permitted_categories' and item['entity'] == entity for item in upcoming):
            continue
        quote = record['evidence']
        if not re.search(r'\b(?:only|exclusively|restricted)\b', quote, re.IGNORECASE):
            continue
        categories = [key for key, words in EXPENSE_CATEGORIES.items() if re.search(rf'\b(?:{words})\b', quote, re.IGNORECASE)]
        if categories:
            completed.append(measure('budget', 'permitted_categories', categories, quote, entity))
    return completed


def normalize_facts(source: dict) -> list[dict]:
    facts = []
    for item in source['facts']:
        fact = {**item, 'scope': dict(item['scope'])}
        key = fact['property']
        evidence = fact['evidence']
        if key in {'operation_start', 'operation_end'}:
            fact['value'] = normalize_date(fact['value'], evidence)
        for date_key in ('effective', 'expires'):
            fact[date_key] = normalize_date(fact[date_key], source['raw'])
        if key in FACT_SCOPE:
            sender = supplier_identity(source)
            if sender and not fact['scope'].get('supplier'):
                fact['entity'] = sender
        if key in MEDICINE and not fact['entity']:
            label = re.search(r'\b(?:medicine|medical|clinic)\s+(?:packs?|kits?)\b', evidence, re.IGNORECASE)
            fact['entity'] = label.group().casefold().rstrip('s') if label else 'Unspecified medicine'
        if key == 'medicine_quantity' and fact['value'] == 1 and re.search(r'\bper\s+(?:person|patient|family)\b', evidence, re.IGNORECASE):
            fact['property'] = 'units_per_family' if re.search(r'\bper\s+family\b', evidence, re.IGNORECASE) else 'units_per_person'
        if key in {'person_max_hours', 'max_work_hours'}:
            fact['property'] = 'worker_max_hours'
        if fact['property'] == 'worker_max_hours' and fact['entity'].casefold() in GENERAL_STAFF:
            fact['entity'] = ''
        if key == 'shift_hours' and re.search(r'\b(?:works?|working)\b.*\b(?:a day|daily|per day)\b', evidence, re.IGNORECASE):
            fact['property'] = 'worker_max_hours'
        if key in {'camp_open', 'camp_close', 'shift_hours', 'shift_staff_min'} and fact['entity'].casefold() in GENERAL_CAMPS:
            fact['entity'] = ''
        if key == 'fund_release' and isinstance(fact['value'], dict):
            dated = [fact | {'value': amount, 'scope': fact['scope'] | {'release_date': normalize_date(day, evidence)}}
                     for day, amount in fact['value'].items() if re.fullmatch(r'(?:\d{4}-)?\d{2}-\d{2}', day)]
            if dated:
                facts.extend(dated)
                continue
        if key == 'fund_release':
            release_scope(fact)
        if key == 'group_people' and type(fact['value']) in (int, float) and (fact['unit'] in {'%', 'percent'} or '%' in evidence):
            fact.update(property='group_fraction', value=fact['value'] / 100, unit='fraction')
        facts.append(fact)
    facts = align_staff(source, facts)
    keys = {(row['property'], row['entity']) for row in facts if row.get('grounded', True)}
    for row in list(facts):
        if row.get('grounded') is False:
            continue
        evidence, entity = row['evidence'], row['entity']
        if row['property'] == 'bedding_price' and ('bedding_per_family', entity) not in keys:
            if re.search(r'\b(?:bedding|kit)\b.*\bper\s+(?:family|household)\b', evidence, re.IGNORECASE | re.DOTALL):
                facts.append(measure('shelter', 'bedding_per_family', 1, evidence, entity))
        if row['property'] == 'medicine_price' and re.search(r'\b(?:packs?|kits?)\b', evidence, re.IGNORECASE):
            basis = 'units_per_family' if re.search(r'\bper\s+(?:family|household)\b', evidence, re.IGNORECASE) else 'units_per_person'
            if (basis, entity) not in keys and re.search(r'\bper\s+(?:person|patient|family|household)\b', evidence, re.IGNORECASE):
                facts.append(measure('medical', basis, 1, evidence, entity))
        if row['property'] == 'vehicle_capacity_kg' and ('vehicle_count', entity) not in keys:
            kinds = r'(?:truck|pickup|van|boat|tractor|bus|ambulance)(?:s|es)?'
            count_pattern = re.compile(rf'\b({"|".join(CARDINALS)}|\d+)\s+(?:[\w-]+\s+){{0,2}}{kinds}\b', re.IGNORECASE)
            proofs = {str(item['entity']): item['evidence'] for item in facts if item['property'] == 'vehicle_kind' and item.get('grounded', True)}
            count_evidence = evidence if count_pattern.search(evidence) else proofs.get(entity, '')
            count = count_pattern.search(count_evidence)
            if count:
                phrase = count.group(1).casefold()
                quantity = int(phrase) if phrase.isdecimal() else CARDINALS[phrase]
                common = re.sub(r'[_ -]?\d+$', '', entity.casefold())
                alternatives = {item['entity'] for item in facts if item['property'] == 'vehicle_capacity_kg' and
                                (item['evidence'] == evidence or proofs.get(item['entity']) == count_evidence) and
                                re.sub(r'[_ -]?\d+$', '', item['entity'].casefold()) == common}
                if len(alternatives) == 1 and (('vehicle_count', common) not in keys or entity == common):
                    facts.append(measure('transport', 'vehicle_count', quantity, count_evidence, entity))
                elif len(alternatives) == quantity:
                    facts.append(measure('transport', 'vehicle_count', 1, count_evidence, entity))
    for rule in source['constraints']:
        key = rule['property']
        if (key in {'doctor_available_until', 'doctor_available_from'} and rule.get('grounded', True) and
            rule['entity'] and isinstance(rule['value'], str) and re.fullmatch(r'\d\d:\d\d', rule['value']) and
            (key, rule['entity']) not in keys):
            facts.append(measure('medical', key, rule['value'], rule['evidence'], rule['entity'],
                                 effective=rule['effective'], expires=rule['expires']))
    facts = split_funds(recover_categories(facts))
    scheduled = {row['entity'] for row in facts if row['property'] == 'fund_release'}
    for row in list(facts):
        if row['property'] != 'fund_commitment' or row['entity'] in scheduled or not row.get('grounded', True):
            continue
        quote = row['evidence'].casefold().strip()
        existing = re.search(r'\b(?:available|on hand|balance)\b', quote) or re.match(r'[^.!?]{1,50}\bfund\s+(?:rs\.?|pkr|usd|\$|€|£)\s*[\d,]', quote)
        if existing and not re.search(r'\b(?:commit(?:ted|ment)?|pledge|will|subject to)\b', quote):
            facts.append(row | {'property': 'fund_release', 'basis': 'Existing cash balance stated without a later release.'})
            scheduled.add(row['entity'])
    return facts


def supplier_identity(source: dict) -> str | None:
    header = re.match(r'^\s*([^:\r\n]{2,60}):', source['raw'])
    if header and re.search(r'\b(?:supplier|vendor|seller)\b', header.group(1), re.IGNORECASE):
        return ' '.join(header.group(1).split())
    sender = source['sender']
    if sender and re.search(r'\b(?:supplier|vendor|seller)\b', sender, re.IGNORECASE):
        return sender
    return None


# Recover only explicit, destination-specific access clauses. Do not fuzzy-match
# arbitrary quotations or silently turn a binding rule into a soft preference.
ACCESS_VEHICLE = r'(pickup|truck|van|boat|tractor|bus|ambulance|helicopter|motorcycle)'


def access_clauses(raw: str, camps: set[str]) -> list[dict]:
    clauses = []
    for camp in sorted(camps):
        name = r'\s+'.join(map(re.escape, camp.split()))
        patterns = [
            rf'(?<!\w){name}(?!\w)\s+sirf\s+(?:4x4\s+)?{ACCESS_VEHICLE}s?\s+se\s+(?:pohanch|pahunch|ponch)\s+sakte\s+hain\b',
            rf'(?<!\w){name}(?!\w)\s+(?:is\s+)?(?:accessible|reachable)\s+only\s+(?:by\s+)?(?:a\s+|the\s+|4x4\s+)?{ACCESS_VEHICLE}s?\b',
            rf'(?<!\w){name}(?!\w)\s+can\s+only\s+be\s+(?:reached|accessed)\s+by\s+(?:a\s+|the\s+|4x4\s+)?{ACCESS_VEHICLE}s?\b',
            rf'\bonly\s+(?:a\s+|the\s+|4x4\s+)?{ACCESS_VEHICLE}s?\b\s+(?:can\s+)?(?:reach|access|enter|serve)\s+(?:the\s+)?{name}(?!\w)',
            rf'(?<!\w){name}(?!\w)\s*(?:is\s+)?(?:accessible|reachable)\s+(?:by\s+)?(?:a\s+|the\s+|4x4\s+)?{ACCESS_VEHICLE}s?\s+only\b',
        ]
        for pattern in patterns:
            for hit in re.finditer(pattern, raw, re.IGNORECASE):
                # Do not infer an unconditional restriction from a conditional or
                # time-bounded sentence, or from a multi-vehicle list.
                start = max(raw.rfind(mark, 0, hit.start()) for mark in ('.', '!', '?', ';')) + 1
                ends = [raw.find(mark, hit.end()) for mark in ('.', '!', '?', ';')]
                end = min([idx for idx in ends if idx >= 0] or [len(raw)])
                sentence = raw[start:end]
                if re.search(r'\b(?:if|unless|until|after|before|during|except|when|tomorrow|today|agar|jab|tak|kal|not|no longer)\b', sentence, re.I):
                    continue
                if re.match(r'\s*(?:,|or\b|and\b|ya\b|aur\b)\s*(?:(?:a|the|4x4)\s+)?' + ACCESS_VEHICLE, raw[hit.end():], re.I):
                    continue
                clauses.append({'entity': camp, 'value': [hit.group(1).casefold()], 'evidence': hit.group()})
    return clauses


def repair_access(rule: dict, clauses: list[dict]) -> dict:
    if rule['area'] != 'transport' or rule['property'] not in {'vehicle_kind', 'allowed_vehicle_kinds', 'route', 'closed_route'}:
        return rule
    if rule['operator'] not in {'allowed', 'eq'} or rule['match'] or rule['when'] or rule['scope'] or rule['effective'] or rule['expires']:
        return rule
    if rule.get('grounded', True):
        return rule
    value = rule['value'] if isinstance(rule['value'], list) else [rule['value']]
    if len(value) != 1:
        return rule
    # Some model responses encode an access restriction as a boolean road closure.
    # Reclassify only when the quoted language itself specifies the same access rule.
    mislabeled_access = rule['property'] in {'route', 'closed_route'} and value[0] is True
    if not mislabeled_access and not isinstance(value[0], str):
        return rule
    # Require matching vehicle and the same distinctive access phrase from the
    # original quotation, not just a similar destination name.
    proposed = ' '.join(rule['evidence'].casefold().split())
    candidates = []
    for clause in clauses:
        if not mislabeled_access and value[0].casefold() != clause['value'][0]:
            continue
        literal = ' '.join(clause['evidence'].casefold().split())
        tail = re.search(r'\b(?:only|sirf)\b.*', literal)
        if tail and len(tail.group().split()) >= 4 and tail.group() in proposed:
            candidates.append(clause)
        elif rule['entity'].casefold() == clause['entity'].casefold() and literal in proposed:
            candidates.append(clause)
    unique = {(row['entity'], tuple(row['value'])): row for row in candidates}
    if len(unique) != 1:
        return rule
    recovered = next(iter(unique.values()))
    return rule | recovered | {'grounded': True, 'target': 'trips', 'property': 'vehicle_kind',
                               'operator': 'allowed', 'hardness': 'hard',
                               'grounding_repair': 'Recovered explicit destination access clause from original source.',
                               'original_evidence': rule['evidence'], 'original_entity': rule['entity'],
                               'original_property': rule['property'], 'original_value': rule['value']}


def normalize_constraints(source: dict, facts: list[dict], camps: set[str]) -> list[dict]:
    rules = []
    clauses = access_clauses(source['raw'], camps)
    for item in source['constraints']:
        rule = repair_access({**item, 'match': dict(item['match'])}, clauses)
        prop, target, op = rule['property'], rule['target'], rule['operator']
        if rule.get('grounded') is False and rule['area'] == 'transport' and prop in {'route', 'closed_route'}:
            quote = rule['evidence'].strip(' \t\r\n\'"“”‘’')
            suffix = re.search(r'\b(bridge|road|highway|crossing|route)\b\s+(\S.*)', quote, re.IGNORECASE | re.DOTALL)
            if suffix and len(suffix.group(2).split()) >= 4:
                span = locate_quote(suffix.group(), source['raw'])
                if span:
                    before = source['raw'][:span[0]]
                    label = re.search(r'\b([A-Z][\w-]*(?:[ \t]+[A-Z][\w-]*){0,2})[ \t]+$', before)
                    literal = source['raw'][span[0]:span[1]]
                    if label and re.search(r'\b(closed|blocked|band)\b', literal, re.IGNORECASE):
                        roadway = label.group(1) + ' ' + literal.split()[0]
                        rule.update(grounded=True, target='trips', property='route', entity=roadway, operator='forbidden',
                                    value=roadway, evidence=source['raw'][label.start(1):span[1]])
                        prop, target, op = rule['property'], rule['target'], rule['operator']
        if rule['entity'].casefold() in GENERAL_CAMPS:
            rule['entity'] = ''
        if op == 'forbidden' and (prop in {'transfer', 'transfers', 'fund_transfer'} or prop == 'action' and target == 'transfers'
                                  or rule['area'] == 'budget' and rule['value'] in ('transfer', 'fund_transfer')):
            rule.update(target='transfers', property='action', value='transfer')
        elif prop == 'allowed_vehicle_kinds' and op in {'eq', 'allowed', 'neq', 'forbidden'}:
            if op in {'eq', 'allowed'} and re.search(r'\b(?:only|sirf)\b', rule['evidence'], re.IGNORECASE):
                rule.update(target='trips', property='vehicle_kind', operator='allowed')
            elif op in {'neq', 'forbidden'}:
                rule.update(target='trips', property='vehicle_kind', operator='forbidden')
            else:
                rule.update(target='trips', property='vehicle_kind', operator='unresolved')
        elif prop in {'route', 'closed_route'} and target in {'', 'trips'} and rule['entity'] and rule['value'] is True and op in {'eq', 'forbidden'}:
            quote = rule['evidence'].casefold()
            vehicle = r'(pickup|truck|van|boat|tractor|bus|ambulance)'
            restricted = re.search(rf'\b(?:only|sirf)\b[^.!?]{{0,32}}\b{vehicle}\b', quote)
            restricted = restricted or re.search(rf'\b{vehicle}\s+only\b', quote)
            if restricted and not re.search(r'\b(?:closed|blocked|band)\b', quote):
                rule.update(target='trips', property='vehicle_kind', operator='allowed', value=[restricted.group(1)])
            elif re.search(r'\b(?:closed|blocked|band)\b', quote):
                rule.update(target='trips', property='route', operator='forbidden', value=rule['entity'])
            else:
                rule.update(operator='unresolved')
        elif (rule['area'] == 'shifts' and type(rule['value']) in (int, float) and
              (prop in {'worker_max_hours', 'volunteer_max_hours', 'person_max_hours'} and op not in {'min', 'sum_min'} or
               target in {'', 'shifts', 'assignments'} and op in {'eq', 'max', 'unresolved'} and
               prop in {'shift_hours', 'hours', 'max', 'max_hours'} and WORK_LIMIT.search(rule['evidence']))):
            rule.update(target='assignments', property='hours', operator='sum_max', group_by=['worker', 'date'])
            if rule['entity'].casefold() in GENERAL_STAFF:
                rule['entity'] = ''
        elif prop == 'shift_staff_min' and target in {'', 'shifts', 'slots'} and op in {'eq', 'min'}:
            rule.update(target='slots', property='staff', operator='min')
        elif prop == 'shift_hours' and target in {'', 'shifts'} and SHIFT_LENGTH.search(rule['evidence']):
            rule.update(target='slots', property='hours', operator='eq', value=float(SHIFT_LENGTH.search(rule['evidence']).group(1)))
            if rule['entity'].casefold() in {'shift', 'shifts', 'each shift', 'every shift'}:
                rule['entity'] = ''
        elif prop in {'doctor_available_until', 'doctor_available_from'} and isinstance(rule['value'], str) and re.fullmatch(r'\d\d:\d\d', rule['value']):
            interval = ['00:00', rule['value']] if prop == 'doctor_available_until' else [rule['value'], '24:00']
            if rule['entity']:
                rule['match'].setdefault('worker', rule['entity'])
            rule.update(target='assignments', property='interval', operator='window', value=interval)
        if rule['area'] == 'shelter' and op == 'separate' and target in {'', 'camps'}:
            rule.update(target='camps', property='groups')
            candidates = {fact['entity'] for fact in facts if fact['property'] in {'group_fraction', 'group_people'} and fact['entity']}
            if rule['value'] is True and len(candidates) == 1:
                rule['value'] = next(iter(candidates))
        if prop in {'requires', 'vehicle_capabilities', 'capabilities', 'medicine_capabilities'} and op == 'requires':
            rule.update(target='trips', property='capabilities')
            if rule['area'] == 'medical' and not rule['match'] and re.search(r',|\band\b', rule['entity']):
                items = [item.strip() for item in re.split(r',|\band\b', rule['entity']) if item.strip()]
                rule.update(entity='', match={'item': items})
        if rule['property'] == 'capabilities' and op == 'requires' and not rule['match'] and not rule['entity']:
            equipment = rule['value'] if isinstance(rule['value'], list) else [rule['value']]
            subject = re.match(r'^\s*([\w, -]{2,85}?)\s+(?:must|shall|require(?:s)?|need(?:s)?\s+to)\b',
                               rule['evidence'].casefold())
            names = (re.split(r'\s*(?:,|\band\b|\bor\b)\s*', subject.group(1).strip())
                     if subject and any(item in equipment for item in ('cold_box', 'powered_cold_box')) and
                     not re.search(r'\b(?:all|shipments?|vehicles?|journeys?|trips?|cargo|deliveries|supplies)\b', subject.group(1)) else [])
            if names:
                rule['match']['item'] = sorted({name for term in names if term for name in (term, term.rstrip('s'))})
        for key in ('effective', 'expires'):
            rule[key] = normalize_date(rule[key], source['raw'])
        rules.append(rule)
    group_rules = [rule for rule in rules if rule['operator'] == 'separate' and rule.get('grounded', True)]
    for fact in facts:
        if fact['property'] not in {'group_fraction', 'group_people'} or not fact['entity'] or not fact.get('grounded', True):
            continue
        name = fact['entity']
        if any(name.casefold().replace('_', ' ') in str(rule['value']).casefold().replace('_', ' ') for rule in group_rules):
            continue
        group = r'\s+(?:(?:and|or)\s+)?'.join(map(re.escape, name.replace('_', ' ').split()))
        statement = re.search(rf'\bseparate\s+(?:section|area|space|zone)\s+for\s+{group}\b', source['raw'], re.IGNORECASE)
        if statement:
            rules.append({**fact, 'property': 'groups', 'value': name, 'target': 'camps', 'operator': 'separate',
                          'hardness': 'hard', 'evidence': statement.group(), 'entity': '', 'match': {}, 'when': {}, 'group_by': []})
    if any(row['area'] == 'transport' for row in [*facts, *rules]):
        for clause in clauses:
            if any(row['target'] == 'trips' and row['property'] == 'vehicle_kind'
                   and row['entity'].casefold() == clause['entity'].casefold()
                   and row['operator'] == 'allowed' and row.get('grounded', True)
                   and row['value'] == clause['value'] and not row['when'] and not row['match']
                   for row in rules):
                continue
            rules.append({'area': 'transport', 'target': 'trips', 'property': 'vehicle_kind',
                          'operator': 'allowed', 'hardness': 'hard', 'effective': None, 'expires': None,
                          'match': {}, 'when': {}, 'group_by': [], 'unit': '', 'scope': {},
                          'supersedes': False, 'grounded': True, **clause})
    # A road beyond a landmark is not the landmark itself. Keep an explicit
    # closure as its own binding rule when a model conflates access and closure.
    if any(row['area'] == 'transport' for row in [*facts, *rules]):
        closure = re.compile(r'(?P<route>(?-i:[A-Z])[\w-]*(?:[ \t]+(?-i:[A-Z])[\w-]*){0,4}\s+ke\s+baad\s+wali\s+(?:sarak|sadak|road|raasta))\s+band\s+hai\b', re.I)
        for hit in closure.finditer(source['raw']):
            route = hit.group('route')
            if any(row['target'] == 'trips' and row['property'] == 'route' and row['operator'] == 'forbidden'
                   and row.get('grounded', True) and row['value'] == route for row in rules):
                continue
            rules.append({'area': 'transport', 'target': 'trips', 'property': 'route',
                          'entity': route, 'operator': 'forbidden', 'value': route,
                          'evidence': hit.group(), 'hardness': 'hard', 'effective': None,
                          'expires': None, 'match': {}, 'when': {}, 'group_by': [], 'unit': '',
                          'scope': {}, 'supersedes': False, 'grounded': True})
    return rules
