"""Flask CLI commands: ``init-db``, ``create-admin``, ``seed-demo``,
``generate-timetable`` and ``db-safeguards``."""
import getpass

import click
from flask import current_app

from app import db


def _is_production():
    return current_app.config.get('CONFIG_NAME') == 'production'


def register_cli(app):

    @app.cli.command('init-db')
    def init_db():
        """Create any missing tables (never drops or alters existing ones).

        On a brand-new database the Alembic version is also stamped, so later
        ``flask db upgrade`` runs start from the right place.
        """
        from sqlalchemy import inspect
        fresh = not inspect(db.engine).get_table_names()
        db.create_all()
        click.echo('Database tables are ready.')
        _ensure_safeguards()
        if fresh:
            _stamp_head()

    @app.cli.command('upgrade-db')
    def upgrade_db():
        """Bring any database up to date (safe to run on every start).

        * empty database: create everything through the migrations;
        * database made by ``init-db``/``create_all`` of an earlier release
          (no Alembic version recorded): detect which release made it, record
          that version, then apply the newer migrations;
        * database already under Alembic: apply pending migrations.
        """
        import os
        from flask_migrate import stamp, upgrade
        from sqlalchemy import inspect
        directory = os.path.join(os.path.dirname(current_app.root_path), 'migrations')
        insp = inspect(db.engine)
        tables = set(insp.get_table_names())
        if tables and 'alembic_version' not in tables:
            if 'teachers' not in tables:
                raise click.ClickException('Unrecognised database: it has tables but no '
                                           '"teachers" table. Refusing to touch it.')
            cols = {c['name']: c for c in insp.get_columns('teachers')}
            if 'max_hours_per_week' in cols:
                rev = '0003_safeguards'
            elif cols['user_id']['nullable']:
                rev = '0002_teacher_user_nullable'
            else:
                rev = '0001_baseline'
            click.echo(f'Existing database without migration history: recording it as {rev}.')
            stamp(directory=directory, revision=rev)
        upgrade(directory=directory)
        click.echo('Database is up to date.')

    @app.cli.command('db-safeguards')
    @click.option('--check', 'check_only', is_flag=True,
                  help='Only report the status and any clashing published entries.')
    def db_safeguards(check_only):
        """Install (or check) the database-level conflict safeguards."""
        from app.models import constraints
        with db.engine.connect() as conn:
            dialect = conn.dialect.name
            present = constraints.installed(conn)
            clashes = constraints.published_conflicts(conn)
        expected = {'sqlite': 6, 'postgresql': 5}.get(dialect)
        click.echo(f'Database: {dialect}. Safeguard objects present: {len(present)}'
                   + (f' of {expected}.' if expected else ' (not supported on this database).'))
        if clashes:
            click.echo(f'{len(clashes)} pair(s) of published entries clash: '
                       + ', '.join(f'#{a}/#{b}' for a, b in clashes[:20]))
        if check_only or not expected:
            return
        _ensure_safeguards()

    @app.cli.command('generate-timetable')
    @click.option('--section', 'sections', type=int, multiple=True,
                  help='Section id to generate for (repeatable). Default: all sections.')
    @click.option('--replace-drafts', is_flag=True,
                  help='Discard and re-plan existing draft entries of those sections.')
    @click.option('--seed', type=int, default=0, show_default=True,
                  help='Variation number (different seeds give different arrangements).')
    @click.option('--apply', 'apply_', is_flag=True,
                  help='Save the plan as draft entries (default is a dry run).')
    def generate_timetable(sections, replace_drafts, seed, apply_):
        """Plan missing classes automatically (dry run unless --apply)."""
        from app.services.timetable_generator import TimetableGenerator
        plan = TimetableGenerator(section_ids=list(sections) or None,
                                  replace_drafts=replace_drafts, seed=seed).generate()
        for note in plan.notes:
            click.echo(f'Note: {note}')
        for p in plan.placements:
            click.echo(f'  + {p.course.code:<8} {p.section.label:<40} {p.slot.display:<26} '
                       f'{p.room.room_number:<8} {p.teacher.full_name}')
        for s in plan.shortfalls:
            click.echo(f'  ! {s.course.code} for {s.section.label}: {s.missing_minutes} min/week '
                       f'missing. {s.reason}')
        click.echo(f'{len(plan.placements)} new entries planned; {len(plan.shortfalls)} course(s) '
                   f'not fully placed; {plan.satisfied_already} of {plan.requirements} already complete.')
        if not apply_:
            click.echo('Dry run: nothing saved. Re-run with --apply to save as drafts.')
            return
        created, problems = TimetableGenerator.apply(plan)
        if problems:
            raise click.ClickException('Nothing saved: ' + ' '.join(problems[:5]))
        click.echo(f'Saved {len(created)} draft entries.')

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


def _ensure_safeguards():
    from app.models import constraints
    with db.engine.begin() as conn:
        if conn.dialect.name not in ('sqlite', 'postgresql'):
            click.echo('Database-level conflict safeguards are not available for '
                       f'{conn.dialect.name}; the application checks still apply.')
            return
        clashes = constraints.published_conflicts(conn)
        if clashes:
            click.echo(f'WARNING: {len(clashes)} pair(s) of published entries clash, so the '
                       f'database conflict safeguards were not installed. Fix them, then run '
                       f'"flask db-safeguards".')
            return
        constraints.install(conn)
    click.echo('Database conflict safeguards are installed.')


def _stamp_head():
    """Mark a database created by create_all() as up to date for Alembic."""
    import os
    from flask_migrate import stamp
    directory = os.path.join(os.path.dirname(current_app.root_path), 'migrations')
    if os.path.isdir(directory):
        stamp(directory=directory)
        click.echo('Migration version recorded (flask db upgrade will start from here).')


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
