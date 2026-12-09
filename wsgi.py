"""Production WSGI entry point, e.g. ``gunicorn wsgi:app``.

Always uses the production configuration, which requires SECRET_KEY and
DATABASE_URL to be set and disables debug mode.
"""
from app import create_app

app = create_app('production')
