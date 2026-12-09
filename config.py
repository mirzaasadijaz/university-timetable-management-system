"""Application configuration.

The active configuration is chosen with the ``APP_CONFIG`` environment
variable (``development``, ``production`` or ``testing``). Secrets are never
hard-coded: production refuses to start without ``SECRET_KEY`` and
``DATABASE_URL``.
"""
import os
import secrets
import warnings
from datetime import timedelta

from dotenv import load_dotenv

load_dotenv()


def _bool_env(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ('1', 'true', 'yes', 'on')


class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600
    ITEMS_PER_PAGE = int(os.environ.get('ITEMS_PER_PAGE', 20))

    # Uploads (CSV import) are small text files.
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024

    # Session / cookie hardening
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'
    SESSION_COOKIE_SECURE = False
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = 'Lax'
    REMEMBER_COOKIE_SECURE = False
    REMEMBER_COOKIE_DURATION = timedelta(days=7)
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)

    # Login lockout / rate limiting (SRS F-AUTH01: 5 attempts, 15 minutes).
    LOGIN_MAX_ATTEMPTS = int(os.environ.get('LOGIN_MAX_ATTEMPTS', 5))
    LOGIN_LOCKOUT_MINUTES = int(os.environ.get('LOGIN_LOCKOUT_MINUTES', 15))
    LOGIN_IP_MAX_ATTEMPTS = int(os.environ.get('LOGIN_IP_MAX_ATTEMPTS', 20))
    RESET_MAX_REQUESTS = int(os.environ.get('RESET_MAX_REQUESTS', 5))

    # Number of reverse proxies in front of the app whose X-Forwarded-For /
    # X-Forwarded-Proto headers should be trusted (0 = trust none).
    TRUST_PROXY_HEADERS = int(os.environ.get('TRUST_PROXY_HEADERS', 0))

    # Password reset email (SRS F-AUTH03/04).
    PASSWORD_RESET_MAX_AGE = int(os.environ.get('PASSWORD_RESET_MAX_AGE', 3600))  # seconds
    # Public address used in emailed links, e.g. https://timetable.example.edu
    # Links are never built from the request's Host header.
    APP_BASE_URL = (os.environ.get('APP_BASE_URL') or '').rstrip('/') or None
    MAIL_SERVER = os.environ.get('MAIL_SERVER')
    MAIL_PORT = int(os.environ.get('MAIL_PORT', 587))
    MAIL_USE_TLS = _bool_env('MAIL_USE_TLS', True)
    MAIL_USE_SSL = _bool_env('MAIL_USE_SSL', False)
    MAIL_USERNAME = os.environ.get('MAIL_USERNAME')
    MAIL_PASSWORD = os.environ.get('MAIL_PASSWORD')
    MAIL_DEFAULT_SENDER = os.environ.get('MAIL_DEFAULT_SENDER', 'CTMS <no-reply@localhost>')
    MAIL_BACKEND = os.environ.get('MAIL_BACKEND') or 'console'

    # Institution name printed on PDF timetables.
    INSTITUTION_NAME = os.environ.get('INSTITUTION_NAME', 'University Timetable')

    DEBUG = False
    TESTING = False

    @classmethod
    def init_app(cls, app):
        """Hook for configuration-specific validation."""


class DevelopmentConfig(Config):
    DEBUG = _bool_env('FLASK_DEBUG', True)
    # Relative SQLite paths resolve inside Flask's instance/ folder.
    SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL') or 'sqlite:///ctms_dev.db'

    @classmethod
    def init_app(cls, app):
        if not app.config.get('SECRET_KEY'):
            # Local development only: a random key per process. Sessions are
            # reset when the server restarts. Set SECRET_KEY in .env to keep them.
            app.config['SECRET_KEY'] = secrets.token_hex(32)
            warnings.warn('SECRET_KEY is not set; using a random development key.',
                          RuntimeWarning, stacklevel=2)


class ProductionConfig(Config):
    DEBUG = False
    SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL')
    SESSION_COOKIE_SECURE = _bool_env('SESSION_COOKIE_SECURE', True)
    REMEMBER_COOKIE_SECURE = _bool_env('SESSION_COOKIE_SECURE', True)
    PREFERRED_URL_SCHEME = 'https'
    # Send real email only when an SMTP server is configured.
    MAIL_BACKEND = os.environ.get('MAIL_BACKEND') or (
        'smtp' if os.environ.get('MAIL_SERVER') else 'disabled')

    @classmethod
    def init_app(cls, app):
        key = app.config.get('SECRET_KEY')
        if not key or len(key) < 32:
            raise RuntimeError(
                'SECRET_KEY must be set to a random value of at least 32 characters '
                'in production. Generate one with: '
                'python -c "import secrets; print(secrets.token_hex(32))"')
        if not app.config.get('SQLALCHEMY_DATABASE_URI'):
            raise RuntimeError('DATABASE_URL must be set in production.')
        if app.debug:
            raise RuntimeError('Debug mode must be disabled in production.')
        if app.config['MAIL_BACKEND'] not in ('smtp', 'disabled'):
            raise RuntimeError('MAIL_BACKEND must be "smtp" or "disabled" in production.')
        if app.config['MAIL_BACKEND'] == 'smtp':
            if not app.config.get('MAIL_SERVER'):
                raise RuntimeError('MAIL_SERVER must be set when MAIL_BACKEND=smtp.')
            if not app.config.get('APP_BASE_URL'):
                raise RuntimeError(
                    'APP_BASE_URL (e.g. https://timetable.example.edu) must be set when '
                    'password reset email is enabled, so reset links point to your site.')


class TestingConfig(Config):
    TESTING = True
    SECRET_KEY = 'testing-only-secret-key-not-for-production-use'
    SQLALCHEMY_DATABASE_URI = os.environ.get('TEST_DATABASE_URL', 'sqlite:///:memory:')
    WTF_CSRF_ENABLED = False
    BCRYPT_LOG_ROUNDS = 4  # fast hashing for tests only
    MAIL_BACKEND = 'memory'
    MAIL_SEND_SYNC = True
    APP_BASE_URL = 'http://ctms.test'


config = {
    'development': DevelopmentConfig,
    'production': ProductionConfig,
    'testing': TestingConfig,
    'default': DevelopmentConfig,
}
