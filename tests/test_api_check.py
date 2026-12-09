"""Live conflict check endpoint (SRS F-CDE-04) and suggestions (F-CDE-06)."""
from app.models.room import Room
from app.models.schedule import ClassTimeSchedule
from tests.conftest import entry_form


def _payload(data, **kw):
    p = entry_form(data, **kw)
    return {k: p[k] for k in ('teacher_id', 'course_id', 'room_id', 'section_id', 'time_slot_id')}


def _add(db, data, teacher=0, room=0, section=0, slot='mon_9_10', course=0, status='draft'):
    e = ClassTimeSchedule(teacher=data['teachers'][teacher], course=data['courses'][course],
                          room=data['rooms'][room], section=data['sections'][section],
                          time_slot=data['slots'][slot], status=status)
    db.session.add(e); db.session.commit()
    return e


def test_no_conflict(as_role, data):
    resp = as_role('admin').post('/api/check-clash', json=_payload(data))
    assert resp.status_code == 200
    assert resp.get_json() == {'ok': True, 'complete': True, 'errors': [], 'warnings': []}


def test_teacher_conflict_with_overlap_and_suggestions(as_role, db, data):
    _add(db, data, slot='mon_9_10')
    body = as_role('admin').post('/api/check-clash', json=_payload(
        data, course=1, room=1, section=1, slot='mon_930_1030')).get_json()
    assert body['ok'] is False
    assert [e['kind'] for e in body['errors']] == ['teacher']
    assert 'Teacher One' in body['errors'][0]['message']
    slot_ids = {s['id'] for s in body['suggestions']['slots']}
    assert data['slots']['mon_10_11'].id in slot_ids      # back-to-back is free
    assert data['slots']['tue_9_10'].id in slot_ids
    assert data['slots']['mon_8_12'].id not in slot_ids   # overlaps the booking


def test_room_conflict_suggests_free_rooms(as_role, db, data):
    _add(db, data)
    body = as_role('admin').post('/api/check-clash', json=_payload(
        data, teacher=1, course=1, section=1)).get_json()
    assert [e['kind'] for e in body['errors']] == ['room']
    assert [r['id'] for r in body['suggestions']['rooms']] == [data['rooms'][1].id]


def test_suggested_rooms_respect_type_capacity_and_availability(as_role, db, data):
    _add(db, data)
    db.session.add_all([
        Room(room_number='LAB', building='Main', capacity=60, room_type='lab'),
        Room(room_number='TINY', building='Main', capacity=5),
        Room(room_number='CLOSED', building='Main', capacity=60, is_available=False),
    ]); db.session.commit()
    body = as_role('admin').post('/api/check-clash', json=_payload(
        data, teacher=1, course=1, section=1)).get_json()
    names = [r['label'].split(' ')[0] for r in body['suggestions']['rooms']]
    assert names == ['R2']


def test_editing_entry_does_not_clash_with_itself(as_role, db, data):
    e = _add(db, data)
    body = as_role('admin').post('/api/check-clash',
                                 json={**_payload(data), 'entry_id': e.id}).get_json()
    assert body['ok'] is True


def test_duplicate_detected(as_role, db, data):
    _add(db, data)
    body = as_role('admin').post('/api/check-clash', json=_payload(data)).get_json()
    assert [e['kind'] for e in body['errors']] == ['duplicate']


def test_capacity_and_cap_warnings(as_role, db, data):
    data['rooms'][0].capacity = 10
    data['teachers'][0].max_hours_per_week = 1
    _add(db, data, slot='tue_9_10')
    body = as_role('admin').post('/api/check-clash', json=_payload(data)).get_json()
    assert body['ok'] is True
    text = ' '.join(body['warnings'])
    assert 'seats 10' in text and 'cap of 1 hours' in text


def test_incomplete_request(as_role, data):
    resp = as_role('admin').post('/api/check-clash', json={'teacher_id': 1})
    assert resp.status_code == 400
    assert resp.get_json()['complete'] is False
    resp = as_role('admin').post('/api/check-clash', json={**_payload(data), 'room_id': 'abc'})
    assert resp.status_code == 400


def test_unknown_entry(as_role, data):
    resp = as_role('admin').post('/api/check-clash', json={**_payload(data), 'entry_id': 999})
    assert resp.status_code == 404


def test_roles(as_role, client, data):
    for role in ('manager', 'teacher'):
        assert as_role(role).post('/api/check-clash', json=_payload(data)).status_code == 403
    assert as_role('super_admin').post('/api/check-clash', json=_payload(data)).status_code == 200
    resp = client.post('/api/check-clash', json=_payload(data))
    assert resp.status_code == 302 and '/login' in resp.location


def test_csrf_required_when_enabled(app, as_role, data):
    c = as_role('admin')
    app.config['WTF_CSRF_ENABLED'] = True
    try:
        assert c.post('/api/check-clash', json=_payload(data)).status_code == 400
    finally:
        app.config['WTF_CSRF_ENABLED'] = False


def test_form_page_wires_live_check(as_role, db, data):
    html = as_role('admin').get('/schedules/add').get_data(as_text=True)
    assert "data-check-url='/api/check-clash'" in html
    assert 'js/schedule-form.js' in html
    e = _add(db, data)
    html = as_role('admin').get(f'/schedules/{e.id}/edit').get_data(as_text=True)
    assert f"data-entry-id='{e.id}'" in html
