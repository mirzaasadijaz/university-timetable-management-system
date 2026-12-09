"""Demo data seeding."""
import click
import pytest

from app.cli import run_seed
from app.demo_data import seed_demo, DEMO_USERS
from app.models.schedule import ClassTimeSchedule
from app.models.user import User
from app.services.clash_detector import ClashDetector


def test_seed_demo_creates_clean_schedule(app):
    counts = seed_demo()
    assert counts['entries'] == ClassTimeSchedule.query.count() > 0
    assert User.query.count() == len(DEMO_USERS)
    assert ClashDetector.count() == 0


def test_seed_with_conflicts_has_conflicts(app):
    seed_demo(with_conflicts=True)
    clashes = ClashDetector.get_all_clashes()
    assert len(clashes['teacher']) == 1
    assert len(clashes['room']) == 1
    assert len(clashes['section']) == 1


def test_seed_refuses_non_empty_database(app, users):
    with pytest.raises(click.ClickException, match='already contains data'):
        run_seed()


def test_seed_refuses_production(app):
    app.config['CONFIG_NAME'] = 'production'
    with pytest.raises(click.ClickException, match='production'):
        run_seed()


def test_demo_teacher_can_log_in_and_sees_own_classes(app):
    seed_demo()
    c = app.test_client()
    resp = c.post('/login', data={'username': 'demo_teacher', 'password': 'demo-pass-2026'})
    assert resp.status_code == 302
    html = c.get('/schedules/timetable').get_data(as_text=True)
    assert 'Dr. Amina Rahimi' in html
    assert 'Ms. Leila Haddad' not in html
