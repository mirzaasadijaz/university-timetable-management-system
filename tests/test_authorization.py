"""Role-based access control for every sensitive route."""
import pytest

from app.models.schedule import ClassTimeSchedule
from app.models.user import User

ALL = {'super_admin', 'admin', 'manager', 'teacher'}
MANAGERS = {'super_admin', 'admin', 'manager'}
ADMINS = {'super_admin', 'admin'}
SUPER = {'super_admin'}

# (method, path template, roles allowed). {id} values are filled from fixtures.
MATRIX = [
    ('GET', '/dashboard', ALL),
    ('GET', '/schedules/timetable', ALL),
    ('GET', '/timeslots/', ALL),
    ('GET', '/schedules/', MANAGERS),
    ('GET', '/clashes/report', MANAGERS),
    ('GET', '/teachers/', MANAGERS),
    ('GET', '/courses/', MANAGERS),
    ('GET', '/rooms/', MANAGERS),
    ('GET', '/sections/', MANAGERS),
    ('GET', '/departments/', MANAGERS),
    ('GET', '/data/', MANAGERS),
    ('GET', '/data/export/csv', MANAGERS),
    ('GET', '/schedules/add', ADMINS),
    ('GET', '/schedules/{entry}/edit', ADMINS),
    ('POST', '/schedules/{entry}/publish', ADMINS),
    ('GET', '/teachers/add', ADMINS),
    ('GET', '/courses/add', ADMINS),
    ('GET', '/rooms/add', ADMINS),
    ('GET', '/sections/add', ADMINS),
    ('GET', '/timeslots/add', ADMINS),
    ('GET', '/departments/add', ADMINS),
    ('GET', '/data/import/teachers', ADMINS),
    ('GET', '/users/', ADMINS),
    ('GET', '/users/add', ADMINS),
    ('POST', '/courses/{course}/delete', SUPER),
    ('POST', '/rooms/{room}/delete', SUPER),
    ('POST', '/timeslots/{slot}/delete', SUPER),
    ('POST', '/sections/{section}/delete', SUPER),
    ('POST', '/teachers/{teacher}/delete', SUPER),
    ('POST', '/departments/{dept}/delete', SUPER),
    ('POST', '/users/{victim}/delete', SUPER),
    ('GET', '/schedules/generate', ADMINS),
    ('POST', '/schedules/publish-drafts', ADMINS),
    ('GET', '/reports/workload', MANAGERS),
    ('GET', '/reports/workload.csv', MANAGERS),
    ('GET', '/reports/workload.pdf', MANAGERS),
    ('GET', '/reports/clashes.csv', MANAGERS),
    ('GET', '/reports/clashes.pdf', MANAGERS),
    ('GET', '/reports/timetable.pdf', ALL),
]


@pytest.fixture
def ids(data, users, db):
    entry = ClassTimeSchedule(teacher=data['teachers'][0], course=data['courses'][0],
                              room=data['rooms'][0], section=data['sections'][0],
                              time_slot=data['slots']['mon_9_10'])
    victim = User(username='victim', email='victim@example.test', role='teacher')
    victim.set_password('whatever-123')
    db.session.add_all([entry, victim]); db.session.commit()
    return {'entry': entry.id, 'course': data['courses'][1].id, 'room': data['rooms'][1].id,
            'slot': data['slots']['tue_9_10'].id, 'section': data['sections'][1].id,
            'teacher': data['teachers'][1].id, 'dept': data['dept'].id, 'victim': victim.id}


@pytest.mark.parametrize('role', sorted(ALL))
@pytest.mark.parametrize('method,path,allowed', MATRIX, ids=[f'{m} {p}' for m, p, _ in MATRIX])
def test_role_matrix(as_role, ids, role, method, path, allowed):
    c = as_role(role)
    url = path.format(**ids)
    resp = c.open(url, method=method)
    if role in allowed:
        assert resp.status_code in (200, 302), f'{role} should reach {method} {url}'
    else:
        assert resp.status_code == 403, f'{role} must be denied {method} {url}'


@pytest.mark.parametrize('method,path,allowed', MATRIX, ids=[f'{m} {p}' for m, p, _ in MATRIX])
def test_anonymous_is_sent_to_login(client, ids, method, path, allowed):
    resp = client.open(path.format(**ids), method=method)
    assert resp.status_code == 302
    assert '/login' in resp.location


def test_manager_cannot_modify_schedule(as_role, ids, data):
    c = as_role('manager')
    before = ClassTimeSchedule.query.count()
    assert c.post('/schedules/add', data={}).status_code == 403
    assert c.post(f'/schedules/{ids["entry"]}/delete').status_code == 403
    assert ClassTimeSchedule.query.count() == before


def test_teacher_cannot_delete_entries(as_role, ids, db):
    c = as_role('teacher')
    assert c.post(f'/schedules/{ids["entry"]}/delete').status_code == 403
    assert db.session.get(ClassTimeSchedule, ids['entry']) is not None


def test_admin_cannot_take_over_super_admin(as_role, users, db):
    """Regression: admins could previously reset a super admin's password."""
    c = as_role('admin')
    sa = users['super_admin']
    assert c.get(f'/users/{sa.id}/edit').status_code == 403
    resp = c.post(f'/users/{sa.id}/edit', data={
        'username': sa.username, 'email': sa.email, 'password': 'hijacked-password',
        'role': 'manager', 'is_active': 'y'})
    assert resp.status_code == 403
    assert c.post(f'/users/{sa.id}/toggle').status_code == 403
    db.session.refresh(sa)
    assert sa.role == 'super_admin' and sa.is_active
    assert not sa.check_password('hijacked-password')


def test_admin_cannot_manage_other_admins(as_role, db):
    other = User(username='admin_two', email='a2@example.test', role='admin')
    other.set_password('whatever-123')
    db.session.add(other); db.session.commit()
    c = as_role('admin')
    assert c.get(f'/users/{other.id}/edit').status_code == 403
    assert c.post(f'/users/{other.id}/toggle').status_code == 403


def test_admin_cannot_create_super_admin(as_role):
    c = as_role('admin')
    resp = c.post('/users/add', data={'username': 'sneaky', 'email': 's@example.com',
                                      'password': 'password-123', 'role': 'super_admin',
                                      'is_active': 'y'})
    assert resp.status_code == 200  # form re-rendered with a validation error
    assert User.query.filter_by(username='sneaky').first() is None


def test_admin_can_manage_teacher_accounts(as_role, users, db):
    c = as_role('admin')
    t = users['teacher']
    assert c.post(f'/users/{t.id}/toggle').status_code == 302
    db.session.refresh(t)
    assert t.is_active is False


def test_super_admin_cannot_deactivate_self(as_role, users, db):
    c = as_role('super_admin')
    sa = users['super_admin']
    c.post(f'/users/{sa.id}/toggle')
    db.session.refresh(sa)
    assert sa.is_active


def test_teacher_only_sees_own_timetable(as_role, data, db):
    t1, t2 = data['teachers']
    mine = ClassTimeSchedule(teacher=t1, course=data['courses'][0], room=data['rooms'][0],
                             section=data['sections'][0], time_slot=data['slots']['mon_9_10'],
                             status='published')
    other = ClassTimeSchedule(teacher=t2, course=data['courses'][1], room=data['rooms'][1],
                              section=data['sections'][1], time_slot=data['slots']['tue_9_10'],
                              status='published')
    db.session.add_all([mine, other]); db.session.commit()
    c = as_role('teacher')
    # Even when asking for another teacher's timetable explicitly.
    html = c.get(f'/schedules/timetable?teacher_id={t2.id}').get_data(as_text=True)
    assert 'TST101' in html
    assert 'TST201' not in html


def test_teacher_without_profile_sees_no_entries(app, data, db):
    from app.models.user import User
    from tests.conftest import login
    u = User(username='unlinked', email='u@example.test', role='teacher')
    u.set_password('password-123')
    db.session.add(u)
    db.session.add(ClassTimeSchedule(teacher=data['teachers'][1], course=data['courses'][1],
                                     room=data['rooms'][1], section=data['sections'][1],
                                     time_slot=data['slots']['tue_9_10'], status='published'))
    db.session.commit()
    c = app.test_client()
    login(c, 'unlinked', 'password-123')
    html = c.get('/schedules/timetable').get_data(as_text=True)
    assert 'not linked to a teacher profile' in html
    assert 'TST201' not in html
