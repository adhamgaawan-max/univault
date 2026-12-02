import logging

from django.conf import settings

from .models import AuditEvent

logger = logging.getLogger("univault")


def client_ip(request):
    """Client IP for the audit log and lockout. Behind Nginx it comes from X-Real-IP (only if TRUST_PROXY_HEADERS is on)."""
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
