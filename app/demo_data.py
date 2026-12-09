"""Fictional demonstration data.

Every name, code and account below is invented for demonstration. Nothing
here refers to real people, students or institutions.
"""
import os

from app import db
from app.models.course import Course
from app.models.department import Department
from app.models.room import Room
from app.models.schedule import ClassTimeSchedule
from app.models.section import Section
from app.models.teacher import Teacher
from app.models.timeslot import TimeSlot
from app.models.user import User

DEFAULT_DEMO_PASSWORD = 'demo-pass-2026'
SEMESTER_LABEL_FMT = '{} Semester'

DEPARTMENTS = [
    ('Department of Computing', 'COMP'),
    ('Department of Mathematics', 'MATH'),
    ('Department of Management Sciences', 'MGT'),
]

# (code, title, credit hours, type, department code)
COURSES = [
    ('CS101', 'Programming Fundamentals', 4, 'theory', 'COMP'),
    ('CS101L', 'Programming Fundamentals Lab', 1, 'lab', 'COMP'),
    ('CS201', 'Data Structures', 3, 'theory', 'COMP'),
    ('CS301', 'Database Systems', 3, 'theory', 'COMP'),
    ('SE310', 'Software Engineering', 3, 'theory', 'COMP'),
    ('MTH110', 'Calculus I', 3, 'theory', 'MATH'),
    ('MTH210', 'Linear Algebra', 3, 'theory', 'MATH'),
    ('MGT120', 'Principles of Management', 3, 'theory', 'MGT'),
    # Not yet scheduled: left for the automatic generator to place.
    ('CS201L', 'Data Structures Lab', 1, 'lab', 'COMP'),
    ('ENG101', 'Communication Skills', 2, 'theory', 'MGT'),
    ('MGT220', 'Organisational Behaviour', 3, 'theory', 'MGT'),
]

# (employee code, name, designation, department code, username or None,
#  max hours per week, courses the teacher may teach)
TEACHERS = [
    ('EMP-1001', 'Dr. Amina Rahimi', 'Associate Professor', 'COMP', 'demo_teacher', 12,
     ['CS101', 'CS201', 'CS301']),
    ('EMP-1002', 'Mr. Daniel Okafor', 'Lecturer', 'COMP', None, 15,
     ['CS101L', 'CS201', 'CS201L']),
    ('EMP-1003', 'Ms. Sara Lindqvist', 'Assistant Professor', 'COMP', None, 12,
     ['SE310', 'CS301', 'CS201L']),
    ('EMP-1004', 'Dr. Kenji Watanabe', 'Professor', 'MATH', None, 12,
     ['MTH110', 'MTH210']),
    ('EMP-1005', 'Ms. Leila Haddad', 'Senior Lecturer', 'MGT', None, 12,
     ['MGT120', 'MGT220', 'ENG101']),
]

# (room number, floor, building, capacity, type)
ROOMS = [
    ('A-101', 'Ground', 'Block A', 60, 'classroom'),
    ('A-102', 'Ground', 'Block A', 45, 'classroom'),
    ('A-201', 'First', 'Block A', 80, 'auditorium'),
    ('B-Lab1', 'First', 'Block B', 35, 'lab'),
    ('B-Lab2', 'First', 'Block B', 45, 'lab'),
    ('B-105', 'Ground', 'Block B', 40, 'seminar'),
]

# (name, program, semester, strength)
SECTIONS = [
    ('A', 'BS Computer Science', 1, 50),
    ('A', 'BS Computer Science', 3, 42),
    ('A', 'BS Software Engineering', 5, 38),
    ('A', 'BBA', 2, 55),
]

# Courses each section takes (by index into SECTIONS).
SECTION_COURSES = {
    0: ['CS101', 'CS101L', 'MTH110', 'ENG101'],
    1: ['CS201', 'CS201L', 'MTH210'],
    2: ['SE310', 'CS301'],
    3: ['MGT120', 'MGT220', 'MTH210', 'ENG101'],
}

PERIODS = [('08:30', '10:00'), ('10:00', '11:30'), ('11:30', '13:00'), ('14:00', '15:30')]
DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']
# A three-hour lab block that overlaps the 14:00-15:30 period on Tuesday.
LAB_SLOT = ('Tuesday', '14:00', '17:00', 'Lab block')

# (course, teacher code, room, section index, day, start, status)
ENTRIES = [
    ('CS101',  'EMP-1001', 'A-101', 0, 'Monday',    '08:30', 'published'),
    ('MTH110', 'EMP-1004', 'A-101', 0, 'Monday',    '10:00', 'published'),
    ('CS201',  'EMP-1002', 'A-102', 1, 'Monday',    '08:30', 'published'),
    ('MTH210', 'EMP-1004', 'A-102', 1, 'Monday',    '11:30', 'published'),
    ('SE310',  'EMP-1003', 'B-105', 2, 'Monday',    '10:00', 'published'),
    ('MGT120', 'EMP-1005', 'A-201', 3, 'Monday',    '08:30', 'published'),
    ('CS101',  'EMP-1001', 'A-101', 0, 'Tuesday',   '10:00', 'published'),
    ('CS101L', 'EMP-1002', 'B-Lab1', 0, 'Tuesday',  '14:00', 'published'),  # lab block
    ('CS301',  'EMP-1003', 'A-102', 2, 'Tuesday',   '08:30', 'published'),
    ('CS201',  'EMP-1002', 'A-102', 1, 'Tuesday',   '10:00', 'published'),
    ('MGT120', 'EMP-1005', 'A-201', 3, 'Tuesday',   '11:30', 'published'),
    ('MTH110', 'EMP-1004', 'A-101', 0, 'Wednesday', '08:30', 'published'),
    ('CS301',  'EMP-1003', 'A-102', 2, 'Wednesday', '10:00', 'published'),
    ('CS201',  'EMP-1001', 'A-102', 1, 'Wednesday', '11:30', 'published'),
    ('MTH210', 'EMP-1004', 'A-201', 3, 'Wednesday', '14:00', 'published'),
    ('SE310',  'EMP-1003', 'B-105', 2, 'Thursday',  '08:30', 'published'),
    ('CS101',  'EMP-1001', 'A-101', 0, 'Thursday',  '10:00', 'published'),
    ('MGT120', 'EMP-1005', 'A-201', 3, 'Thursday',  '10:00', 'published'),
    ('MTH210', 'EMP-1004', 'A-102', 1, 'Thursday',  '11:30', 'published'),
    ('CS301',  'EMP-1001', 'B-105', 2, 'Friday',    '08:30', 'published'),
    ('MTH110', 'EMP-1004', 'A-101', 0, 'Friday',    '10:00', 'draft'),
    ('CS201',  'EMP-1002', 'A-102', 1, 'Friday',    '11:30', 'draft'),
]

# Deliberate conflicts (stored as drafts, as if typed in before validation
# existed or imported from a spreadsheet) so the conflict report has content.
CONFLICT_ENTRIES = [
    # Mr. Okafor is already in the Tuesday 14:00-17:00 lab: partial overlap.
    ('MTH110', 'EMP-1002', 'A-102', 1, 'Tuesday', '14:00', 'draft'),
    # Room A-101 and section BSCS-1 are already used Monday 08:30.
    ('CS101L', 'EMP-1003', 'A-101', 0, 'Monday', '08:30', 'draft'),
]

DEMO_USERS = [
    ('demo_superadmin', 'superadmin@demo.invalid', 'super_admin'),
    ('demo_admin', 'admin@demo.invalid', 'admin'),
    ('demo_manager', 'manager@demo.invalid', 'manager'),
    ('demo_teacher', 'teacher@demo.invalid', 'teacher'),
]


def database_is_empty():
    return not (User.query.first() or Teacher.query.first() or ClassTimeSchedule.query.first())


def seed_demo(with_conflicts=False, password=None):
    """Insert the demo data set. The caller must ensure the database is empty."""
    password = password or os.environ.get('DEMO_PASSWORD') or DEFAULT_DEMO_PASSWORD

    users = {}
    for username, email, role in DEMO_USERS:
        u = User(username=username, email=email, role=role)
        u.set_password(password)
        db.session.add(u)
        users[username] = u

    depts = {code: Department(name=name, code=code) for name, code in DEPARTMENTS}
    db.session.add_all(depts.values())

    courses = {}
    for code, title, credits, ctype, dept in COURSES:
        courses[code] = Course(code=code, title=title, credit_hours=credits,
                               course_type=ctype, department=depts[dept])
    db.session.add_all(courses.values())

    teachers = {}
    for emp, name, designation, dept, username, cap, teach in TEACHERS:
        teachers[emp] = Teacher(employee_code=emp, full_name=name, designation=designation,
                                department=depts[dept], max_hours_per_week=cap,
                                courses=[courses[c] for c in teach],
                                user=users.get(username) if username else None)
    db.session.add_all(teachers.values())

    rooms = {}
    for number, floor, building, capacity, rtype in ROOMS:
        rooms[number] = Room(room_number=number, floor=floor, building=building,
                             capacity=capacity, room_type=rtype)
    db.session.add_all(rooms.values())

    sections = [Section(name=n, program=p, semester=s, strength=st) for n, p, s, st in SECTIONS]
    for idx, codes in SECTION_COURSES.items():
        sections[idx].courses = [courses[c] for c in codes]
    db.session.add_all(sections)

    slots = {}
    for day in DAYS:
        for start, end in PERIODS:
            slots[(day, start, end)] = TimeSlot(day=day, start_time=start, end_time=end)
    day, start, end, label = LAB_SLOT
    slots[(day, start, end)] = TimeSlot(day=day, start_time=start, end_time=end, label=label)
    db.session.add_all(slots.values())
    db.session.flush()

    def slot_for(day, start, course_code):
        if courses[course_code].course_type == 'lab' and (day, start, '17:00') in slots:
            return slots[(day, start, '17:00')]
        return next(s for (d, st, _), s in slots.items()
                    if d == day and st == start and s.label is None)

    rows = ENTRIES + (CONFLICT_ENTRIES if with_conflicts else [])
    creator = users['demo_admin']
    for course, emp, room, sec_idx, day, start, status in rows:
        section = sections[sec_idx]
        db.session.add(ClassTimeSchedule(
            course=courses[course], teacher=teachers[emp], room=rooms[room],
            section=section, time_slot=slot_for(day, start, course), status=status,
            semester_label=SEMESTER_LABEL_FMT.format(section.semester),
            created_by=creator.id))
    db.session.commit()
    return {
        'users': len(users), 'departments': len(depts), 'courses': len(courses),
        'teachers': len(teachers), 'rooms': len(rooms), 'sections': len(sections),
        'time_slots': len(slots), 'entries': len(rows),
    }
