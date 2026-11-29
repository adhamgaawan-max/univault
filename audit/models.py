import hashlib
import hmac
import json

from django.conf import settings
from django.db import connection, models, transaction
from django.utils import timezone

GENESIS = "0" * 64
AUDIT_LOCK_ID = 727001   # any fixed number; identifies the audit log's advisory lock in PostgreSQL


class AuditEvent(models.Model):
    """Append-only, hash-chained audit log (SR-16).

    Each row stores the previous row's hash and an HMAC-SHA256 of its own contents, keyed with
    AUDIT_HMAC_KEY from the environment file. Editing or deleting an earlier row breaks the chain,
    which verify_chain() detects, and because the key is not in the database, someone with database
    access alone cannot recompute valid hashes. On the server, the app's database role can only
    INSERT and SELECT on this table.
    """
    timestamp = models.DateTimeField(default=timezone.now)
    # PROTECT: deleting a user must never rewrite audit rows (accounts are deactivated instead).
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)
    actor_label = models.CharField(max_length=150, blank=True)   # kept even if the account is renamed
    actor_ip = models.GenericIPAddressField(null=True, blank=True)
    action = models.CharField(max_length=60)
    object_type = models.CharField(max_length=60, blank=True)
    object_id = models.CharField(max_length=64, blank=True)
    outcome = models.CharField(max_length=20, default="success")   # success / denied / failure
    details = models.JSONField(default=dict, blank=True)
    prev_hash = models.CharField(max_length=64)
    row_hash = models.CharField(max_length=64)

    class Meta:
        ordering = ["-id"]

    def compute_hash(self):
        payload = json.dumps({
            "timestamp": self.timestamp.isoformat(), "actor": self.actor_label, "ip": self.actor_ip,
            "action": self.action, "object_type": self.object_type, "object_id": self.object_id,
            "outcome": self.outcome, "details": self.details, "prev": self.prev_hash,
        }, sort_keys=True, default=str)
        return hmac.new(settings.AUDIT_HMAC_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise PermissionError("Audit events cannot be changed.")
        with transaction.atomic():
            # Serialise writers so two events never take the same previous hash. An advisory lock
            # needs no UPDATE right (unlike SELECT ... FOR UPDATE), so the app role stays insert-only.
            if connection.vendor == "postgresql":
                with connection.cursor() as cur:
                    cur.execute("SELECT pg_advisory_xact_lock(%s)", [AUDIT_LOCK_ID])
            last = AuditEvent.objects.order_by("-id").only("row_hash").first()
            self.prev_hash = last.row_hash if last else GENESIS
            self.row_hash = self.compute_hash()
            super().save(*args, force_insert=True, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Audit events cannot be deleted.")


def verify_chain():
    """Returns (True, count) if the chain is intact, otherwise (False, id of the first broken row)."""
    expected_prev = GENESIS
    count = 0
    for event in AuditEvent.objects.order_by("id").iterator():
        if event.prev_hash != expected_prev or not hmac.compare_digest(event.compute_hash(), event.row_hash):
            return False, event.id
        expected_prev = event.row_hash
        count += 1
    return True, count
