import asyncio
import json
from time import monotonic
from pathlib import Path

import httpx

from backend.database.store import Store
from backend.main import create_app
from backend.services.orchestration import ingest
from backend.services.reports import messages, trace
from tests.test_foundation import settings_for

FIXTURES = Path(__file__).with_name('fixtures')


def fact(area, key, value, evidence, entity='', **fields):
    return {'area': area, 'property': key, 'value': value, 'entity': entity, 'evidence': evidence, **fields}


def rule(area, key, value, evidence, operator, target, **fields):
    return fact(area, key, value, evidence, **fields) | {'operator': operator, 'target': target}


def source(sender, day, *, facts=(), constraints=(), proposals=(), authority='authority', irrelevant=None):
    return {'anchor': f'{sender} | 07-{day}', 'sender': sender, 'date': f'07-{day}', 'authority': authority,
            'facts': list(facts), 'constraints': list(constraints), 'proposals': list(proposals), 'irrelevant': irrelevant}


def structured_initial():
    return [
        source('Field office', 10, facts=[fact('reading', 'family_count', 12, '12 displaced families'),
                                         fact('reading', 'people_per_family', 4, '4 people in each family')]),
        source('Relief coordinator', 11, facts=[fact('reading', 'operation_start', '07-15', '07-15 to 07-19'),
                                                fact('reading', 'operation_end', '07-19', '07-15 to 07-19'),
                                                fact('food', 'ration_kg_per_family_day', 2, '2 kg of rations daily')],
               constraints=[rule('reading', 'family_count', True, 'use the higher count', 'prefer_max', 'facts'),
                            rule('budget', 'action', 'transfer', 'No transfers between accounts', 'forbidden', 'transfers')]),
        source('Shelter lead', 11, facts=[fact('shelter', 'camp_capacity', 36, 'Pine Hall holds 36 people', 'Pine Hall'),
                                         fact('shelter', 'camp_capacity', 32, 'Cedar Annex holds 32 people', 'Cedar Annex'),
                                         fact('shelter', 'group_fraction', 0.5, 'Children are half the displaced population', 'children'),
                                         fact('shelter', 'bedding_per_family', 1, 'one bedding kit'),
                                         fact('shelter', 'bedding_price', 25, 'one bedding kit at 25 credits')],
               constraints=[rule('shelter', 'groups', 'children', 'a separate children section at both sites', 'separate', 'camps')]),
        source('Accounts officer', 12, authority='owner', facts=[
            fact('budget', 'fund_commitment', 200, '200 credits committed', 'Meal Account'),
            fact('budget', 'permitted_categories', ['food'], 'for food only', 'Meal Account'),
            fact('budget', 'fund_release', 130, '130 on 07-15', 'Meal Account', scope={'release_date': '07-15'}),
            fact('budget', 'fund_release', 70, '70 on 07-17', 'Meal Account', effective='07-17'),
            fact('budget', 'fund_commitment', 150, '150 credits available', 'Clinic Account'),
            fact('budget', 'fund_release', 150, '150 credits available', 'Clinic Account'),
            fact('budget', 'permitted_categories', ['medical'], 'for medical only', 'Clinic Account'),
            fact('budget', 'fund_commitment', 700, '700 credits available', 'Logistics Account'),
            fact('budget', 'fund_release', 700, '700 credits available', 'Logistics Account'),
            fact('budget', 'permitted_categories', ['shelter', 'transport'], 'for shelter and transport only', 'Logistics Account'),
        ]),
        source('Supplier Juniper', 10, authority='owner', facts=[fact('food', 'ration_price', 7, '7 credits per kg', 'Juniper')]),
        source('Supplier Juniper', 13, authority='owner', facts=[fact('food', 'ration_price', 2, '2 credits per kg', 'Juniper', supersedes=True),
                                                                  fact('food', 'free_delivery', True, 'free delivery hai', 'Juniper')]),
        source('Dispatch', 12, facts=[
            fact('transport', 'vehicle_capacity_kg', 26, 'carry 26 kg', 'Cargo Truck'),
            fact('transport', 'vehicle_count', 2, 'Two Cargo Trucks', 'Cargo Truck'),
            fact('transport', 'vehicle_kind', 'truck', 'Two Cargo Trucks', 'Cargo Truck'),
            fact('transport', 'vehicle_trip_cost', 6, '6 credits per trip', 'Cargo Truck'),
            fact('transport', 'vehicle_capacity_kg', 12, 'carries 12 kg', 'Clinic Van'),
            fact('transport', 'vehicle_count', 1, 'single Clinic Van', 'Clinic Van'),
            fact('transport', 'vehicle_kind', 'van', 'Clinic Van', 'Clinic Van'),
            fact('transport', 'vehicle_trip_cost', 3, '3 credits per trip', 'Clinic Van'),
            fact('transport', 'vehicle_capabilities', ['generator', 'cold_box'], 'generator and a cold box', 'Clinic Van'),
            fact('transport', 'route_options', ['Foundry Road', 'Canal Road'], 'Pine Hall can be reached by Foundry Road or Canal Road', 'Pine Hall'),
            fact('transport', 'route_options', ['Canal Road'], 'Cedar Annex is accessible by Canal Road', 'Cedar Annex'),
            fact('transport', 'closed_route', True, 'Foundry Road is closed', 'Foundry Road'),
        ]),
        source('Clinic coordinator', 13, facts=[fact('medical', 'units_per_person', 1, 'Each person needs one clinic pack', 'clinic pack'),
                                               fact('medical', 'medicine_price', 1, 'price 1 credit', 'clinic pack'),
                                               fact('transport', 'cargo_unit_weight_kg', 0.25, 'weight 0.25 kg per pack', 'clinic pack'),
                                               fact('medical', 'doctor_available_from', '09:00', '09:00 to 14:00', 'Doctor Hira'),
                                               fact('medical', 'doctor_available_until', '14:00', '09:00 to 14:00', 'Doctor Hira')],
               constraints=[rule('medical', 'capabilities', ['powered_cold_box'], 'Use a powered cold box for clinic packs',
                                 'requires', 'trips', match={'item': 'clinic pack'})]),
        source('Staff lead', 13, facts=[fact('shifts', 'volunteer_count', 9, '9 volunteers'),
                                      fact('shifts', 'camp_open', '08:00', '08:00 to 16:00'),
                                      fact('shifts', 'camp_close', '16:00', '08:00 to 16:00'),
                                      fact('shifts', 'shift_hours', 4, '4-hour shifts'),
                                      fact('shifts', 'shift_staff_min', 2, 'At least 2 volunteers'),
                                      fact('shifts', 'worker_max_hours', 6, 'No worker exceeds 6 hours')],
               constraints=[rule('shifts', 'max', 6, 'No worker exceeds 6 hours daily', 'max', '')]),
        source('Community organizer', 14, authority='reporter', facts=[fact('reading', 'family_count', 15, '15 families')]),
        source('Visiting journalist', 14, authority='unknown', irrelevant='Photography request unrelated to relief logistics.'),
    ]


def test_six_plans_and_live_updates(tmp_path):
    settings = settings_for(tmp_path)
    price = source('Supplier Juniper', 15, authority='owner', facts=[fact('food', 'ration_price', 3, '3 credits per kg',
                   'Juniper', effective='+1d', supersedes=True)])
    wrong = source('Dispatch', 16, proposals=[{'area': 'transport', 'action': 'trips',
                   'evidence': 'all the operation\'s rations in one Cargo Truck', 'record': {
                       'cargo_scope': 'all operation rations', 'item': 'ration', 'vehicle_kind': 'truck', 'vehicle': 'Cargo Truck',
                   }}])
    closed = source('Dispatch', 16, facts=[fact('transport', 'closed_route', True, 'Canal Road is now closed', 'Canal Road')])
    extracts = iter([structured_initial(), [price], [wrong], [closed]])

    def provider(request):
        assert request.url.path == '/v1/chat/completions'
        sent = json.loads(request.content)
        assert sent['response_format']['type'] == 'json_schema'
        reply = {'language': 'mixed', 'messages': next(extracts)}
        return httpx.Response(200, json={'model': 'test-provider-reported', 'choices': [{'message': {'content': json.dumps(reply)}}],
                                       'usage': {'prompt_tokens': 31, 'completion_tokens': 7, 'total_tokens': 38}})

    def submit(name):
        return asyncio.run(ingest(name, (FIXTURES / name).read_bytes(), settings, transport=httpx.MockTransport(provider)))

    first = submit('river-relief.txt')
    store = Store(settings.database_path)
    plan = store.latest_plan()
    assert first.status == 'completed' and first.source_count == len(structured_initial())
    assert plan['operation_dates'] == ['07-15', '07-16', '07-17', '07-18', '07-19']
    areas = plan['areas']
    assert set(areas) == {'shelter', 'food', 'transport', 'medical', 'budget', 'shifts'}
    assert areas['shelter']['summary']['families'] == 15
    assert areas['shelter']['summary']['population'] == 60
    for camp in areas['shelter']['tables']['camps']:
        assert camp['population'] <= camp['capacity']
        assert camp['groups'][0]['separate'] is True
    assert areas['food']['summary']['required_kg'] == 150
    assert areas['food']['summary']['delivered_kg'] < 150
    assert areas['transport']['tables']['fleet_requirements'][0]['theoretical_full_load_trips'] == 6
    assert all(trip['route'] == 'Canal Road' for trip in areas['transport']['tables']['trips'])
    clinic = [trip for trip in areas['transport']['tables']['trips'] if trip['category'] == 'medical']
    assert clinic and all('powered_cold_box' in trip['capabilities'] and trip['cargo_kg'] <= 12 for trip in clinic)
    assert areas['medical']['summary']['estimated_required_cost'] == 60
    assert areas['shifts']['summary']['covered_shifts'] == 20
    assert all(row['end'] <= '14:00' for row in areas['medical']['tables']['appointments'] if row['status'] == 'scheduled')
    assert all(row['category'] in row['fund_categories'] for row in areas['budget']['tables']['purchases'])
    meal_fund = next(account for account in areas['budget']['tables']['funds'] if account['fund'] == 'Meal Account')
    assert meal_fund['release_schedule'] == [{'date': '07-15', 'amount': 130}, {'date': '07-17', 'amount': 70}]
    assert any(row['status'] == 'irrelevant' for row in messages(store))
    assert any(row['status'] == 'stale' for row in store.claims('fact'))
    assert not [row for row in plan['validation'] if row['status'] == 'violation']

    update = submit('river-price.txt')
    priced = store.latest_plan()
    assert update.outcome == 'updated' and priced['version'] != plan['version']
    quotes = {row['date']: row['price_per_kg'] for row in priced['areas']['food']['tables']['procurement'] if row['status'] == 'quote'}
    assert quotes['07-15'] == 2 and quotes['07-16'] == 3
    invalid = submit('river-wrong.txt')
    assert invalid.rejected == 1 and invalid.outcome == 'rejected'
    assert store.latest_plan() == priced
    rejection = store.claims('proposal')[0]
    assert rejection['checks'][0]['actual'] == 150 and rejection['checks'][0]['permitted'] == 26
    assert rejection['checks'][0]['source_ids']
    valid = submit('river-closure.txt')
    assert valid.outcome == 'updated'
    assert store.latest_plan()['areas']['transport']['tables']['trips'] == []
    assert store.latest_plan()['areas']['food']['summary']['unmet_kg'] == 150
    duplicate = submit('river-closure.txt')
    assert duplicate.outcome == 'duplicate'
    report = trace(store)
    assert [run['usage']['calls'] for run in report['runs']] == [1, 1, 1, 1, 0]
    assert report['cumulative_usage']['reported_tokens']['total_tokens'] == 152
    assert set(item.name for item in settings.output_path.iterdir()) == {'final_plan.json', 'final_plan.txt', 'full_trace.json', 'full_trace.txt',
                                                                                 'validation_report.json', 'rejected_messages.json', 'update_history.json'}
    assert json.loads((settings.output_path / 'final_plan.json').read_text(encoding='utf-8')) == store.latest_plan()
    rejected = json.loads((settings.output_path / 'rejected_messages.json').read_text(encoding='utf-8'))
    assert any(any(claim['status'] == 'rejected' for claim in row['claims']) for row in rejected)
    assert json.loads((settings.output_path / 'update_history.json').read_text(encoding='utf-8'))[-1]['outcome'] == 'duplicate'

    async def read_api():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(settings)), base_url='http://test') as client:
            for path in ['health', 'dashboard', 'plan', 'messages', 'facts', 'constraints', 'trace', 'updates', 'validation',
                         'exports/plan', 'exports/trace?format=txt', *(f'plan/{area}' for area in areas)]:
                response = await client.get(f'/api/{path}')
                assert response.status_code == 200, (path, response.text)
            validation = (await client.get('/api/validation')).json()
            assert validation['proposals'][0]['status'] == 'rejected'
            assert (await client.get('/api/exports/trace?format=txt')).headers['content-disposition'].endswith('full_trace.txt"')

    asyncio.run(read_api())


def test_population_staffing_and_new_condition(tmp_path):
    settings = settings_for(tmp_path)
    changed_population = source('Field office', 15, facts=[fact('reading', 'family_count', 18, '18 displaced families',
                               effective='07-16', supersedes=True)])
    staffing = source('Staff lead', 16, facts=[fact('shifts', 'volunteer_count', 5, 'only 5 volunteers', supersedes=True)])
    restriction = source('Dispatch', 16, constraints=[rule('transport', 'capabilities', ['generator'],
                         'If a Cedar Annex delivery is heavier than 10 kg, its vehicle must have a generator',
                         'requires', 'trips', match={'camp': 'Cedar Annex'}, when={'cargo_kg': {'op': 'gt', 'value': 10}})])
    extracted = iter([structured_initial(), [changed_population], [staffing], [restriction]])

    def provider(request):
        return httpx.Response(200, json={'model': 'test-provider', 'choices': [{'message': {'content': json.dumps({
            'language': 'mixed', 'messages': next(extracted),
        })}}]})

    def submit(name):
        return asyncio.run(ingest(name, (FIXTURES / name).read_bytes(), settings, transport=httpx.MockTransport(provider)))

    assert submit('river-relief.txt').status == 'completed'
    store = Store(settings.database_path)
    assert submit('river-population.txt').outcome == 'updated'
    populated = store.latest_plan()
    assert populated['areas']['shelter']['summary']['families'] == 18
    assert populated['areas']['shelter']['summary']['unallocated_families'] == 1
    assert populated['areas']['food']['summary']['required_kg'] == 174
    update = submit('river-staffing.txt')
    assert update.affected_areas == ['shifts']
    staffing_plan = store.latest_plan()
    assert staffing_plan['areas']['medical'] == populated['areas']['medical']
    assert staffing_plan['areas']['budget'] == populated['areas']['budget']
    assert staffing_plan['areas']['shifts']['summary']['unfilled_positions'] > 0

    assert submit('river-constraint.txt').status == 'completed'
    trips = store.latest_plan()['areas']['transport']['tables']['trips']
    assert all('generator' in trip['capabilities'] for trip in trips if trip['camp'] == 'Cedar Annex' and trip['cargo_kg'] > 10)
    assert any(row['property'] == 'capabilities' and row['operator'] == 'requires' for row in store.claims('constraint'))


def test_failed_update_deadline_leaves_committed_plan(tmp_path):
    settings = settings_for(tmp_path, update_deadline=0.6)

    async def provider(request):
        raw = json.loads(request.content)['messages'][-1]['content']
        if raw == 'A delayed update':
            await asyncio.sleep(3)
        data = {'language': 'english', 'messages': [{'anchor': raw}]}
        return httpx.Response(200, json={'model': 'fixture', 'choices': [{'message': {'content': json.dumps(data)}}]})

    transport = httpx.MockTransport(provider)
    asyncio.run(ingest('initial.txt', b'Initial message', settings, transport=transport))
    store = Store(settings.database_path)
    baseline = store.latest_plan()
    started = monotonic()
    failed = asyncio.run(ingest('slow-update.txt', b'A delayed update', settings, transport=transport))
    assert monotonic() - started < 2
    assert failed.error_code == 'deadline'
    assert store.latest_plan() == baseline
    assert len(store.calls(failed.run_id)) == 1
    assert store.calls(failed.run_id)[0]['total_tokens'] is None
