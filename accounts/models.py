import time
import uuid
from binascii import unhexlify

from django.conf import settings
from django.contrib.auth.models import AbstractUser, Group
from django.db import models
from django.utils import timezone
from django_otp.models import Device, ThrottlingMixin
from django_otp.oath import TOTP
from django_otp.util import random_hex

from .fields import EncryptedTextField


class User(AbstractUser):
    # SR-07: random record IDs (UUIDs) so IDs in URLs cannot be guessed
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    university_id = models.CharField(max_length=20, unique=True)
    email = models.EmailField(unique=True)
    must_change_password = models.BooleanField(default=False)   # SR-22: forced change after a reset
    previous_login_at = models.DateTimeField(null=True, blank=True)  # last-login display for users
    previous_login_ip = models.GenericIPAddressField(null=True, blank=True)
    last_login_ip = models.GenericIPAddressField(null=True, blank=True)

    def __str__(self):
        return f"{self.get_full_name() or self.username} ({self.university_id})"


class Profile(models.Model):
    """Sensitive personal data, kept apart from login data and encrypted (SR-14)."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True)
    phone = EncryptedTextField(blank=True)
    date_of_birth = EncryptedTextField(blank=True)
    address = EncryptedTextField(blank=True)
    emergency_contact = EncryptedTextField(blank=True)


class UserRole(models.Model):
    """A scoped role assignment: which role a user holds and over which part of the university."""
    SCOPE_CHOICES = [
        ("university", "Whole university"),
        ("faculty", "Faculty"),
        ("department", "Department"),
        ("programme", "Programme"),
        ("module", "Module"),
        ("advisee", "Advisee (student)"),
    ]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="roles")
    role = models.ForeignKey(Group, on_delete=models.PROTECT)
    scope_type = models.CharField(max_length=20, choices=SCOPE_CHOICES, default="university")
    scope_id = models.UUIDField(null=True, blank=True)
    granted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.PROTECT, related_name="+")
    granted_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(null=True, blank=True)   # time-limited roles (e.g. external examiners)
    # Privileged roles only take effect once a Security & Compliance Officer approves them (two-person rule).
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.PROTECT, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)

    @property
    def needs_approval(self):
        from core.roles import PRIVILEGED_ROLES
        return self.role.name in PRIVILEGED_ROLES

    def is_active(self):
        if self.needs_approval and self.approved_at is None:
            return False
        return self.expires_at is None or self.expires_at > timezone.now()

    def __str__(self):
        return f"{self.user} - {self.role.name} ({self.scope_type})"


class Consent(models.Model):
    """Acceptance of the privacy notice and acceptable use policy (GDPR evidence)."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="consents")
    purpose = models.CharField(max_length=50)
    policy_version = models.CharField(max_length=20)
    granted_at = models.DateTimeField(auto_now_add=True)


class EncryptedTOTPDevice(ThrottlingMixin, Device):
    """Authenticator-app (TOTP, RFC 6238) device whose secret is encrypted in the database (SR-02, SR-14)."""
    key = EncryptedTextField(default=random_hex)   # 20-byte secret as hex, stored encrypted
    last_t = models.BigIntegerField(default=-1)    # stops the same code being used twice

    STEP = 30
    DIGITS = 6
    TOLERANCE = 1

    def get_throttle_factor(self):
        return 1

    @property
    def bin_key(self):
        return unhexlify(self.key.encode())

    def verify_token(self, token):
        verify_allowed, _ = self.verify_is_allowed()
        if not verify_allowed:
            return False
        try:
            token = int(token)
        except (TypeError, ValueError):
            self.throttle_increment()
            return False
        totp = TOTP(self.bin_key, self.STEP, 0, self.DIGITS, 0)
        totp.time = time.time()
        for offset in range(-self.TOLERANCE, self.TOLERANCE + 1):
            totp.drift = offset
            t = totp.t()
            if t > self.last_t and totp.token() == token:
                # Claim this time step atomically, so two requests with the same code cannot both succeed.
                claimed = EncryptedTOTPDevice.objects.filter(pk=self.pk, last_t__lt=t).update(last_t=t)
                if not claimed:
                    self.throttle_increment()
                    return False
                self.last_t = t
                self.throttle_reset()
                return True
        self.throttle_increment()
        return False
