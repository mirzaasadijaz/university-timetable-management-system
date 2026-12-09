"""Failed-login and request counters used for rate limiting.

Kept in the database (not process memory) so limits hold across several
Gunicorn workers and restarts.
"""
from datetime import datetime, timezone

from app import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class LoginThrottle(db.Model):
    __tablename__ = 'login_throttle'
    id            = db.Column(db.Integer, primary_key=True)
    # e.g. 'login-user:alice', 'login-ip:203.0.113.5', 'reset-ip:203.0.113.5'
    key           = db.Column(db.String(200), unique=True, nullable=False)
    count         = db.Column(db.Integer, nullable=False, default=0)
    window_start  = db.Column(db.DateTime, nullable=False, default=utcnow)
    locked_until  = db.Column(db.DateTime, nullable=True)

    def __repr__(self):
        return f'<LoginThrottle {self.key} count={self.count}>'
