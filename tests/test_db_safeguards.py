"""Database-level conflict safeguards for published entries."""
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models import constraints
from app.models.schedule import ClassTimeSchedule
from app.models.timeslot import TimeSlot


def _entry(data, teacher=0, room=0, section=0, slot='mon_9_10', course=0, status='published'):
    return ClassTimeSchedule(teacher=data['teachers'][teacher], course=data['courses'][course],
                             room=data['rooms'][room], section=data['sections'][section],
                             time_slot=data['slots'][slot], status=status)


def _commit_fails(db, *objs):
    db.session.add_all(objs)
    with pytest.raises(IntegrityError) as exc:
        db.session.commit()
    db.session.rollback()
    assert constraints.is_conflict_error(exc.value)


def test_safeguards_are_installed_by_create_all(db, data):
    with db.engine.connect() as conn:
        present = constraints.installed(conn)
    expected = {'sqlite': 6, 'postgresql': 5}[db.engine.dialect.name]
    assert len(present) == expected


@pytest.mark.parametrize('kind', ['teacher', 'room', 'section'])
def test_same_slot_published_clash_is_refused(db, data, kind):
    a = _entry(data)
    db.session.add(a); db.session.commit()
    other = {'teacher': 1, 'room': 1, 'section': 1}
    other[kind] = 0
    _commit_fails(db, _entry(data, course=1, **other))


@pytest.mark.parametrize('kind', ['teacher', 'room', 'section'])
def test_overlapping_published_clash_is_refused(db, data, kind):
    db.session.add(_entry(data, slot='mon_9_10')); db.session.commit()
    other = {'teacher': 1, 'room': 1, 'section': 1}
    other[kind] = 0
    _commit_fails(db, _entry(data, course=1, slot='mon_930_1030', **other))
    _commit_fails(db, _entry(data, course=1, slot='mon_8_12', **other))


def test_back_to_back_and_other_day_are_allowed(db, data):
    db.session.add_all([_entry(data, slot='mon_9_10'), _entry(data, slot='mon_10_11', course=1),
                        _entry(data, slot='tue_9_10', course=1)])
    db.session.commit()
    assert ClassTimeSchedule.query.count() == 3


def test_drafts_and_archived_may_clash(db, data):
    """Only the published timetable is guarded (drafts are reported instead)."""
    db.session.add_all([_entry(data), _entry(data, course=1, status='draft'),
                        _entry(data, course=1, status='archived')])
    db.session.commit()
    assert ClassTimeSchedule.query.count() == 3


def test_publishing_a_clashing_draft_is_refused(db, data):
    db.session.add(_entry(data))
    draft = _entry(data, course=1, slot='mon_930_1030', status='draft', room=1, section=1)
    db.session.add(draft); db.session.commit()
    draft.status = 'published'
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_moving_a_published_entry_into_a_clash_is_refused(db, data):
    db.session.add(_entry(data, slot='mon_9_10'))
    b = _entry(data, slot='tue_9_10', course=1, room=1, section=1)
    db.session.add(b); db.session.commit()
    b.time_slot = data['slots']['mon_930_1030']
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_editing_a_published_entry_in_place_is_allowed(db, data):
    a = _entry(data)
    db.session.add(a); db.session.commit()
    a.room = data['rooms'][1]
    db.session.commit()  # does not clash with itself


def test_moving_a_slot_so_published_entries_overlap_is_refused(db, data):
    db.session.add(_entry(data, slot='mon_9_10'))
    db.session.add(_entry(data, slot='mon_10_11', course=1)); db.session.commit()
    slot = data['slots']['mon_10_11']
    slot.start_time = '09:45'
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()
    slot = db.session.get(TimeSlot, slot.id)
    slot.start_time, slot.end_time = '10:30', '11:30'  # still no overlap
    db.session.commit()


def test_raw_sql_insert_is_refused(db, data):
    db.session.add(_entry(data)); db.session.commit()
    s, c = data['slots']['mon_930_1030'], data['courses'][1]
    with pytest.raises(IntegrityError):
        db.session.execute(text(
            "INSERT INTO class_time_schedule (teacher_id, course_id, room_id, time_slot_id, "
            "section_id, semester_label, status) VALUES (:t, :c, :r, :s, :sec, 'x', 'published')"),
            {'t': data['teachers'][0].id, 'c': c.id, 'r': data['rooms'][1].id, 's': s.id,
             'sec': data['sections'][1].id})
    db.session.rollback()


def test_app_reports_database_refusal_on_publish(as_role, db, data, monkeypatch):
    """If the app check is bypassed (e.g. a race), the database still refuses."""
    db.session.add(_entry(data))
    draft = _entry(data, course=1, room=1, section=1, status='draft')
    db.session.add(draft); db.session.commit()
    from app.services.clash_detector import ClashDetector, CheckResult
    monkeypatch.setattr(ClashDetector, 'validate', staticmethod(lambda *a, **k: CheckResult()))
    c = as_role('admin')
    resp = c.post(f'/schedules/{draft.id}/publish', follow_redirects=True)
    assert 'database refused' in resp.get_data(as_text=True)
    assert db.session.get(ClassTimeSchedule, draft.id).status == 'draft'


def test_published_conflicts_query(db, data):
    db.session.add_all([_entry(data), _entry(data, course=1, status='draft')]); db.session.commit()
    with db.engine.connect() as conn:
        assert constraints.published_conflicts(conn) == []


def test_install_is_idempotent_and_uninstall_works(db, data):
    with db.engine.begin() as conn:
        constraints.install(conn)
        constraints.install(conn)
        constraints.uninstall(conn)
        assert constraints.installed(conn) == set()
        constraints.install(conn)
        assert constraints.installed(conn)


def test_concurrent_publishes_cannot_both_succeed_on_postgres(db, data):
    """Two transactions racing to publish clashing entries: one must fail."""
    if db.engine.dialect.name != 'postgresql':
        pytest.skip('advisory-lock race test needs PostgreSQL (set CTMS_TEST_DATABASE_URL)')
    import threading
    import time
    sql = text("INSERT INTO class_time_schedule (teacher_id, course_id, room_id, time_slot_id, "
               "section_id, semester_label, status) VALUES (:t, :c, :r, :s, :sec, 'x', 'published')")
    # Read every id up front: the ORM session must not be used from the thread.
    row1 = {'t': data['teachers'][0].id, 'c': data['courses'][0].id, 'r': data['rooms'][0].id,
            's': data['slots']['mon_9_10'].id, 'sec': data['sections'][0].id}
    row2 = {**row1, 'r': data['rooms'][1].id, 's': data['slots']['mon_930_1030'].id,
            'sec': data['sections'][1].id}
    db.session.commit()
    engine = db.engine
    outcome = {}

    def other():
        try:
            with engine.begin() as conn:
                conn.execute(sql, row2)
            outcome['second'] = 'committed'
        except IntegrityError as exc:
            outcome['second'] = str(exc.orig)
        except Exception as exc:  # noqa: BLE001
            outcome['second'] = f'unexpected: {exc!r}'

    with engine.connect() as first:
        tx1 = first.begin()
        first.execute(sql, row1)
        thread = threading.Thread(target=other)
        thread.start()
        time.sleep(0.5)
        waiting = thread.is_alive()   # blocked on the first transaction's lock
        tx1.commit()
    thread.join(10)
    assert waiting
    assert 'schedule conflict' in outcome.get('second', ''), outcome
