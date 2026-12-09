"""Application startup, configuration and package layout."""
import pathlib

import pytest

from app import create_app

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_testing_app_starts(app, client):
    assert app.testing
    assert client.get('/').status_code == 200
    assert client.get('/login').status_code == 200


def test_every_python_package_has_a_correct_init_file():
    for pkg in ['app', 'app/models', 'app/blueprints', 'app/services', 'app/utils']:
        assert (ROOT / pkg / '__init__.py').is_file(), pkg
    malformed = [p for p in ROOT.joinpath('app').rglob('*.py')
                 if 'init' in p.name and p.name != '__init__.py']
    assert malformed == []


def test_production_requires_secret_key(monkeypatch):
    from config import ProductionConfig
    monkeypatch.setattr(ProductionConfig, 'SECRET_KEY', None)
    monkeypatch.setattr(ProductionConfig, 'SQLALCHEMY_DATABASE_URI', 'sqlite://')
    with pytest.raises(RuntimeError, match='SECRET_KEY'):
        create_app('production')


def test_production_rejects_short_secret_key(monkeypatch):
    from config import ProductionConfig
    monkeypatch.setattr(ProductionConfig, 'SECRET_KEY', 'dev-key-CHANGE-THIS')
    monkeypatch.setattr(ProductionConfig, 'SQLALCHEMY_DATABASE_URI', 'sqlite://')
    with pytest.raises(RuntimeError, match='SECRET_KEY'):
        create_app('production')


def test_production_requires_database_url(monkeypatch):
    from config import ProductionConfig
    monkeypatch.setattr(ProductionConfig, 'SECRET_KEY', 'x' * 64)
    monkeypatch.setattr(ProductionConfig, 'SQLALCHEMY_DATABASE_URI', None)
    with pytest.raises(RuntimeError, match='DATABASE_URL'):
        create_app('production')


def test_production_config_is_hardened(monkeypatch):
    from config import ProductionConfig
    monkeypatch.setattr(ProductionConfig, 'SECRET_KEY', 'x' * 64)
    monkeypatch.setattr(ProductionConfig, 'SQLALCHEMY_DATABASE_URI', 'sqlite://')
    app = create_app('production')
    assert app.debug is False
    assert app.config['SESSION_COOKIE_SECURE'] is True
    assert app.config['SESSION_COOKIE_HTTPONLY'] is True
    assert app.config['SESSION_COOKIE_SAMESITE'] == 'Lax'
    assert app.config['WTF_CSRF_ENABLED'] is True


def test_no_hardcoded_fallback_secret_in_source():
    source = (ROOT / 'config.py').read_text()
    assert 'dev-key-CHANGE-THIS' not in source


def test_development_without_secret_uses_random_key(monkeypatch):
    from config import DevelopmentConfig
    monkeypatch.setattr(DevelopmentConfig, 'SECRET_KEY', None)
    monkeypatch.setattr(DevelopmentConfig, 'SQLALCHEMY_DATABASE_URI', 'sqlite://')
    with pytest.warns(RuntimeWarning):
        a = create_app('development')
    with pytest.warns(RuntimeWarning):
        b = create_app('development')
    assert len(a.config['SECRET_KEY']) >= 32
    assert a.config['SECRET_KEY'] != b.config['SECRET_KEY']


def test_unknown_config_name_is_rejected():
    with pytest.raises(RuntimeError):
        create_app('staging-typo')


def test_security_headers(client):
    resp = client.get('/login')
    assert resp.headers['X-Content-Type-Options'] == 'nosniff'
    assert resp.headers['X-Frame-Options'] == 'DENY'
