from flask import current_app

# Roles each role may create and manage. Admins cannot touch super admins or
# other admins, which prevents taking over a higher-privileged account.
ROLE_HIERARCHY = {
    'super_admin': ['super_admin', 'admin', 'manager', 'teacher'],
    'admin':       ['manager', 'teacher'],
    'manager':     [],
    'teacher':     [],
}


def get_creatable_roles(current_role):
    """Return list of roles a given role is allowed to create."""
    return ROLE_HIERARCHY.get(current_role, [])


def can_manage_user(actor, target):
    """True if ``actor`` may edit, activate or deactivate ``target``."""
    if actor is None or target is None:
        return False
    if actor.role == 'super_admin':
        return True
    return target.id != actor.id and target.role in get_creatable_roles(actor.role)


def paginate_query(query, page, per_page=None):
    """Helper wrapper around SQLAlchemy paginate."""
    per_page = per_page or current_app.config['ITEMS_PER_PAGE']
    return query.paginate(page=page, per_page=per_page, error_out=False)
