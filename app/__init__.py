import os

from flask import Flask, render_template
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_wtf import CSRFProtect
from flask_migrate import Migrate
from flask_bcrypt import Bcrypt

from config import config

db = SQLAlchemy()
login = LoginManager()
csrf = CSRFProtect()
migrate = Migrate()
bcrypt = Bcrypt()


def create_app(config_name=None):
    """Application factory.

    ``config_name`` falls back to the ``APP_CONFIG`` environment variable and
    then to ``development``.
    """
    config_name = config_name or os.environ.get('APP_CONFIG', 'default')
    if config_name not in config:
        raise RuntimeError(f'Unknown APP_CONFIG "{config_name}". '
                           f'Use one of: {", ".join(sorted(config))}.')
    cfg = config[config_name]

    app = Flask(__name__)
    app.config.from_object(cfg)
    app.config['CONFIG_NAME'] = 'development' if config_name == 'default' else config_name
    cfg.init_app(app)

    if app.config.get('TRUST_PROXY_HEADERS'):
        # Behind N reverse proxies: take the client IP / scheme from their
        # X-Forwarded-* headers (needed for per-IP login rate limiting).
        from werkzeug.middleware.proxy_fix import ProxyFix
        n = app.config['TRUST_PROXY_HEADERS']
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=n, x_proto=n, x_host=0)

    # Initialise extensions
    db.init_app(app)
    login.init_app(app)
    csrf.init_app(app)
    # render_as_batch lets Alembic alter columns on SQLite.
    migrate.init_app(app, db, render_as_batch=True)
    bcrypt.init_app(app)

    login.login_view = 'auth.login'
    login.login_message = 'Please log in to access this page.'
    login.login_message_category = 'warning'
    login.session_protection = 'strong'

    # Import all models so SQLAlchemy registers every table.
    with app.app_context():
        from app import models  # noqa: F401

    # Register blueprints
    from app.blueprints.auth import auth_bp
    from app.blueprints.dashboard import dashboard_bp
    from app.blueprints.users import users_bp
    from app.blueprints.teachers import teachers_bp
    from app.blueprints.courses import courses_bp
    from app.blueprints.rooms import rooms_bp
    from app.blueprints.timeslots import timeslots_bp
    from app.blueprints.sections import sections_bp
    from app.blueprints.schedules import schedules_bp
    from app.blueprints.clashes import clashes_bp
    from app.blueprints.import_export import ie_bp
    from app.blueprints.departments import departments_bp
    from app.blueprints.main import main_bp
    from app.blueprints.api import api_bp
    from app.blueprints.reports import reports_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(users_bp, url_prefix='/users')
    app.register_blueprint(teachers_bp, url_prefix='/teachers')
    app.register_blueprint(courses_bp, url_prefix='/courses')
    app.register_blueprint(rooms_bp, url_prefix='/rooms')
    app.register_blueprint(timeslots_bp, url_prefix='/timeslots')
    app.register_blueprint(sections_bp, url_prefix='/sections')
    app.register_blueprint(schedules_bp, url_prefix='/schedules')
    app.register_blueprint(clashes_bp, url_prefix='/clashes')
    app.register_blueprint(ie_bp, url_prefix='/data')
    app.register_blueprint(departments_bp, url_prefix='/departments')
    app.register_blueprint(api_bp, url_prefix='/api')
    app.register_blueprint(reports_bp, url_prefix='/reports')

    from app.cli import register_cli
    register_cli(app)

    from datetime import datetime, timezone

    @app.context_processor
    def inject_globals():
        return {'current_year': datetime.now(timezone.utc).year}

    @app.after_request
    def security_headers(response):
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('X-Frame-Options', 'DENY')
        response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
        # All assets are served from this site (Bootstrap is bundled). Inline
        # scripts/styles are still used by some templates.
        response.headers.setdefault(
            'Content-Security-Policy',
            "default-src 'self'; script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; "
            "connect-src 'self'; object-src 'none'; base-uri 'self'; "
            "form-action 'self'; frame-ancestors 'none'")
        return response

    # Error handlers
    @app.errorhandler(403)
    def forbidden(e):
        return render_template('errors/403.html'), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template('errors/404.html'), 404

    @app.errorhandler(429)
    def too_many(e):
        return render_template('errors/429.html'), 429

    @app.errorhandler(413)
    def too_large(e):
        return 'Uploaded file is too large (maximum 2 MB).', 413

    @app.errorhandler(500)
    def server_error(e):
        db.session.rollback()
        return render_template('errors/500.html'), 500

    return app
