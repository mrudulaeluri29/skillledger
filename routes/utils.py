"""Helpers shared by the blueprints: role checks and pagination."""
from functools import wraps
from urllib.parse import urlsplit

from flask import abort, current_app, request
from flask_login import current_user

ROLE_ATTRIBUTE = {
    'student': 'student_id',
    'mentor': 'mentor_id',
    'admin': 'admin_id',
    'company': 'company_id',
}


def user_role(user=None):
    user = user or current_user
    if not getattr(user, 'is_authenticated', False):
        return None
    return user.get_id().partition('_')[0]


def role_required(role):
    """Allow only users of ``role``; everyone else gets 403.

    Use below @login_required so anonymous users are sent to the login page.
    """
    if role not in ROLE_ATTRIBUTE:
        raise ValueError(f'unknown role {role!r}')

    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if user_role() != role:
                abort(403)
            return f(*args, **kwargs)
        return wrapper
    return decorator


class Page:
    """Offset pagination without a COUNT(*): fetch one extra row to know
    whether a next page exists."""

    def __init__(self, number, size):
        self.number = number
        self.size = size
        self.has_next = False

    @property
    def offset(self):
        return (self.number - 1) * self.size

    @property
    def fetch(self):
        return self.size + 1

    @property
    def has_prev(self):
        return self.number > 1

    def trim(self, rows):
        rows = list(rows)
        self.has_next = len(rows) > self.size
        return rows[:self.size]


def get_page(size=None):
    try:
        number = max(1, int(request.args.get('page', 1)))
    except ValueError:
        number = 1
    return Page(number, size or current_app.config.get('PAGE_SIZE', 20))


def is_safe_redirect(target):
    """Only allow relative redirects to this site (prevents open redirects)."""
    if not target:
        return False
    parts = urlsplit(target)
    return not parts.scheme and not parts.netloc and target.startswith('/') and not target.startswith('//')
