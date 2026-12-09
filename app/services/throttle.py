"""Login lockout and request rate limiting (SRS F-AUTH01).

Two independent counters protect the login form:

* per **username**: after ``LOGIN_MAX_ATTEMPTS`` failures (default 5) within
  ``LOGIN_LOCKOUT_MINUTES`` (default 15) the username is locked for that many
  minutes, even with the right password. The counter is keyed by the name that
  was typed, whether or not such an account exists, so the response does not
  reveal which usernames are real.
* per **client IP**: ``LOGIN_IP_MAX_ATTEMPTS`` failures (default 20) in the same
  window block that address, which slows down attacks spread over many
  usernames.

The forgot-password form is limited per IP and per email address with the
same mechanism (``RESET_MAX_REQUESTS``, default 5 per window).
"""
from datetime import timedelta

from flask import current_app, request
from sqlalchemy.exc import IntegrityError

from app import db
from app.models.login_throttle import LoginThrottle, utcnow


def client_ip():
    # With TRUST_PROXY_HEADERS set, ProxyFix has already put the real client
    # address in remote_addr; otherwise X-Forwarded-For is ignored (it can be
    # forged by the client).
    return request.remote_addr or 'unknown'


def _window():
    return timedelta(minutes=current_app.config['LOGIN_LOCKOUT_MINUTES'])


def _get(key):
    return LoginThrottle.query.filter_by(key=key).first()


def locked_for(key):
    """Seconds until ``key`` is unlocked, or 0 when it is not locked."""
    row = _get(key)
    if row is None or row.locked_until is None:
        return 0
    remaining = (row.locked_until - utcnow()).total_seconds()
    return max(0, int(remaining) + 1) if remaining > 0 else 0


def hit(key, limit):
    """Record one event for ``key``. Returns True if the key is now locked."""
    now = utcnow()
    row = _get(key)
    if row is None:
        row = LoginThrottle(key=key, count=0, window_start=now)
        db.session.add(row)
    if now - row.window_start > _window() and not (row.locked_until and row.locked_until > now):
        row.count, row.window_start, row.locked_until = 0, now, None
    row.count += 1
    if row.count >= limit:
        row.locked_until = now + _window()
    try:
        db.session.commit()
    except IntegrityError:  # another request created the row first
        db.session.rollback()
        return hit(key, limit)
    return row.locked_until is not None and row.locked_until > now


def clear(key):
    row = _get(key)
    if row is not None:
        db.session.delete(row)
        db.session.commit()


def user_key(username):
    return 'login-user:' + (username or '').strip().lower()[:150]


def ip_key(prefix='login-ip'):
    return f'{prefix}:{client_ip()}'


def prune(older_than_days=1):
    """Delete stale counters (called opportunistically)."""
    cutoff = utcnow() - timedelta(days=older_than_days)
    LoginThrottle.query.filter(
        LoginThrottle.window_start < cutoff,
        (LoginThrottle.locked_until.is_(None)) | (LoginThrottle.locked_until < utcnow()),
    ).delete(synchronize_session=False)
    db.session.commit()
