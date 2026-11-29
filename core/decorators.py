from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from .roles import has_role


def role_required(*role_names):
    """Deny by default (SR-07): the view runs only for logged-in users holding one of these roles."""
    def decorator(view):
        @login_required
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not has_role(request.user, *role_names):
                raise PermissionDenied
            return view(request, *args, **kwargs)
        return wrapped
    return decorator
