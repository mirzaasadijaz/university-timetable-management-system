"""Password reset by email (SRS F-AUTH03 / F-AUTH04)."""
import re

import pytest

from app.blueprints.auth import make_reset_token, user_from_reset_token
from tests.conftest import PASSWORD, login


@pytest.fixture
def outbox(app):
    app.extensions['mail_outbox'] = []
    return app.extensions['mail_outbox']


def _link(msg):
    m = re.search(r'(http://ctms\.test/reset-password/\S+)', msg.get_content())
    assert m, msg.get_content()
    return m.group(1).replace('http://ctms.test', '')


def test_login_page_links_to_reset(client):
    assert '/forgot-password' in client.get('/login').get_data(as_text=True)


def test_reset_email_is_sent_to_registered_address(client, users, outbox):
    resp = client.post('/forgot-password', data={'email': 'admin_user@example.test'})
    assert resp.status_code == 302
    assert len(outbox) == 1
    assert outbox[0]['To'] == 'admin_user@example.test'
    assert 'valid for 60 minutes' in client.get('/login').get_data(as_text=True)


def test_email_lookup_is_case_insensitive(client, users, outbox):
    client.post('/forgot-password', data={'email': 'ADMIN_USER@Example.TEST'})
    assert len(outbox) == 1


def test_unknown_email_gets_same_answer_and_no_mail(client, users, outbox):
    known = client.post('/forgot-password', data={'email': 'admin_user@example.test'},
                        follow_redirects=True).get_data(as_text=True)
    unknown = client.post('/forgot-password', data={'email': 'ghost@example.test'},
                          follow_redirects=True).get_data(as_text=True)
    assert len(outbox) == 1
    msg = 'If an active account uses that email address'
    assert msg in known and msg in unknown


def test_inactive_account_gets_no_mail(client, users, outbox):
    client.post('/forgot-password', data={'email': 'inactive_user@example.test'})
    assert outbox == []


def test_full_reset_flow(client, users, outbox):
    client.post('/forgot-password', data={'email': 'manager_user@example.test'})
    link = _link(outbox[0])
    assert client.get(link).status_code == 200
    resp = client.post(link, data={'new_pw': 'brand-new-pass-1', 'confirm': 'brand-new-pass-1'})
    assert resp.status_code == 302 and '/login' in resp.location
    assert login(client, 'manager_user', PASSWORD).status_code == 302
    assert client.get('/dashboard').status_code == 302  # old password no longer works
    assert login(client, 'manager_user', 'brand-new-pass-1').status_code == 302
    assert client.get('/dashboard').status_code == 200


def test_link_works_only_once(client, users, outbox):
    client.post('/forgot-password', data={'email': 'manager_user@example.test'})
    link = _link(outbox[0])
    client.post(link, data={'new_pw': 'brand-new-pass-1', 'confirm': 'brand-new-pass-1'})
    resp = client.get(link)
    assert resp.status_code == 302 and '/forgot-password' in resp.location


def test_expired_token_is_rejected(app, users, monkeypatch):
    token = make_reset_token(users['admin'])
    app.config['PASSWORD_RESET_MAX_AGE'] = -1
    assert user_from_reset_token(token) is None


def test_tampered_token_is_rejected(app, users):
    token = make_reset_token(users['admin'])
    assert user_from_reset_token(token[:-2] + ('AA' if token[-2:] != 'AA' else 'BB')) is None
    assert user_from_reset_token('not-a-token') is None


def test_token_from_other_secret_is_rejected(app, users):
    token = make_reset_token(users['admin'])
    app.config['SECRET_KEY'] = 'another-secret-key-of-sufficient-length-xx'
    assert user_from_reset_token(token) is None


def test_password_mismatch_and_short_password(client, users, outbox):
    client.post('/forgot-password', data={'email': 'manager_user@example.test'})
    link = _link(outbox[0])
    assert client.post(link, data={'new_pw': 'abcdefgh1', 'confirm': 'different1'}).status_code == 200
    assert client.post(link, data={'new_pw': 'short', 'confirm': 'short'}).status_code == 200
    assert user_from_reset_token(link.rsplit('/', 1)[1]) is not None  # still unused


def test_reset_link_uses_configured_base_url_not_host_header(client, users, outbox):
    client.post('/forgot-password', data={'email': 'admin_user@example.test'},
                headers={'Host': 'evil.example'})
    assert 'evil.example' not in outbox[0].get_content()
    assert 'http://ctms.test/reset-password/' in outbox[0].get_content()


def test_reset_requests_are_rate_limited(app, client, users, outbox):
    for _ in range(5):
        client.post('/forgot-password', data={'email': 'admin_user@example.test'})
    resp = client.post('/forgot-password', data={'email': 'admin_user@example.test'})
    assert resp.status_code == 429
    assert len(outbox) == 5


def test_reset_clears_login_lockout(client, users, outbox):
    for _ in range(5):
        client.post('/login', data={'username': 'manager_user', 'password': 'nope'})
    client.post('/forgot-password', data={'email': 'manager_user@example.test'})
    link = _link(outbox[0])
    client.post(link, data={'new_pw': 'brand-new-pass-1', 'confirm': 'brand-new-pass-1'})
    assert login(client, 'manager_user', 'brand-new-pass-1').status_code == 302


def test_disabled_mail_shows_explanation(app, client, users):
    app.config['MAIL_BACKEND'] = 'disabled'
    html = client.get('/forgot-password').get_data(as_text=True)
    assert 'not set up on this server' in html
    resp = client.post('/forgot-password', data={'email': 'admin_user@example.test'})
    assert resp.status_code == 200


def test_console_backend_prints_instead_of_sending(app, client, users, capsys):
    app.config['MAIL_BACKEND'] = 'console'
    client.post('/forgot-password', data={'email': 'admin_user@example.test'})
    assert '/reset-password/' in capsys.readouterr().out


def test_smtp_backend_uses_starttls_and_login(app, users, monkeypatch):
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            sent['server'] = (host, port)
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self, context): sent['tls'] = True
        def login(self, u, p): sent['login'] = (u, p)
        def send_message(self, msg): sent['to'] = msg['To']

    import app.services.mailer as mailer
    monkeypatch.setattr(mailer.smtplib, 'SMTP', FakeSMTP)
    app.config.update(MAIL_BACKEND='smtp', MAIL_SERVER='smtp.example.test', MAIL_PORT=587,
                      MAIL_USERNAME='mailer', MAIL_PASSWORD='secret', MAIL_SEND_SYNC=True)
    app.test_client().post('/forgot-password', data={'email': 'admin_user@example.test'})
    assert sent == {'server': ('smtp.example.test', 587), 'tls': True,
                    'login': ('mailer', 'secret'), 'to': 'admin_user@example.test'}


def test_production_requires_base_url_when_smtp_enabled(monkeypatch):
    from app import create_app
    from config import ProductionConfig
    monkeypatch.setattr(ProductionConfig, 'SECRET_KEY', 'x' * 40)
    monkeypatch.setattr(ProductionConfig, 'SQLALCHEMY_DATABASE_URI', 'sqlite://')
    monkeypatch.setattr(ProductionConfig, 'MAIL_BACKEND', 'smtp')
    monkeypatch.setattr(ProductionConfig, 'MAIL_SERVER', 'smtp.example.test')
    monkeypatch.setattr(ProductionConfig, 'APP_BASE_URL', None)
    with pytest.raises(RuntimeError, match='APP_BASE_URL'):
        create_app('production')
    monkeypatch.setattr(ProductionConfig, 'MAIL_BACKEND', 'console')
    with pytest.raises(RuntimeError, match='MAIL_BACKEND'):
        create_app('production')
