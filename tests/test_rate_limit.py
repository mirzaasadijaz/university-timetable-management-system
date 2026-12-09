"""Login lockout and rate limiting (SRS F-AUTH01)."""
from datetime import timedelta

from app.models.login_throttle import LoginThrottle, utcnow
from tests.conftest import PASSWORD, login


def _fail(client, username='admin_user', ip=None):
    env = {'REMOTE_ADDR': ip} if ip else {}
    return client.post('/login', data={'username': username, 'password': 'wrong-password'},
                       environ_base=env)


def test_account_locks_after_five_failures(client, users):
    for _ in range(4):
        assert _fail(client).status_code == 302
    resp = _fail(client)
    assert resp.status_code == 429
    assert 'locked for 15 minutes' in resp.get_data(as_text=True)


def test_locked_account_rejects_correct_password(client, users):
    for _ in range(5):
        _fail(client)
    resp = login(client, 'admin_user')
    assert resp.status_code == 429
    assert 'Too many failed sign-in attempts' in resp.get_data(as_text=True)
    # Not logged in.
    assert client.get('/dashboard').status_code == 302


def test_lock_expires(client, users, db):
    for _ in range(5):
        _fail(client)
    row = LoginThrottle.query.filter_by(key='login-user:admin_user').one()
    row.locked_until = utcnow() - timedelta(seconds=1)
    row.window_start = utcnow() - timedelta(minutes=30)
    db.session.commit()
    assert login(client, 'admin_user').status_code == 302
    assert client.get('/dashboard').status_code == 200


def test_success_resets_the_username_counter(client, users):
    for _ in range(4):
        _fail(client)
    assert login(client, 'admin_user').status_code == 302
    assert LoginThrottle.query.filter_by(key='login-user:admin_user').first() is None


def test_unknown_usernames_lock_the_same_way(client, users):
    """No difference between real and made-up usernames (no enumeration)."""
    for _ in range(4):
        _fail(client, 'nobody-here')
    assert _fail(client, 'nobody-here').status_code == 429


def test_username_key_is_case_insensitive(client, users):
    for name in ('Admin_User', 'ADMIN_USER', 'admin_user', ' admin_user', 'aDmin_user'):
        _fail(client, name)
    assert login(client, 'admin_user').status_code == 429


def test_lock_is_per_username(client, users):
    for _ in range(5):
        _fail(client, 'admin_user')
    assert login(client, 'manager_user').status_code == 302


def test_ip_limit_blocks_spraying_many_usernames(app, client, users):
    app.config['LOGIN_IP_MAX_ATTEMPTS'] = 6
    for i in range(5):
        assert _fail(client, f'user{i}', ip='203.0.113.9').status_code == 302
    assert _fail(client, 'user5', ip='203.0.113.9').status_code == 429
    # Even a valid login from that address is refused while blocked...
    resp = client.post('/login', data={'username': 'admin_user', 'password': PASSWORD},
                       environ_base={'REMOTE_ADDR': '203.0.113.9'})
    assert resp.status_code == 429
    # ...but other addresses are unaffected.
    resp = client.post('/login', data={'username': 'admin_user', 'password': PASSWORD},
                       environ_base={'REMOTE_ADDR': '198.51.100.7'})
    assert resp.status_code == 302


def test_forwarded_for_is_ignored_without_proxy_config(app, client, users):
    app.config['LOGIN_IP_MAX_ATTEMPTS'] = 3
    for i in range(3):
        client.post('/login', data={'username': f'user{i}', 'password': 'x'},
                    headers={'X-Forwarded-For': f'10.0.0.{i}'})
    # All counted against the real address despite the spoofed header.
    assert LoginThrottle.query.filter_by(key='login-ip:127.0.0.1').one().count == 3


def test_proxy_fix_uses_forwarded_for_when_trusted(monkeypatch, tmp_path):
    from app import create_app, db
    from config import TestingConfig
    monkeypatch.setattr(TestingConfig, 'SQLALCHEMY_DATABASE_URI', f"sqlite:///{tmp_path / 'p.db'}")
    monkeypatch.setattr(TestingConfig, 'TRUST_PROXY_HEADERS', 1)
    app = create_app('testing')
    with app.app_context():
        db.create_all()
        c = app.test_client()
        c.post('/login', data={'username': 'someone', 'password': 'y'},
               headers={'X-Forwarded-For': '192.0.2.44'})
        assert LoginThrottle.query.filter_by(key='login-ip:192.0.2.44').one().count == 1
        db.drop_all()
