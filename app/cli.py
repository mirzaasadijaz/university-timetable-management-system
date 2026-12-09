"""Flask CLI commands: ``flask init-db``, ``flask create-admin``, ``flask seed-demo``."""
import getpass

import click
from flask import current_app

from app import db


def _is_production():
    return current_app.config.get('CONFIG_NAME') == 'production'


def register_cli(app):

    @app.cli.command('init-db')
    def init_db():
        """Create any missing tables (never drops or alters existing ones)."""
        db.create_all()
        click.echo('Database tables are ready.')

    @app.cli.command('create-admin')
    @click.option('--username', prompt=True)
    @click.option('--email', prompt=True)
    def create_admin(username, email):
        """Create a super admin account. The password is asked for interactively."""
        from app.models.user import User
        db.create_all()
        if User.query.filter((User.username == username) | (User.email == email)).first():
            raise click.ClickException('A user with that username or email already exists.')
        password = getpass.getpass('Password (min 12 characters): ')
        if len(password) < 12:
            raise click.ClickException('Password must be at least 12 characters.')
        if password != getpass.getpass('Repeat password: '):
            raise click.ClickException('Passwords do not match.')
        u = User(username=username, email=email.lower(), role='super_admin')
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        click.echo(f'Super admin "{username}" created.')

    @app.cli.command('seed-demo')
    @click.option('--with-conflicts', is_flag=True,
                  help='Also add two deliberately conflicting draft entries.')
    @click.option('--reset', is_flag=True,
                  help='Drop and recreate all tables first (development only).')
    def seed_demo_cmd(with_conflicts, reset):
        """Load fictional demo data into an empty, non-production database."""
        run_seed(with_conflicts=with_conflicts, reset=reset)


def run_seed(with_conflicts=False, reset=False):
    from app.demo_data import database_is_empty, seed_demo, DEFAULT_DEMO_PASSWORD
    import os

    if _is_production():
        raise click.ClickException('Refusing to load demo data with the production configuration.')
    if reset:
        click.echo(f'Dropping and recreating all tables in {db.engine.url.render_as_string(hide_password=True)}')
        db.drop_all()
    db.create_all()
    if not database_is_empty():
        raise click.ClickException(
            'The database already contains data; demo data was NOT loaded. '
            'Point DATABASE_URL at a new database, or re-run with --reset on a '
            'development database you are happy to wipe.')
    counts = seed_demo(with_conflicts=with_conflicts)
    click.echo('Demo data loaded: ' + ', '.join(f'{v} {k}' for k, v in counts.items()))
    pw_note = 'the DEMO_PASSWORD you set' if os.environ.get('DEMO_PASSWORD') else DEFAULT_DEMO_PASSWORD
    click.echo('Demo accounts (password: ' + pw_note + '): '
               'demo_superadmin, demo_admin, demo_manager, demo_teacher')
