"""Authentication: login, logout, password hashing, sessions, CSRF."""
from app.models.user import User
from tests.conftest import PASSWORD, login


def test_login_success_redirects_to_dashboard(client, users):
    resp = login(client, 'admin_user')
    assert resp.status_code == 302
    assert resp.location.endswith('/dashboard')
    assert client.get('/dashboard').status_code == 200


def test_login_wrong_password(client, users):
    resp = login(client, 'admin_user', 'wrong-password')
    assert resp.status_code == 302 and resp.location.endswith('/login')
    assert client.get('/dashboard').status_code == 302  # still anonymous


def test_login_unknown_user(client, users):
    resp = client.post('/login', data={'username': 'nobody', 'password': PASSWORD},
                       follow_redirects=True)
    assert b'Invalid username or password' in resp.data


def test_inactive_user_cannot_log_in(client, users):
    resp = login(client, 'inactive_user')
    assert resp.location.endswith('/login')
    assert client.get('/dashboard').status_code == 302


def test_passwords_are_hashed(users):
    u = users['admin']
    assert u.password_hash != PASSWORD
    assert u.password_hash.startswith('$2')  # bcrypt
    assert u.check_password(PASSWORD)
    assert not u.check_password('nope')


def test_open_redirect_is_blocked(client, users):
    for target in ['https://evil.example/', '//evil.example/', '/\\evil.example']:
        resp = client.post(f'/login?next={target}',
                           data={'username': 'admin_user', 'password': PASSWORD})
        assert resp.location.endswith('/dashboard'), target
        client.post('/logout')


def test_local_next_redirect_is_allowed(client, users):
    resp = client.post('/login?next=/rooms/', data={'username': 'admin_user', 'password': PASSWORD})
    assert resp.location.endswith('/rooms/')


def test_logout_requires_post(as_role):
    c = as_role('admin')
    assert c.get('/logout').status_code == 405
    assert c.post('/logout').status_code == 302
    assert c.get('/dashboard').status_code == 302


def test_deactivated_user_loses_existing_session(as_role, users, db):
    c = as_role('manager')
    assert c.get('/dashboard').status_code == 200
    users['manager'].is_active = False
    db.session.commit()
    assert c.get('/dashboard').status_code == 302


def test_change_password(as_role, users):
    c = as_role('teacher')
    resp = c.post('/change-password', data={'current': PASSWORD, 'new_pw': 'new-password-123',
                                            'confirm': 'new-password-123'})
    assert resp.status_code == 302
    assert User.query.filter_by(username='teacher_user').first().check_password('new-password-123')


def test_csrf_is_enforced_when_enabled(app, users):
    app.config['WTF_CSRF_ENABLED'] = True
    c = app.test_client()
    resp = c.post('/login', data={'username': 'admin_user', 'password': PASSWORD})
    assert resp.status_code == 400  # missing CSRF token
