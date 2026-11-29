from axes.signals import user_locked_out
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver
from django.utils import timezone

from .services import client_ip, log_event


@receiver(user_logged_in)
def on_login(sender, request, user, **kwargs):
    # Keep the previous login for the "last login" display on the dashboard.
    user.previous_login_at = user.last_login
    user.previous_login_ip = user.last_login_ip
    user.last_login_ip = client_ip(request)
    user.last_login = timezone.now()
    user.save(update_fields=["previous_login_at", "previous_login_ip", "last_login_ip", "last_login"])
    request.session["auth_started_at"] = int(timezone.now().timestamp())
    log_event(request, "login_password_ok", actor=user)


@receiver(user_login_failed)
def on_login_failed(sender, credentials, request=None, **kwargs):
    log_event(request, "login_failed", outcome="failure", username=credentials.get("username", "")[:150])


@receiver(user_logged_out)
def on_logout(sender, request, user, **kwargs):
    if user is not None:
        log_event(request, "logout", actor=user)


@receiver(user_locked_out)
def on_locked_out(sender, request, username=None, ip_address=None, **kwargs):
    log_event(request, "account_locked_out", outcome="denied", username=(username or "")[:150])
