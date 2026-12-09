from functools import wraps
from flask import abort
from flask_login import current_user


def role_required(*roles):
    """Restrict a route to one or more roles (use after @login_required).

    Usage:  @role_required('super_admin', 'admin')
    """
    def decorator(f):
        @wraps(f)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated or current_user.role not in roles:
                abort(403)
            return f(*args, **kwargs)
        return wrapped
    return decorator
