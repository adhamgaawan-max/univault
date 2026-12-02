import time

from django.conf import settings
from django.contrib.auth import logout
from django.contrib import messages
from django.shortcuts import redirect
from django.urls import reverse

# pages allowed before 2FA, consent or a forced password change
OPEN_PREFIXES = ("/static/", "/catalogue/", "/policies/", "/accounts/login/", "/accounts/logout/")


class AbsoluteSessionTimeoutMiddleware:
    """SR-05: log the user out after 8 hours in total. The 30-minute idle timeout is SESSION_COOKIE_AGE."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            started = request.session.get("auth_started_at")
            now = int(time.time())
            if started is None:
                request.session["auth_started_at"] = now
            elif now - started > settings.SESSION_ABSOLUTE_TIMEOUT:
                logout(request)
                messages.info(request, "Your session has expired. Please log in again.")
                return redirect(settings.LOGIN_URL)
        return self.get_response(request)


class SecurityGateMiddleware:
    """Makes logged-in users finish 2FA (SR-02), a forced password change (SR-22) and the policy consent first."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        path = request.path
        if user.is_authenticated and not path.startswith(OPEN_PREFIXES):
            from accounts.models import EncryptedTOTPDevice

            if not user.is_verified():
                has_device = EncryptedTOTPDevice.objects.filter(user=user, confirmed=True).exists()
                target = reverse("accounts:otp_verify" if has_device else "accounts:otp_setup")
                if path != target:
                    return redirect(target)
            elif user.must_change_password:
                target = reverse("accounts:password_change")
                if path != target:
                    return redirect(target)
            elif not user.consents.filter(policy_version=settings.POLICY_VERSION).exists():
                target = reverse("accounts:consent")
                if path != target:
                    return redirect(target)
        return self.get_response(request)
