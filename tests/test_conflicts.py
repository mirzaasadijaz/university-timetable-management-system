"""Scheduling and conflict detection, through the service and the web forms."""
import pytest

from app.models.schedule import ClassTimeSchedule
from app.models.timeslot import TimeSlot
from app.services.clash_detector import ClashDetector
from tests.conftest import entry_form


def add(db, data, teacher=0, course=0, room=0, section=0, slot='mon_9_10', status='draft'):
    e = ClassTimeSchedule(teacher=data['teachers'][teacher], course=data['courses'][course],
                          room=data['rooms'][room], section=data['sections'][section],
                          time_slot=data['slots'][slot], status=status)
    db.session.add(e); db.session.commit()
    return e


def check(data, teacher=0, course=0, room=0, section=0, slot='mon_9_10', exclude=None):
    return ClashDetector.validate(
        data['teachers'][teacher].id, data['rooms'][room].id, data['sections'][section].id,
        data['slots'][slot].id, course_id=data['courses'][course].id, exclude_id=exclude)


# ---- creating entries through the form ------------------------------------

def test_create_entry_without_conflicts(as_role, data):
    c = as_role('admin')
    resp = c.post('/schedules/add', data=entry_form(data))
    assert resp.status_code == 302
    e = ClassTimeSchedule.query.one()
    assert e.teacher_id == data['teachers'][0].id
    assert e.status == 'draft'
    assert e.semester_label == '1 Semester'


def test_form_rejects_teacher_conflict_with_clear_message(as_role, data, db):
    add(db, data)
    c = as_role('admin')
    resp = c.post('/schedules/add', data=entry_form(data, room=1, section=1, course=1))
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert 'Not saved: scheduling conflicts found' in html
    assert 'Teacher One is already teaching TST101' in html
    assert ClassTimeSchedule.query.count() == 1


# ---- conflict types --------------------------------------------------------

def test_teacher_conflict(db, data):
    add(db, data)
    r = check(data, room=1, section=1, course=1)
    assert set(r.errors) == {'teacher'}


def test_room_conflict(db, data):
    add(db, data)
    r = check(data, teacher=1, section=1, course=1)
    assert set(r.errors) == {'room'}
    assert 'Room R1 is already booked' in r.errors['room'][0]


def test_section_conflict(db, data):
    add(db, data)
    r = check(data, teacher=1, room=1, course=1)
    assert set(r.errors) == {'section'}
    assert 'BS Testing · Sem 1 · A' in r.errors['section'][0]


def test_all_three_conflicts_reported_together(db, data):
    add(db, data)
    r = check(data, course=1)
    assert set(r.errors) == {'teacher', 'room', 'section'}


def test_duplicate_entry(db, data):
    add(db, data)
    r = check(data)
    assert set(r.errors) == {'duplicate'}


@pytest.mark.parametrize('slot', ['mon_930_1030', 'mon_8_12'])
def test_partial_and_containing_overlaps_conflict(db, data, slot):
    add(db, data, slot='mon_9_10')
    r = check(data, room=1, section=1, course=1, slot=slot)
    assert 'teacher' in r.errors
    assert 'overlaps' in r.errors['teacher'][0]


def test_back_to_back_slots_do_not_conflict(db, data):
    add(db, data, slot='mon_9_10')
    assert not check(data, course=1, slot='mon_10_11')


def test_same_time_different_day_does_not_conflict(db, data):
    add(db, data, slot='mon_9_10')
    assert not check(data, course=1, slot='tue_9_10')


def test_archived_entries_are_ignored(db, data):
    add(db, data, status='archived')
    assert not check(data, course=1)


def test_unavailable_room_is_rejected(db, data):
    data['rooms'][0].is_available = False
    db.session.commit()
    r = check(data)
    assert 'unavailable' in r.errors['room'][0]


def test_invalid_time_range_is_rejected(db, data):
    bad = TimeSlot(day='Monday', start_time='11:00', end_time='10:00')
    db.session.add(bad); db.session.commit()
    r = ClashDetector.validate(data['teachers'][0].id, data['rooms'][0].id,
                               data['sections'][0].id, bad.id)
    assert 'time_slot' in r.errors


def test_capacity_is_a_warning_not_an_error(db, data):
    data['sections'][0].strength = 200
    db.session.commit()
    r = check(data)
    assert not r
    assert 'seats 50' in r.warnings[0]


# ---- editing ---------------------------------------------------------------

def test_editing_an_entry_does_not_conflict_with_itself(as_role, db, data):
    e = add(db, data)
    c = as_role('admin')
    resp = c.post(f'/schedules/{e.id}/edit', data=entry_form(data, room=1))
    assert resp.status_code == 302
    db.session.refresh(e)
    assert e.room_id == data['rooms'][1].id


def test_edit_into_conflict_is_rejected_and_entry_unchanged(as_role, db, data):
    add(db, data, slot='mon_9_10')
    e = add(db, data, teacher=1, room=1, section=1, course=1, slot='tue_9_10')
    c = as_role('admin')
    # Move entry 2 to an overlapping Monday slot in room R1 (already used).
    resp = c.post(f'/schedules/{e.id}/edit',
                  data=entry_form(data, teacher=1, room=0, section=1, course=1, slot='mon_930_1030'))
    assert resp.status_code == 200
    assert 'Room R1 is already booked' in resp.get_data(as_text=True)
    db.session.refresh(e)
    assert e.room_id == data['rooms'][1].id
    assert e.time_slot_id == data['slots']['tue_9_10'].id


def test_publish_is_blocked_for_conflicting_entry(as_role, db, data):
    add(db, data, slot='mon_9_10')
    clash = add(db, data, room=1, section=1, course=1, slot='mon_930_1030')  # stored directly
    c = as_role('admin')
    c.post(f'/schedules/{clash.id}/publish')
    db.session.refresh(clash)
    assert clash.status == 'draft'


def test_editing_a_slot_time_cannot_create_conflicts(as_role, db, data):
    add(db, data, slot='mon_9_10')
    add(db, data, course=1, room=1, section=1, slot='mon_10_11')  # same teacher, back to back
    slot = data['slots']['mon_10_11']
    c = as_role('admin')
    resp = c.post(f'/timeslots/{slot.id}/edit',
                  data={'day': 'Monday', 'start_time': '09:30', 'end_time': '11:00', 'label': ''})
    assert resp.status_code == 200
    db.session.refresh(slot)
    assert slot.start_time == '10:00'


# ---- whole-schedule report -------------------------------------------------

def test_report_finds_overlapping_conflicts(as_role, db, data):
    add(db, data, slot='mon_9_10')
    add(db, data, room=1, section=1, course=1, slot='mon_930_1030')  # teacher overlap
    add(db, data, teacher=1, room=1, section=1, course=1, slot='tue_9_10')  # clean
    clashes = ClashDetector.get_all_clashes()
    assert len(clashes['teacher']) == 1
    assert ClashDetector.count(clashes) == 1
    html = as_role('manager').get('/clashes/report').get_data(as_text=True)
    assert 'Teacher One is booked for TST101 and TST201' in html


def test_report_is_clean_without_conflicts(as_role, db, data):
    add(db, data, slot='mon_9_10')
    add(db, data, course=1, slot='mon_10_11')
    assert ClashDetector.count() == 0
    assert 'No conflicts detected' in as_role('manager').get('/clashes/report').get_data(as_text=True)
