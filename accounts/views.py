import base64
from io import BytesIO

import qrcode
import qrcode.image.svg
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group
from django.contrib.auth.views import LoginView, PasswordChangeView
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from django_otp import login as otp_login

from audit.services import log_event
from core import roles as r
from core.decorators import role_required
from learning.models import Assignment, Enrolment, Extension, Module

from .forms import ConsentForm, NewAccountForm, OTPTokenForm, RoleAssignForm, StaffAccountForm, UserSearchForm
from .models import Consent, EncryptedTOTPDevice, User, UserRole
from .services import check_reset_allowed, is_privileged_account, make_temporary_password, perform_reset


def get_or_404(model, pk, **filters):
    """Like get_object_or_404, but a malformed ID gives a 404 instead of a server error."""
    try:
        return get_object_or_404(model, pk=pk, **filters)
    except (ValidationError, ValueError):
        raise Http404


# ---------- Login, 2FA, logout, password, consent ----------
class UniVaultLoginView(LoginView):
    template_name = "accounts/login.html"
    redirect_authenticated_user = True


@login_required
@never_cache
def otp_setup(request):
    """First login: link an authenticator app by scanning a QR code (SR-02)."""
    if EncryptedTOTPDevice.objects.filter(user=request.user, confirmed=True).exists():
        return redirect("accounts:otp_verify")
    device = EncryptedTOTPDevice.objects.filter(user=request.user, confirmed=False).first()
    if device is None:
        device = EncryptedTOTPDevice.objects.create(user=request.user, name="Authenticator app", confirmed=False)
    form = OTPTokenForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if device.verify_token(form.cleaned_data["token"]):
            device.confirmed = True
            device.save()
            otp_login(request, device)
            log_event(request, "2fa_enrolled", device)
            messages.success(request, "Two-factor authentication is set up.")
            return redirect(settings.LOGIN_REDIRECT_URL)
        log_event(request, "2fa_enrol_failed", device, outcome="failure")
        form.add_error("token", "That code did not match. Check your phone's time and try again.")
    secret_b32 = base64.b32encode(device.bin_key).decode()
    uri = (f"otpauth://totp/UniVault:{request.user.username}?secret={secret_b32}"
           f"&issuer=UniVault&digits={device.DIGITS}&period={device.STEP}")
    svg = BytesIO()
    qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathImage).save(svg)
    qr_data_uri = "data:image/svg+xml;base64," + base64.b64encode(svg.getvalue()).decode()
    return render(request, "accounts/otp_setup.html", {"form": form, "qr": qr_data_uri, "secret": secret_b32})


@login_required
def otp_verify(request):
    """Every login: enter the 6-digit code from the authenticator app (SR-02)."""
    if request.user.is_verified():
        return redirect(settings.LOGIN_REDIRECT_URL)
    device = EncryptedTOTPDevice.objects.filter(user=request.user, confirmed=True).first()
    if device is None:
        return redirect("accounts:otp_setup")
    form = OTPTokenForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        allowed, _ = device.verify_is_allowed()
        if allowed and device.verify_token(form.cleaned_data["token"]):
            otp_login(request, device)
            log_event(request, "login_2fa_ok", device)
            # Only follow "next" if it points back into UniVault (prevents open redirects to phishing sites).
            target = request.GET.get("next", "")
            if not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()},
                                                   require_https=request.is_secure()):
                target = settings.LOGIN_REDIRECT_URL
            return redirect(target)
        log_event(request, "login_2fa_failed", device, outcome="failure")
        form.add_error("token", "Invalid code. Repeated wrong codes slow down further attempts.")
    return render(request, "accounts/otp_verify.html", {"form": form})


@require_POST
def logout_view(request):
    logout(request)   # the session is deleted on the server, not just in the browser
    messages.info(request, "You have been logged out.")
    return redirect("accounts:login")


class ForcedPasswordChangeView(PasswordChangeView):
    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("core:home")

    def form_valid(self, form):
        response = super().form_valid(form)
        self.request.user.must_change_password = False
        self.request.user.save(update_fields=["must_change_password"])
        update_session_auth_hash(self.request, self.request.user)
        log_event(self.request, "password_changed")
        messages.success(self.request, "Your password has been changed.")
        return response


@login_required
def consent(request):
    form = ConsentForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        for purpose in ("acceptable_use_policy", "privacy_notice"):
            Consent.objects.create(user=request.user, purpose=purpose, policy_version=settings.POLICY_VERSION)
        log_event(request, "policies_accepted", version=settings.POLICY_VERSION)
        return redirect(settings.LOGIN_REDIRECT_URL)
    return render(request, "accounts/consent.html", {"form": form})


# ---------- Registry Staff: student accounts, enrolment, resets, extensions ----------
def _find_user(request):
    form = UserSearchForm(request.GET or None)
    results = []
    if form.is_valid():
        q = form.cleaned_data["q"]
        results = User.objects.filter(username__iexact=q) | User.objects.filter(university_id__iexact=q)
    return form, results


@role_required(r.REGISTRY)
def registry_home(request):
    form, results = _find_user(request)
    return render(request, "accounts/registry_home.html", {"form": form, "results": results})


@role_required(r.REGISTRY)
@never_cache
def create_student(request):
    form = NewAccountForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        temp = make_temporary_password()
        with transaction.atomic():
            user = form.save(commit=False)
            user.set_password(temp)
            user.must_change_password = True
            user.save()
            UserRole.objects.create(user=user, role=Group.objects.get(name=r.STUDENT), granted_by=request.user)
        log_event(request, "student_account_created", user)
        return render(request, "accounts/temp_password.html", {"target": user, "temp": temp})
    return render(request, "accounts/form_page.html", {"form": form, "title": "Create a student account"})


@role_required(r.REGISTRY)
def registry_user(request, user_id):
    target = get_or_404(User, user_id)
    modules = Module.objects.exclude(enrolments__student=target)
    assignments = Assignment.objects.filter(module__enrolments__student=target)
    return render(request, "accounts/registry_user.html",
                  {"target": target, "modules": modules, "assignments": assignments,
                   "privileged": is_privileged_account(target),
                   "enrolments": target.enrolments.select_related("module")})


@role_required(r.REGISTRY)
@require_POST
@never_cache
def registry_action(request, user_id, action):
    """Unlock, reset a password or reset 2FA, after an ID-card check (SR-22).

    Registry cannot touch privileged accounts (those go to the Security & Compliance Officer),
    and one person cannot reset both login factors of the same account (two-person rule).
    """
    target = get_or_404(User, user_id)
    if action not in ("unlock", "reset_password", "reset_2fa"):
        raise Http404
    if not request.POST.get("id_checked"):
        messages.error(request, "Confirm that you have checked the user's university ID card first.")
        return redirect("accounts:registry_user", user_id=target.pk)
    if action != "unlock" and is_privileged_account(target):
        log_event(request, "reset_refused_privileged", target, outcome="denied", attempted=action)
        messages.error(request, "This is a privileged account. Its login must be reset by the Security & Compliance Officer.")
        return redirect("accounts:registry_user", user_id=target.pk)
    problem = check_reset_allowed(request, target, action)
    if problem:
        log_event(request, "reset_refused", target, outcome="denied", attempted=action)
        messages.error(request, problem)
        return redirect("accounts:registry_user", user_id=target.pk)
    temp = perform_reset(request, target, action)
    if temp:
        return render(request, "accounts/temp_password.html", {"target": target, "temp": temp})
    messages.success(request, "Done.")
    return redirect("accounts:registry_user", user_id=target.pk)


@role_required(r.REGISTRY)
@require_POST
def enrol(request, user_id):
    target = get_or_404(User, user_id)
    module = get_or_404(Module, request.POST.get("module"))
    if not r.has_role(target, r.STUDENT):
        messages.error(request, "Only students can be enrolled on modules.")
    else:
        enrolment, created = Enrolment.objects.get_or_create(student=target, module=module)
        if created:
            log_event(request, "student_enrolled", enrolment, module=module.code)
        messages.success(request, f"{target.username} is enrolled on {module.code}.")
    return redirect("accounts:registry_user", user_id=target.pk)


@role_required(r.REGISTRY)
@require_POST
def grant_extension(request, user_id):
    target = get_or_404(User, user_id)
    assignment = get_or_404(Assignment, request.POST.get("assignment"), module__enrolments__student=target)
    new_due = parse_datetime(request.POST.get("new_due_at", ""))
    reason = request.POST.get("reason", "").strip()[:255]
    if new_due is None or not reason:
        messages.error(request, "Enter a new deadline and a reason.")
    else:
        if timezone.is_naive(new_due):
            new_due = timezone.make_aware(new_due)
        ext = Extension.objects.create(assignment=assignment, student=target, new_due_at=new_due,
                                       reason=reason, granted_by=request.user)
        log_event(request, "extension_granted", ext, assignment=assignment.title)
        messages.success(request, "Extension granted.")
    return redirect("accounts:registry_user", user_id=target.pk)


# ---------- System Administrator: staff accounts and roles (no access to grades) ----------
@role_required(r.SYSADMIN)
def sysadmin_home(request):
    form, results = _find_user(request)
    return render(request, "accounts/sysadmin_home.html", {"form": form, "results": results})


def _role_message(request, role):
    if role.needs_approval:
        messages.info(request, f"{role.role.name} is a privileged role. It becomes active once a "
                               "Security & Compliance Officer approves it.")


@role_required(r.SYSADMIN)
@never_cache
def create_staff(request):
    form = StaffAccountForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        temp = make_temporary_password()
        with transaction.atomic():
            user = form.save(commit=False)
            user.set_password(temp)
            user.must_change_password = True
            user.save()
            role = UserRole.objects.create(user=user, role=form.cleaned_data["role"],
                                           scope_type=form.cleaned_data["scope_type"],
                                           scope_id=form.cleaned_data["scope_id"], granted_by=request.user)
        log_event(request, "staff_account_created", user, role=role.role.name)
        log_event(request, "role_assigned", user, role=role.role.name, scope=role.scope_type,
                  privileged=role.needs_approval, pending=role.needs_approval)
        _role_message(request, role)
        return render(request, "accounts/temp_password.html", {"target": user, "temp": temp})
    return render(request, "accounts/form_page.html", {"form": form, "title": "Create a staff account"})


@role_required(r.SYSADMIN)
def manage_roles(request, user_id):
    target = get_or_404(User, user_id)
    if target == request.user:   # nobody can change their own roles (stops self-escalation)
        log_event(request, "self_role_change_refused", target, outcome="denied")
        messages.error(request, "You cannot change your own roles. Ask another System Administrator.")
        return redirect("accounts:sysadmin_home")
    form = RoleAssignForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        role = UserRole.objects.create(user=target, granted_by=request.user, **form.cleaned_data)
        log_event(request, "role_assigned", target, role=role.role.name, scope=role.scope_type,
                  privileged=role.needs_approval, pending=role.needs_approval)
        _role_message(request, role)
        return redirect("accounts:manage_roles", user_id=target.pk)
    return render(request, "accounts/manage_roles.html",
                  {"target": target, "form": form, "roles": target.roles.select_related("role")})


@role_required(r.SYSADMIN)
@require_POST
def remove_role(request, user_id, role_id):
    role = get_or_404(UserRole, role_id, user_id=user_id)
    if role.user == request.user:
        raise Http404
    log_event(request, "role_removed", role.user, role=role.role.name)
    role.delete()
    return redirect("accounts:manage_roles", user_id=user_id)


@role_required(r.SYSADMIN)
@require_POST
def set_active(request, user_id):
    target = get_or_404(User, user_id)
    if target == request.user:
        messages.error(request, "You cannot deactivate your own account.")
    else:
        target.is_active = request.POST.get("active") == "1"
        target.save(update_fields=["is_active"])
        log_event(request, "account_activated" if target.is_active else "account_deactivated", target)
    return redirect("accounts:manage_roles", user_id=target.pk)
