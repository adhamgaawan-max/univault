"""Account recovery actions shared by Registry Staff and the Security & Compliance Officer (SR-22)."""
import secrets
import string
from datetime import timedelta

from axes.utils import reset as axes_reset
from django.contrib.sessions.models import Session
from django.utils import timezone

from audit.models import AuditEvent
from audit.services import log_event
from core import roles as r

from .models import EncryptedTOTPDevice

RESET_ACTIONS = {"reset_password": "password_reset", "reset_2fa": "2fa_reset"}


def make_temporary_password():
    """A random one-time password. Shown once on screen, never emailed or stored in plain text."""
    alphabet = string.ascii_letters + string.digits
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(16))
        if any(c.isdigit() for c in pw) and any(c.isupper() for c in pw) and any(c.islower() for c in pw):
            return pw


def is_privileged_account(user):
    """True if the user holds (or has requested) a privileged role. Such accounts are reset by Security."""
    return user.roles.filter(role__name__in=r.PRIVILEGED_ROLES).exists()


def end_sessions(user):
    """Logs the user out everywhere, so a reset also cuts off anyone already using the account."""
    for session in Session.objects.filter(expire_date__gt=timezone.now()):
        if session.get_decoded().get("_auth_user_id") == str(user.pk):
            session.delete()


def check_reset_allowed(request, target, action):
    """Returns an error message, or None if the reset may go ahead.

    - Nobody resets their own account this way.
    - One person may not reset both the password and the 2FA of the same account within 24 hours:
      doing both would let a single staff member take the account over, so a second person must do the other.
    """
    if target == request.user:
        return "You cannot reset your own account."
    other = {"reset_password": "2fa_reset", "reset_2fa": "password_reset"}.get(action)
    if other and AuditEvent.objects.filter(action=other, actor=request.user, object_id=str(target.pk),
                                           timestamp__gte=timezone.now() - timedelta(hours=24)).exists():
        return ("You already reset this account's other login factor in the last 24 hours. "
                "A different staff member must do this reset.")
    return None


def perform_reset(request, target, action):
    """Runs one recovery action. Returns the temporary password for a password reset, otherwise None."""
    if action == "unlock":
        axes_reset(username=target.username)   # clears the failed-login lockout only, never a deactivation
        log_event(request, "account_unlocked", target)
        return None
    if action == "reset_password":
        temp = make_temporary_password()
        target.set_password(temp)
        target.must_change_password = True
        target.save(update_fields=["password", "must_change_password"])
        end_sessions(target)
        log_event(request, "password_reset", target)
        return temp
    if action == "reset_2fa":
        EncryptedTOTPDevice.objects.filter(user=target).delete()
        end_sessions(target)
        log_event(request, "2fa_reset", target)
        return None
    raise ValueError(action)
