"""Database models and constraints."""
import pytest
from sqlalchemy.exc import IntegrityError

from app.models.course import Course
from app.models.schedule import ClassTimeSchedule
from app.models.teacher import Teacher
from app.models.timeslot import TimeSlot, parse_hhmm, intervals_overlap


def test_relationships(db, data):
    t = data['teachers'][0]
    e = ClassTimeSchedule(teacher=t, course=data['courses'][0], room=data['rooms'][0],
                          section=data['sections'][0], time_slot=data['slots']['mon_9_10'])
    db.session.add(e); db.session.commit()
    assert t.schedules.count() == 1
    assert data['sections'][0].schedules.count() == 1
    assert data['rooms'][0].schedule_entries == [e]
    assert t.department.code == 'TST'
    assert t.user.username == 'teacher_user'
    assert t.user.teacher_profile is t
    assert t.get_weekly_hours() == 1


def test_course_code_is_unique(db, data):
    db.session.add(Course(code='TST101', title='Duplicate'))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_timeslot_is_unique_per_day_and_time(db, data):
    db.session.add(TimeSlot(day='Monday', start_time='09:00', end_time='10:00'))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_schedule_requires_foreign_keys(db, data):
    db.session.add(ClassTimeSchedule(course=data['courses'][0]))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_teacher_login_account_is_optional(db):
    db.session.add(Teacher(full_name='No Login', employee_code='NL-1'))
    db.session.commit()
    assert Teacher.query.filter_by(employee_code='NL-1').one().user is None


def test_time_helpers():
    assert parse_hhmm('09:30') == 570
    assert parse_hhmm('24:00') is None
    assert parse_hhmm('9:30') is None
    assert parse_hhmm(None) is None
    assert intervals_overlap(540, 600, 570, 630)
    assert not intervals_overlap(540, 600, 600, 660)  # back to back


def test_timeslot_overlap_logic(data):
    s = data['slots']
    assert s['mon_9_10'].overlaps(s['mon_930_1030'])
    assert s['mon_8_12'].overlaps(s['mon_10_11'])
    assert not s['mon_9_10'].overlaps(s['mon_10_11'])
    assert not s['mon_9_10'].overlaps(s['tue_9_10'])
    assert TimeSlot(day='Monday', start_time='10:00', end_time='09:00').is_valid_range is False


def test_section_label(data):
    assert data['sections'][0].label == 'BS Testing · Sem 1 · A'
