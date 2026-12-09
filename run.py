"""Development entry point: ``python run.py`` or ``flask run``.

For production use a WSGI server with ``wsgi:app`` (see README).
"""
import os

from app import create_app

app = create_app()

if __name__ == '__main__':
    app.run(debug=app.config['DEBUG'],
            host=os.environ.get('FLASK_RUN_HOST', '127.0.0.1'),
            port=int(os.environ.get('FLASK_RUN_PORT', 5000)))
