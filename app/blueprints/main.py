from flask import Blueprint, jsonify, render_template
from sqlalchemy import text

from app import db

main_bp = Blueprint('main', __name__)

@main_bp.route('/')
def index():
    return render_template('index.html')


@main_bp.route('/healthz')
def healthz():
    """Health check for load balancers and hosting platforms (no login needed)."""
    try:
        db.session.execute(text('SELECT 1'))
    except Exception:  # noqa: BLE001
        db.session.rollback()
        return jsonify(status='error', database='unreachable'), 503
    return jsonify(status='ok')
