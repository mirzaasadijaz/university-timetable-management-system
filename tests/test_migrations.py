"""Alembic migrations: fresh install and upgrades from earlier releases."""
import os
import sqlite3

import pytest
from flask_migrate import downgrade, stamp, upgrade
from sqlalchemy import inspect

from app import create_app, db
from app.models import constraints

MIGRATIONS = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'migrations')


@pytest.fixture
def make_app(monkeypatch):
    from config import TestingConfig

    def _make(url):
        monkeypatch.setattr(TestingConfig, 'SQLALCHEMY_DATABASE_URI', url)
        return create_app('testing')
    return _make


def _columns(conn, table):
    return {c['name']: c for c in inspect(conn).get_columns(table)}


def test_fresh_upgrade_matches_models(make_app, tmp_path):
    app = make_app(f"sqlite:///{tmp_path / 'fresh.db'}")
    with app.app_context():
        upgrade(directory=MIGRATIONS)
        with db.engine.connect() as conn:
            tables = set(inspect(conn).get_table_names()) - {'alembic_version'}
            assert tables == set(db.metadata.tables)
            assert len(constraints.installed(conn)) == 6
            assert 'max_hours_per_week' in _columns(conn, 'teachers')
            assert _columns(conn, 'teachers')['user_id']['nullable'] is True
        from alembic.autogenerate import compare_metadata
        from alembic.migration import MigrationContext
        with db.engine.connect() as conn:
            ctx = MigrationContext.configure(conn, opts={
                'include_object': lambda o, n, t, r, c: not (t == 'index' and n in constraints.OBJECT_NAMES),
                'render_as_batch': True})
            assert compare_metadata(ctx, db.metadata) == []


def _legacy_db(path):
    """Schema of the previous release (0002), with one teacher, as create_all made it."""
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR(80) NOT NULL UNIQUE,
            email VARCHAR(120) NOT NULL UNIQUE, password_hash VARCHAR(256) NOT NULL,
            role VARCHAR(20) NOT NULL, is_active BOOLEAN NOT NULL, created_at DATETIME,
            created_by INTEGER REFERENCES users(id));
        CREATE TABLE departments (id INTEGER PRIMARY KEY, name VARCHAR(100) NOT NULL UNIQUE,
            code VARCHAR(20) NOT NULL UNIQUE);
        CREATE TABLE teachers (id INTEGER PRIMARY KEY, user_id INTEGER UNIQUE REFERENCES users(id),
            full_name VARCHAR(120) NOT NULL, employee_code VARCHAR(20) NOT NULL UNIQUE,
            department_id INTEGER REFERENCES departments(id), designation VARCHAR(80) NOT NULL,
            contact VARCHAR(20));
        CREATE TABLE courses (id INTEGER PRIMARY KEY, code VARCHAR(20) NOT NULL UNIQUE,
            title VARCHAR(120) NOT NULL, credit_hours INTEGER NOT NULL, course_type VARCHAR(20) NOT NULL,
            department_id INTEGER REFERENCES departments(id));
        CREATE TABLE rooms (id INTEGER PRIMARY KEY, room_number VARCHAR(20) NOT NULL, floor VARCHAR(20),
            building VARCHAR(80), capacity INTEGER NOT NULL, room_type VARCHAR(20) NOT NULL,
            is_available BOOLEAN);
        CREATE TABLE time_slots (id INTEGER PRIMARY KEY, day VARCHAR(15) NOT NULL,
            start_time VARCHAR(8) NOT NULL, end_time VARCHAR(8) NOT NULL, label VARCHAR(50),
            UNIQUE (day, start_time, end_time));
        CREATE TABLE sections (id INTEGER PRIMARY KEY, name VARCHAR(50) NOT NULL,
            program VARCHAR(80) NOT NULL, semester INTEGER NOT NULL, strength INTEGER NOT NULL);
        CREATE TABLE class_time_schedule (id INTEGER PRIMARY KEY,
            teacher_id INTEGER NOT NULL REFERENCES teachers(id), course_id INTEGER NOT NULL REFERENCES courses(id),
            room_id INTEGER NOT NULL REFERENCES rooms(id), time_slot_id INTEGER NOT NULL REFERENCES time_slots(id),
            section_id INTEGER NOT NULL REFERENCES sections(id), semester_label VARCHAR(20) NOT NULL,
            status VARCHAR(15) NOT NULL, created_by INTEGER REFERENCES users(id), created_at DATETIME);
        CREATE INDEX ix_cts_teacher_slot ON class_time_schedule (teacher_id, time_slot_id);
        CREATE INDEX ix_cts_room_slot ON class_time_schedule (room_id, time_slot_id);
        CREATE INDEX ix_cts_section_slot ON class_time_schedule (section_id, time_slot_id);
        CREATE TABLE section_courses (section_id INTEGER NOT NULL REFERENCES sections(id),
            course_id INTEGER NOT NULL REFERENCES courses(id), PRIMARY KEY (section_id, course_id));
        CREATE TABLE teacher_courses (teacher_id INTEGER NOT NULL REFERENCES teachers(id),
            course_id INTEGER NOT NULL REFERENCES courses(id), PRIMARY KEY (teacher_id, course_id));
        INSERT INTO teachers (full_name, employee_code, designation) VALUES ('Kept', 'K-1', 'Lecturer');
        INSERT INTO courses (code, title, credit_hours, course_type) VALUES ('C1', 'C', 3, 'theory');
        INSERT INTO rooms (room_number, capacity, room_type, is_available) VALUES ('R', 40, 'classroom', 1);
        INSERT INTO sections (name, program, semester, strength) VALUES ('A', 'P', 1, 30);
        INSERT INTO time_slots (day, start_time, end_time) VALUES ('Monday', '09:00', '10:00');
        INSERT INTO time_slots (day, start_time, end_time) VALUES ('Monday', '09:30', '10:30');
        INSERT INTO class_time_schedule (teacher_id, course_id, room_id, time_slot_id, section_id,
            semester_label, status) VALUES (1, 1, 1, 1, 1, '1 Semester', 'published');
    """)
    conn.commit()
    conn.close()


def test_upgrade_from_previous_release_keeps_data(make_app, tmp_path):
    path = tmp_path / 'legacy.db'
    _legacy_db(path)
    app = make_app(f'sqlite:///{path}')
    with app.app_context():
        stamp(directory=MIGRATIONS, revision='0002_teacher_user_nullable')
        upgrade(directory=MIGRATIONS)
        with db.engine.connect() as conn:
            assert conn.exec_driver_sql('SELECT full_name FROM teachers').scalar() == 'Kept'
            assert conn.exec_driver_sql('SELECT count(*) FROM class_time_schedule').scalar() == 1
            assert len(constraints.installed(conn)) == 6
            assert 'login_throttle' in inspect(conn).get_table_names()
        # The safeguard now works on the upgraded database.
        with pytest.raises(Exception, match='schedule conflict'):
            with db.engine.begin() as conn:
                conn.exec_driver_sql(
                    "INSERT INTO class_time_schedule (teacher_id, course_id, room_id, time_slot_id, "
                    "section_id, semester_label, status) VALUES (1, 1, 1, 2, 1, 'x', 'published')")
        downgrade(directory=MIGRATIONS, revision='0002_teacher_user_nullable')
        with db.engine.connect() as conn:
            assert constraints.installed(conn) == set()
            assert 'max_hours_per_week' not in _columns(conn, 'teachers')


def test_upgrade_refuses_when_published_entries_clash(make_app, tmp_path):
    path = tmp_path / 'clash.db'
    _legacy_db(path)
    conn = sqlite3.connect(path)
    conn.execute("INSERT INTO teachers (full_name, employee_code, designation) VALUES ('B', 'B-1', 'L')")
    conn.execute("INSERT INTO class_time_schedule (teacher_id, course_id, room_id, time_slot_id, "
                 "section_id, semester_label, status) VALUES (2, 1, 1, 2, 1, 'x', 'published')")
    conn.commit(); conn.close()
    app = make_app(f'sqlite:///{path}')
    with app.app_context():
        stamp(directory=MIGRATIONS, revision='0002_teacher_user_nullable')
        with pytest.raises(SystemExit):  # Flask-Migrate exits after logging the error
            upgrade(directory=MIGRATIONS)
        with db.engine.connect() as conn:
            assert 'max_hours_per_week' not in _columns(conn, 'teachers')
            assert conn.exec_driver_sql('SELECT version_num FROM alembic_version').scalar() \
                == '0002_teacher_user_nullable'


def test_init_db_stamps_fresh_database(make_app, tmp_path):
    app = make_app(f"sqlite:///{tmp_path / 'init.db'}")
    with app.app_context():
        result = app.test_cli_runner().invoke(args=['init-db'])
        assert result.exit_code == 0, result.output
        assert 'safeguards are installed' in result.output
        with db.engine.connect() as conn:
            assert conn.exec_driver_sql('SELECT version_num FROM alembic_version').scalar() \
                == '0003_safeguards'
        result = app.test_cli_runner().invoke(args=['db-safeguards', '--check'])
        assert '6 of 6' in result.output


@pytest.mark.parametrize('nullable,expected', [(True, '0002_teacher_user_nullable'),
                                               (False, '0001_baseline')])
def test_upgrade_db_detects_unversioned_databases(make_app, tmp_path, nullable, expected):
    path = tmp_path / 'legacy.db'
    _legacy_db(path)
    if not nullable:  # original release: teachers.user_id NOT NULL
        conn = sqlite3.connect(path)
        conn.executescript("""
            DELETE FROM class_time_schedule; DELETE FROM teachers;
            ALTER TABLE teachers RENAME TO old_teachers;
            CREATE TABLE teachers (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL UNIQUE REFERENCES users(id),
                full_name VARCHAR(120) NOT NULL, employee_code VARCHAR(20) NOT NULL UNIQUE,
                department_id INTEGER REFERENCES departments(id), designation VARCHAR(80) NOT NULL,
                contact VARCHAR(20));
            DROP TABLE old_teachers;
        """)
        conn.commit(); conn.close()
    app = make_app(f'sqlite:///{path}')
    with app.app_context():
        result = app.test_cli_runner().invoke(args=['upgrade-db'])
        assert result.exit_code == 0, result.output
        assert f'recording it as {expected}' in result.output
        with db.engine.connect() as conn:
            assert conn.exec_driver_sql('SELECT version_num FROM alembic_version').scalar() \
                == '0003_safeguards'
            assert _columns(conn, 'teachers')['user_id']['nullable'] is True
        # Running it again is a no-op.
        result = app.test_cli_runner().invoke(args=['upgrade-db'])
        assert result.exit_code == 0 and 'recording' not in result.output


def test_upgrade_db_on_empty_database(make_app, tmp_path):
    app = make_app(f"sqlite:///{tmp_path / 'empty.db'}")
    with app.app_context():
        result = app.test_cli_runner().invoke(args=['upgrade-db'])
        assert result.exit_code == 0, result.output
        with db.engine.connect() as conn:
            assert len(constraints.installed(conn)) == 6


def test_healthz(client):
    assert client.get('/healthz').get_json() == {'status': 'ok'}
