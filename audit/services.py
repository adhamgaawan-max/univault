import logging

from django.conf import settings

from .models import AuditEvent

logger = logging.getLogger("univault")


def client_ip(request):
    """The client's IP address, used by the audit log and by the login lockout (AXES_CLIENT_IP_CALLABLE).

    Behind Nginx every request arrives from the proxy, so the real address is taken from X-Real-IP,
    which Nginx always overwrites. That header is only trusted when TRUST_PROXY_HEADERS is set;
    without a proxy in front, a client could fake it to dodge the IP lockout.
    """
    if request is None:
        return None
    if settings.TRUST_PROXY_HEADERS and request.META.get("HTTP_X_REAL_IP"):
        return request.META["HTTP_X_REAL_IP"]
    return request.META.get("REMOTE_ADDR") or None


def log_event(request, action, obj=None, outcome="success", actor=None, **details):
    """Writes one audit event (SR-16). Never logs passwords, session IDs or secrets."""
    user = actor or (request.user if request is not None and request.user.is_authenticated else None)
    event = AuditEvent(
        actor=user,
        actor_label=(user.username if user else details.pop("username", "") or "anonymous"),
        actor_ip=client_ip(request),
        action=action,
        object_type=obj.__class__.__name__ if obj is not None else "",
        object_id=str(obj.pk) if obj is not None else "",
        outcome=outcome,
        details=details,
    )
    event.save()
    logger.info("audit %s %s %s %s", event.action, event.outcome, event.actor_label, event.object_id)
    return event
