"""Load fictional demo data into a fresh development database.

    python seed.py                   # demo data, clean schedule
    python seed.py --with-conflicts  # plus two conflicting draft entries
    python seed.py --reset           # wipe the development database first

The script refuses to run with APP_CONFIG=production and never writes into a
database that already contains data (unless --reset is given). To create a
real administrator instead, use:  flask create-admin
"""
import sys

from app import create_app

if __name__ == '__main__':
    app = create_app()
    with app.app_context():
        from app.cli import run_seed
        import click
        try:
            run_seed(with_conflicts='--with-conflicts' in sys.argv, reset='--reset' in sys.argv)
        except click.ClickException as exc:
            print(f'Error: {exc.message}', file=sys.stderr)
            sys.exit(1)
