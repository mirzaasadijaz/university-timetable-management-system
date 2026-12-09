"""Automatic timetable generation."""
import itertools

import pytest

from app.demo_data import seed_demo
from app.models.course import Course
from app.models.room import Room
from app.models.schedule import ClassTimeSchedule
from app.models.section import Section
from app.models.teacher import Teacher
from app.models.timeslot import TimeSlot
from app.services.clash_detector import ClashDetector
from app.services.timetable_generator import TimetableGenerator, required_minutes


def _assert_no_overlaps(entries):
    for a, b in itertools.combinations(entries, 2):
        if a.time_slot.overlaps(b.time_slot):
            assert a.teacher_id != b.teacher_id, (a, b)
            assert a.room_id != b.room_id, (a, b)
            assert a.section_id != b.section_id, (a, b)


@pytest.fixture
def campus(db):
    """Two sections, four courses, three teachers, rooms and a week of slots."""
    c = {
        'th1': Course(code='TH1', title='Theory One', credit_hours=3),
        'th2': Course(code='TH2', title='Theory Two', credit_hours=3),
        'th3': Course(code='TH3', title='Theory Three', credit_hours=2),
        'lab': Course(code='LAB1', title='Lab One', credit_hours=1, course_type='lab'),
    }
    t = {
        'a': Teacher(full_name='Alpha', employee_code='A', courses=[c['th1'], c['th2']]),
        'b': Teacher(full_name='Bravo', employee_code='B', courses=[c['th2'], c['th3']]),
        'c': Teacher(full_name='Charlie', employee_code='C', courses=[c['lab'], c['th3']]),
    }
    rooms = [Room(room_number='C1', capacity=40), Room(room_number='C2', capacity=60),
             Room(room_number='L1', capacity=40, room_type='lab')]
    s1 = Section(name='A', program='P', semester=1, strength=35,
                 courses=[c['th1'], c['th2'], c['th3'], c['lab']])
    s2 = Section(name='B', program='P', semester=1, strength=50, courses=[c['th1'], c['th2']])
    slots = []
    for day in ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday'):
        for a, b in (('08:30', '10:00'), ('10:00', '11:30'), ('11:30', '13:00')):
            slots.append(TimeSlot(day=day, start_time=a, end_time=b))
        slots.append(TimeSlot(day=day, start_time='14:00', end_time='17:00', label='Lab'))
    db.session.add_all([*c.values(), *t.values(), *rooms, s1, s2, *slots])
    db.session.commit()
    return {'courses': c, 'teachers': t, 'rooms': rooms, 'sections': [s1, s2], 'slots': slots}


def _apply(**kw):
    plan = TimetableGenerator(**kw).generate()
    created, problems = TimetableGenerator.apply(plan)
    assert problems == []
    return plan, created


def test_required_minutes():
    assert required_minutes(Course(code='x', title='x', credit_hours=3)) == 180
    assert required_minutes(Course(code='x', title='x', credit_hours=1, course_type='lab')) == 180


def test_generates_complete_conflict_free_timetable(campus):
    plan, created = _apply()
    assert plan.complete, [(s.course.code, s.reason) for s in plan.shortfalls]
    assert len(created) == len(plan.placements) > 0
    entries = ClassTimeSchedule.query.all()
    _assert_no_overlaps(entries)
    assert ClashDetector.count() == 0
    assert all(e.status == 'draft' for e in entries)


def test_every_course_gets_its_weekly_time(campus):
    _apply()
    for section in campus['sections']:
        for course in section.courses:
            minutes = sum(e.time_slot.duration_minutes for e in ClassTimeSchedule.query.filter_by(
                section_id=section.id, course_id=course.id))
            assert minutes >= required_minutes(course) - 30, (section.name, course.code)


def test_rules_rooms_teachers_days(campus):
    _apply()
    for e in ClassTimeSchedule.query.all():
        assert e.teacher in e.course.teachers.all()
        if e.course.course_type == 'lab':
            assert e.room.room_type == 'lab'
            assert e.time_slot.duration_minutes == 180   # prefers one 3-hour lab block
        else:
            assert e.room.room_type != 'lab'
            assert e.time_slot.duration_minutes <= 120   # avoids 3-hour lectures
        assert e.room.capacity >= e.section.strength
    # One teacher per section+course, and at most one session per day.
    groups = {}
    for e in ClassTimeSchedule.query.all():
        groups.setdefault((e.section_id, e.course_id), []).append(e)
    for items in groups.values():
        assert len({e.teacher_id for e in items}) == 1
        assert len({e.time_slot.day for e in items}) == len(items)


def test_existing_entries_are_kept_and_counted(campus, db):
    s1, th1 = campus['sections'][0], campus['courses']['th1']
    alpha = campus['teachers']['a']
    fixed = ClassTimeSchedule(teacher=alpha, course=th1, section=s1, room=campus['rooms'][0],
                              time_slot=campus['slots'][0], status='published')
    db.session.add(fixed); db.session.commit()
    plan, _ = _apply()
    th1_s1 = ClassTimeSchedule.query.filter_by(section_id=s1.id, course_id=th1.id).all()
    assert fixed in th1_s1
    assert sum(e.time_slot.duration_minutes for e in th1_s1) == 180   # 1 existing + 1 new
    assert {e.teacher_id for e in th1_s1} == {alpha.id}               # same teacher kept
    _assert_no_overlaps(ClassTimeSchedule.query.all())


def test_running_again_adds_nothing(campus):
    _apply()
    plan = TimetableGenerator().generate()
    assert plan.placements == [] and plan.complete
    assert plan.satisfied_already == plan.requirements == 6


def test_respects_teacher_cap(campus, db):
    for t in campus['teachers'].values():
        t.max_hours_per_week = 3
    db.session.commit()
    plan, _ = _apply()
    for t in campus['teachers'].values():
        assert t.weekly_minutes() <= 180
    assert plan.shortfalls
    assert any('cap' in s.reason for s in plan.shortfalls)


def test_reports_missing_teacher_and_room(campus, db):
    lonely = Course(code='NOBODY', title='No Teacher', credit_hours=3)
    big = Section(name='Huge', program='P', semester=2, strength=500, courses=[lonely])
    s1 = campus['sections'][0]
    db.session.add_all([lonely, big]); db.session.commit()
    plan = TimetableGenerator().generate()
    reasons = {(s.section.name, s.course.code): s.reason for s in plan.shortfalls}
    assert 'No teacher is assigned' in reasons[('Huge', 'NOBODY')]
    campus['teachers']['a'].courses.append(lonely)
    big.courses.append(campus['courses']['th1'])
    db.session.commit()
    plan = TimetableGenerator(section_ids=[big.id]).generate()
    assert all('seats 500' in s.reason for s in plan.shortfalls)
    assert s1.id not in {p.section.id for p in plan.placements}


def test_section_without_courses_is_noted(db, campus):
    db.session.add(Section(name='Empty', program='P', semester=3)); db.session.commit()
    plan = TimetableGenerator().generate()
    assert any('Empty' in n and 'no courses' in n for n in plan.notes)


def test_only_selected_sections(campus):
    s2 = campus['sections'][1]
    plan, created = _apply(section_ids=[s2.id])
    assert created and {e.section_id for e in created} == {s2.id}


def test_avoids_unavailable_rooms_and_existing_bookings(campus, db):
    campus['rooms'][1].is_available = False  # C2 (60 seats) closed: section B (50) cannot fit
    db.session.commit()
    plan = TimetableGenerator().generate()
    assert all(p.room.is_available for p in plan.placements)
    assert any(s.section.name == 'B' for s in plan.shortfalls)


def test_replace_drafts_rebuilds_only_drafts(campus, db):
    _apply()
    published = ClassTimeSchedule.query.first()
    published.status = 'published'
    db.session.commit()
    before = ClassTimeSchedule.query.count()
    plan, created = _apply(replace_drafts=True, seed=3)
    assert plan.replaced_drafts and published.id not in plan.replaced_drafts
    assert db.session.get(ClassTimeSchedule, published.id) is not None
    assert ClassTimeSchedule.query.count() == before
    _assert_no_overlaps(ClassTimeSchedule.query.all())


def test_deterministic_for_same_seed(campus):
    a = [p.as_dict() for p in TimetableGenerator(seed=5).generate().placements]
    b = [p.as_dict() for p in TimetableGenerator(seed=5).generate().placements]
    assert a == b


def test_apply_revalidates_against_changes(campus, db):
    plan = TimetableGenerator().generate()
    p = plan.placements[0]
    # Someone books the same room and time after the preview.
    db.session.add(ClassTimeSchedule(teacher=campus['teachers']['c'], course=campus['courses']['lab'],
                                     section=Section(name='X', program='Q', semester=9),
                                     room=p.room, time_slot=p.slot))
    db.session.commit()
    before = ClassTimeSchedule.query.count()
    created, problems = TimetableGenerator.apply(plan)
    assert created == [] and problems
    assert ClassTimeSchedule.query.count() == before


def test_demo_data_generation_is_complete(app):
    seed_demo()
    plan, created = _apply()
    assert plan.complete and len(created) >= 5
    assert ClashDetector.count() == 0
    for t in Teacher.query:
        if t.max_hours_per_week:
            assert t.weekly_minutes() <= t.max_hours_per_week * 60


# ---------------------------------------------------------------- web UI
def test_generate_page_preview_and_apply(as_role, campus):
    c = as_role('admin')
    assert c.get('/schedules/generate').status_code == 200
    ids = [s.id for s in campus['sections']]
    resp = c.post('/schedules/generate', data={'section_ids': ids, 'seed': 0, 'action': 'preview'})
    html = resp.get_data(as_text=True)
    assert 'Proposed entries' in html and ClassTimeSchedule.query.count() == 0
    import re
    fp = re.search(r'name="fingerprint" type="hidden" value="([0-9a-f]+)"', html).group(1)
    resp = c.post('/schedules/generate', data={'section_ids': ids, 'seed': 0, 'action': 'apply',
                                               'fingerprint': fp})
    assert resp.status_code == 302
    assert ClassTimeSchedule.query.count() > 0
    assert ClashDetector.count() == 0


def test_apply_with_stale_preview_is_not_saved(as_role, campus):
    c = as_role('admin')
    resp = c.post('/schedules/generate', data={'seed': 0, 'action': 'apply',
                                               'fingerprint': 'stale'})
    assert resp.status_code == 200
    assert 'changed since the preview' in resp.get_data(as_text=True)
    assert ClassTimeSchedule.query.count() == 0


def test_publish_all_drafts(as_role, campus, db):
    _apply()
    clash = ClassTimeSchedule.query.first()
    db.session.add(ClassTimeSchedule(teacher=clash.teacher, course=clash.course,
                                     section=Section(name='Y', program='Q', semester=9),
                                     room=campus['rooms'][2], time_slot=clash.time_slot))
    db.session.commit()
    resp = as_role('admin').post('/schedules/publish-drafts', follow_redirects=True)
    html = resp.get_data(as_text=True)
    assert 'draft entries published' in html and 'were not published' in html
    assert ClassTimeSchedule.query.filter_by(status='draft').count() >= 1
    _assert_no_overlaps(ClassTimeSchedule.query.filter_by(status='published').all())


def test_cli_dry_run_and_apply(app, campus):
    runner = app.test_cli_runner()
    result = runner.invoke(args=['generate-timetable'])
    assert result.exit_code == 0 and 'Dry run' in result.output
    assert ClassTimeSchedule.query.count() == 0
    result = runner.invoke(args=['generate-timetable', '--apply'])
    assert result.exit_code == 0 and 'Saved' in result.output
    assert ClassTimeSchedule.query.count() > 0
