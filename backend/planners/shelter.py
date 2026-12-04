from math import ceil

from backend.planners.inputs import Inputs, Plan, integer, number, strings
from backend.planners.inventory import Inventory
from backend.services.resolution import name_key


def population(inputs: Inputs, day) -> tuple[int | None, int | None, float | None]:
    def total(key):
        district = inputs.selected(key, '', day)
        if district is not None and not district['scope']:
            return integer(district['value'])
        groups = {str(row['scope'].get('group', row['entity'])): row['value'] for row in inputs.rows(key, day=day)
                  if row['scope'].get('group')}
        return sum(groups.values()) if groups and all(integer(value) is not None for value in groups.values()) else integer(inputs.get(key, day=day))

    families = total('family_count')
    people = total('population')
    household_size = number(inputs.get('people_per_family', day=day))
    if people is None and families is not None and household_size:
        people = ceil(families * household_size)
    elif household_size is None and people is not None and families:
        household_size = people / families
    return families, people, household_size


def allocate(inputs: Inputs, plan: Plan, engine, tables: dict, first=None) -> list[dict]:
    label = inputs.label(first) if first else None
    plan.rows('camps').clear()
    families, people, household = population(inputs, first)
    if families is None or people is None:
        plan.shortage('shelter', 'Family count or population is missing. Occupancy is unconfirmed.',
                      date=label, source_ids=inputs.sources('family_count', 'population', 'people_per_family', day=first))
    remaining_families, remaining_people = families or 0, people or 0
    camps = inputs.entities('camp_capacity')
    camps.sort(key=lambda camp: (-number(inputs.get('camp_priority', camp, first), 0), name_key(camp)))
    for camp in camps:
        inputs.check()
        capacity = integer(inputs.get('camp_capacity', camp, first))
        group_rules = [rule for rule in inputs.rules if rule['target'] == 'camps' and rule['operator'] == 'separate'
                       and engine.applies(rule, {'camp': camp, 'date': label})]
        separate = {group for rule in group_rules for group in strings(rule['value'])}
        declared_groups = inputs.entities('group_people', 'group_fraction')
        group_aliases = {name_key(name.replace('_', ' ')): name for name in declared_groups}
        group_names = [*sorted(separate), *[name for name in declared_groups if name_key(name.replace('_', ' ')) not in
                                          {name_key(group.replace('_', ' ')) for group in separate}]]
        usable = capacity or 0
        for rule in inputs.rules:
            if (rule['target'] == 'camps' and rule['property'] == 'population' and rule['operator'] == 'max'
                and rule['hardness'] == 'hard' and engine.applies(rule, {'camp': camp, 'date': label})):
                usable = min(usable, integer(rule['value'], usable))
        estimates = {}
        for group in group_names:
            entity = group_aliases.get(name_key(group.replace('_', ' ')), group)
            frac = number(inputs.get('group_fraction', entity, first))
            group_count = number(inputs.get('group_people', entity, first))
            if frac is None and group_count is not None and people:
                frac = group_count / people
            if frac is None or frac > 1:
                if group in separate:
                    usable = 0
                    plan.shortage('shelter', 'Separate group size is unknown. The camp is held.', camp=camp, date=label, group=group,
                                  source_ids=[rule['id'] for rule in group_rules])
                continue
            limits = [number(row['value']) for row in inputs.rows('camp_group_capacity', camp, first)
                      if name_key(str(row['scope'].get('group', ''))) == name_key(group)]
            limit = min((value for value in limits if value is not None), default=None)
            if limit is not None and frac > 0:
                usable = min(usable, int(limit / frac))
            estimates[group] = (frac, limit)
        count = min(remaining_families, int(usable / household)) if household else 0
        occupants = min(remaining_people, ceil(count * household)) if household else min(usable, remaining_people)
        if occupants > usable:
            count = max(0, count - 1)
            occupants = min(remaining_people, ceil(count * household))
        groups = []
        for group in group_names:
            fraction, group_capacity = estimates.get(group, (0, None))
            assigned_before = (people or 0) - remaining_people
            assigned = ceil((assigned_before + occupants) * fraction) - ceil(assigned_before * fraction)
            groups.append({'group': group, 'separate': group in separate, 'population': assigned,
                           'capacity': group_capacity if group_capacity is not None else assigned})
        ids = sorted(set(inputs.sources('camp_capacity', 'camp_group_capacity', 'camp_priority', entity=camp, day=first)
                         + inputs.sources('family_count', 'population', 'people_per_family', 'group_people', 'group_fraction', day=first)
                         + [rule['id'] for rule in group_rules]))
        row = {'camp': camp, 'date': label, 'capacity': capacity, 'population': occupants, 'families': count,
               'groups': groups, 'available_capacity': None if capacity is None else capacity - occupants,
               'priority': number(inputs.get('camp_priority', camp, first), 0), 'source_ids': ids,
               'rule': 'Keep households together, stay within camp capacity and reserve required separate areas.'}
        # Validate cumulative dated occupancy against previous dates and current allocations.
        history = plan.rows('camp_schedule') if first is not None else plan.rows('camps')
        failures = engine.candidate('camps', row, tables | {'camps': history}, partial=True)
        failures += engine.candidate('camp_schedule', row, tables, partial=True) if first is not None else []
        if failures or sum(group['population'] for group in groups if group['separate']) > occupants:
            plan.shortage('shelter', 'The proposed allocation cannot pass the camp rules.', camp=camp, date=label,
                          source_ids=ids, constraints=failures)
            row.update(population=0, families=0, available_capacity=capacity, held=True)
            for group in groups:
                group['population'] = 0
            count = occupants = 0
        plan.rows('camps').append(row)
        if first is not None:
            plan.rows('camp_schedule').append(row)
        remaining_families -= count
        remaining_people -= occupants
    plan.summary('shelter', families=families, population=people, people_per_family=household,
                 capacity=sum(row['capacity'] or 0 for row in plan.rows('camps')), camps=len(camps),
                 unallocated_families=None if families is None else remaining_families,
                 unallocated_people=None if people is None else remaining_people)
    plan.summary('shelter', allocated_families=sum(row['families'] for row in plan.rows('camps')),
                 allocated_people=sum(row['population'] for row in plan.rows('camps')))
    if remaining_families or remaining_people or not camps:
        plan.shortage('shelter', 'Shelter has unmet demand or no confirmed camp.', families=remaining_families,
                      people=remaining_people, date=label, source_ids=inputs.sources('camp_capacity', 'family_count', day=first))
    return sorted(plan.rows('camps'), key=lambda row: (-row['priority'], -row['population'], name_key(row['camp'])))


def bedding(inputs: Inputs, plan: Plan, ledger, camps: list[dict], day, tables: dict, inventory: dict, stocks: Inventory):
    rate = number(inputs.get('bedding_per_family', day=day))
    price = number(inputs.get('bedding_price', day=day))
    if rate is None:
        plan.shortage('shelter', 'Bedding requirement is unspecified.')
        return
    stock = int(stocks.refresh(inputs, 'bedding_stock', day, whole_units=True))
    for camp in camps:
        inputs.check()
        required = max(0, ceil(camp['families'] * rate) - inventory.get(camp['camp'], 0))
        if not required:
            continue
        from_stock = min(stock, required)
        stock -= from_stock
        purchased = 0
        ids = sorted(set(camp['source_ids'] + inputs.sources('bedding_stock', 'bedding_price', 'bedding_per_family', day=day)))
        if price is not None and required > from_stock:
            low, high = 0, required - from_stock
            first_probe = True
            while low < high:
                inputs.check()
                amount = high if first_probe else (low + high + 1) // 2
                first_probe = False
                expense = {'item': 'bedding', 'camp': camp['camp'], 'category': 'shelter',
                           'quantity': amount, 'cost': amount * price, 'source_ids': ids}
                candidate = {'camp': camp['camp'], 'date': inputs.label(day), 'required': required,
                             'stock': from_stock, 'purchased': amount, 'cost': amount * price,
                             'unfunded': required - from_stock - amount, 'source_ids': ids}
                if not ledger.engine.candidate('bedding', candidate, tables, partial=True) and ledger.quote([expense], day, tables) is not None:
                    low = amount
                else:
                    high = amount - 1
            if low:
                expense.update(quantity=low, cost=low * price)
                quote = ledger.quote([expense], day, tables)
                if quote is not None:
                    ledger.record(quote, day)
                    purchased = low
        plan.rows('bedding').append({'camp': camp['camp'], 'date': inputs.label(day), 'required': required,
                                     'stock': from_stock, 'purchased': purchased, 'cost': purchased * (price or 0),
                                     'unfunded': required - from_stock - purchased, 'source_ids': ids})
        inventory[camp['camp']] = inventory.get(camp['camp'], 0) + from_stock + purchased
        if required > from_stock + purchased and day == plan.days[-1]:
            plan.shortage('shelter', 'Bedding stock or eligible funds are insufficient.', camp=camp['camp'],
                          units=required - from_stock - purchased, date=inputs.label(day), source_ids=ids)
    stocks.consume_to(stock)
