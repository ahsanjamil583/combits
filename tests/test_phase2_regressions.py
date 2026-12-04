from time import monotonic

from backend.planners.inputs import Inputs
from backend.schemas.reading import Extraction
from backend.services.normalization import access_clauses
from backend.services.resolution import collect_sources, resolve
from backend.services.updates import area_changes
from backend.validators.constraints import ConstraintEngine


def resolve_messages(raw, messages):
    extraction = Extraction.model_validate({'language': 'mixed', 'messages': messages}, context={'raw': raw})
    return resolve(collect_sources(extraction, raw, 1))


def test_misquoted_access_rule_is_repaired_from_source_and_closure_kept():
    raw = ('Field team: Alder Hall holds 75 people.\n\n'
           'Dispatch: Stone Bridge ke baad wali sarak band hai. '
           'Alder Hall sirf pickup se pohanch sakte hain. Trucks stop at the bridge.')
    claims = resolve_messages(raw, [
        {'anchor': 'Field team:', 'sender': 'Field team', 'facts': [
            {'area': 'shelter', 'property': 'camp_capacity', 'entity': 'Alder Hall',
             'value': 75, 'evidence': 'Alder Hall holds 75 people'}]},
        {'anchor': 'Dispatch:', 'sender': 'Dispatch', 'constraints': [
            {'area': 'transport', 'property': 'closed_route', 'entity': 'Bridge', 'operator': 'eq',
             'value': True, 'evidence': 'Aldor Hall sirf pickup se pohanch sakte hain. Trucks stop at the bridge'},
            {'area': 'transport', 'property': 'allowed_vehicle_kinds', 'entity': 'Alder Hall', 'operator': 'allowed',
             'value': ['pickup'], 'evidence': 'Alder Hall sirf pickup se pohanch sakte hain'}]},
    ])
    repaired = next(row for row in claims if row.get('grounding_repair'))
    assert repaired['entity'] == 'Alder Hall' and repaired['evidence'] in raw
    assert repaired['hardness'] == 'hard' and repaired['grounded'] is True
    active = [row for row in claims if row['claim_type'] == 'constraint' and row['status'] == 'accepted']
    assert len([row for row in active if row['property'] == 'vehicle_kind']) == 1
    assert not [row for row in claims if row['status'] == 'unresolved']
    engine = ConstraintEngine(Inputs(claims, monotonic() + 5))
    pickup = {'camp': 'Alder Hall', 'vehicle_kind': 'pickup', 'route': 'Hill Road'}
    assert not engine.candidate('trips', pickup, {})
    assert any(issue['status'] == 'violation' for issue in engine.candidate('trips', pickup | {'vehicle_kind': 'truck'}, {}))
    assert any(issue['status'] == 'violation' for issue in engine.candidate('trips', pickup | {'route': 'Stone Bridge ke baad wali sarak'}, {}))
    assert not engine.candidate('trips', pickup | {'camp': 'Other Hall', 'vehicle_kind': 'truck'}, {})


def test_ambiguous_quote_repair_stays_unresolved():
    raw = ('Field team: Alder Hall holds 75 people. Birch Hall holds 55 people.\n\n'
           'Dispatch: Alder Hall sirf pickup se pohanch sakte hain. Birch Hall sirf pickup se pohanch sakte hain.')
    claims = resolve_messages(raw, [
        {'anchor': 'Field team:', 'facts': [
            {'area': 'shelter', 'property': 'camp_capacity', 'entity': name, 'value': size,
             'evidence': f'{name} holds {size} people'} for name, size in [('Alder Hall', 75), ('Birch Hall', 55)]]},
        {'anchor': 'Dispatch:', 'constraints': [
            {'area': 'transport', 'property': 'vehicle_kind', 'entity': 'Unknown Hall', 'operator': 'allowed',
             'value': ['pickup'], 'evidence': 'Unknown Hall sirf pickup se pohanch sakte hain'}]},
    ])
    unknown = next(row for row in claims if row['entity'] == 'Unknown Hall')
    assert unknown['status'] == 'unresolved' and unknown['hardness'] == 'hard'
    assert not unknown.get('grounding_repair')


def test_access_fallback_does_not_invent_unconditional_or_multi_vehicle_rule():
    camps = {'Alder Hall'}
    assert not access_clauses('If the water rises, Alder Hall is accessible only by pickup.', camps)
    assert not access_clauses('Alder Hall is accessible only by pickup or boat.', camps)
    assert not access_clauses('Alder Hall has only pickup supplies.', camps)
    assert access_clauses('Only pickups can reach Alder Hall.', camps)[0]['value'] == ['pickup']


def test_numeric_claim_cannot_borrow_unrelated_source_and_sender():
    raw = 'Field team: There are 37 families.'
    claims = resolve_messages(raw, [{'anchor': 'Field team:', 'sender': 'Invented donor', 'authority': 'owner', 'facts': [
        {'area': 'reading', 'property': 'family_count', 'value': 99, 'evidence': '37 families'}]}])
    claim = claims[0]
    assert claim['status'] == 'unresolved' and 'numeric value' in claim['reason']
    assert claim['sender'] is None and claim['authority'] == 'unknown'


def test_unrecognized_hard_constraint_is_not_silently_downgraded():
    raw = 'Dispatch: Access must follow the published evacuation protocol.'
    claims = resolve_messages(raw, [{'anchor': 'Dispatch:', 'constraints': [
        {'area': 'transport', 'property': 'allowed_vehicle_kinds', 'operator': 'allowed',
         'value': ['pickup'], 'evidence': 'Access must follow the published evacuation protocol'}]}])
    rule = claims[0]
    assert rule['operator'] == 'unresolved' and rule['hardness'] == 'hard'
    assert ConstraintEngine(Inputs(claims, monotonic() + 5)).validate({'trips': []})[0]['status'] == 'unresolved'


def test_changed_claim_with_same_id_triggers_replanning():
    old = {'id': '1.1.fact.1', 'claim_type': 'fact', 'status': 'accepted', 'area': 'food',
           'property': 'ration_price', 'value': 7}
    direct, affected, _ = area_changes([old], [old | {'value': 8}])
    assert direct == ['food'] and 'budget' in affected
