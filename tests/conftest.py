"""Shared fixtures. Every test gets a fresh SQLite database in a temp directory.

Set ``CTMS_TEST_DATABASE_URL`` (e.g. a throwaway PostgreSQL database) to run
the suite against another database; tables are created and dropped per test.
"""
import os

import pytest
from flask import g

from app import create_app, db as _db
from app.models.course import Course
from app.models.department import Department
from app.models.room import Room
from app.models.section import Section
from app.models.teacher import Teacher
from app.models.timeslot import TimeSlot
from app.models.user import User

PASSWORD = 'correct-horse-battery'


@pytest.fixture
def app(tmp_path, monkeypatch):
    url = os.environ.get('CTMS_TEST_DATABASE_URL') or f"sqlite:///{tmp_path / 'test.db'}"
    monkeypatch.setenv('TEST_DATABASE_URL', url)
    # TestingConfig reads the URL at import time, so set it on the class too.
    from config import TestingConfig
    monkeypatch.setattr(TestingConfig, 'SQLALCHEMY_DATABASE_URI', url)
    app = create_app('testing')

    # Tests run inside one app context, which Flask reuses for each test
    # request; drop Flask-Login's per-context user cache between requests so
    # several clients (roles) can be used in the same test.
    @app.teardown_request
    def _clear_login_cache(exc):
        g.pop('_login_user', None)

    with app.app_context():
        _db.create_all()
        yield app
        _db.session.remove()
        _db.drop_all()
        _db.engine.dispose()


@pytest.fixture
def db(app):
    return _db


def _user(username, role, active=True):
    u = User(username=username, email=f'{username}@example.test', role=role, is_active=active)
    u.set_password(PASSWORD)
    _db.session.add(u)
    return u


@pytest.fixture
def users(app):
    data = {role: _user(f'{role}_user', role) for role in
            ('super_admin', 'admin', 'manager', 'teacher')}
    data['inactive'] = _user('inactive_user', 'teacher', active=False)
    _db.session.commit()
    return data


@pytest.fixture
def data(app, users):
    """A small fictional catalogue: 2 teachers, 2 rooms, 2 sections, 2 courses, slots."""
    dept = Department(name='Department of Testing', code='TST')
    c1 = Course(code='TST101', title='Intro to Testing', department=dept)
    c2 = Course(code='TST201', title='Advanced Testing', department=dept)
    t1 = Teacher(full_name='Teacher One', employee_code='T-1', department=dept,
                 user=users['teacher'])
    t2 = Teacher(full_name='Teacher Two', employee_code='T-2', department=dept)
    r1 = Room(room_number='R1', building='Main', capacity=50)
    r2 = Room(room_number='R2', building='Main', capacity=50)
    s1 = Section(name='A', program='BS Testing', semester=1, strength=30)
    s2 = Section(name='B', program='BS Testing', semester=1, strength=30)
    slots = {
        'mon_9_10': TimeSlot(day='Monday', start_time='09:00', end_time='10:00'),
        'mon_930_1030': TimeSlot(day='Monday', start_time='09:30', end_time='10:30'),
        'mon_10_11': TimeSlot(day='Monday', start_time='10:00', end_time='11:00'),
        'mon_8_12': TimeSlot(day='Monday', start_time='08:00', end_time='12:00'),
        'tue_9_10': TimeSlot(day='Tuesday', start_time='09:00', end_time='10:00'),
    }
    _db.session.add_all([dept, c1, c2, t1, t2, r1, r2, s1, s2, *slots.values()])
    _db.session.commit()
    return {'dept': dept, 'courses': [c1, c2], 'teachers': [t1, t2], 'rooms': [r1, r2],
            'sections': [s1, s2], 'slots': slots}


def login(client, username, password=PASSWORD):
    return client.post('/login', data={'username': username, 'password': password})


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def as_role(app, users):
    """Return a logged-in test client for a role name."""
    def _make(role):
        c = app.test_client()
        resp = login(c, users[role].username)
        assert resp.status_code == 302, f'login failed for {role}'
        return c
    return _make


def entry_form(data, teacher=0, course=0, room=0, section=0, slot='mon_9_10'):
    """POST payload for the schedule form."""
    s = data['slots'][slot]
    return {
        'teacher_id': data['teachers'][teacher].id,
        'course_id': data['courses'][course].id,
        'room_id': data['rooms'][room].id,
        'section_id': data['sections'][section].id,
        'time_slot_id': s.id,
        'day': s.day, 'semester_filter': 1, 'building': 'Main',
    }
