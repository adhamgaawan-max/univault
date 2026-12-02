import json
from datetime import timedelta

from django.contrib import messages
from django.db.models import Count
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from accounts.models import User, UserRole
from accounts.services import check_reset_allowed, end_sessions, is_privileged_account, perform_reset
from accounts.views import get_or_404
from core import roles as r
from core.decorators import role_required

from .models import AuditEvent, verify_chain
from .services import log_event

FAILED = ["login_failed", "login_2fa_failed"]
SUSPICIOUS_IP_THRESHOLD = 20   # failed logins from one IP within an hour


@role_required(r.SECURITY)
def dashboard(request):
    now = timezone.now()
    day, hour = now - timedelta(hours=24), now - timedelta(hours=1)
    flagged_ips = (AuditEvent.objects.filter(action__in=FAILED, timestamp__gte=hour)
                   .values("actor_ip").annotate(n=Count("id")).filter(n__gte=SUSPICIOUS_IP_THRESHOLD))
    context = {
        "failed_24h": AuditEvent.objects.filter(action__in=FAILED, timestamp__gte=day).count(),
        "lockouts_24h": AuditEvent.objects.filter(action="account_locked_out", timestamp__gte=day).count(),
        "denied_24h": AuditEvent.objects.filter(outcome="denied", timestamp__gte=day).count(),
        "flagged_ips": flagged_ips,
        "privileged_assignments": AuditEvent.objects.filter(action__in=["role_assigned", "role_approved"],
                                                            details__privileged=True)[:20],
        "pending_count": UserRole.objects.filter(role__name__in=r.PRIVILEGED_ROLES, approved_at__isnull=True).count(),
        "recent_denials": AuditEvent.objects.filter(outcome="denied")[:20],
        "recent_failures": AuditEvent.objects.filter(action__in=FAILED)[:20],
    }
    return render(request, "audit/dashboard.html", context)


@role_required(r.SECURITY)
def event_list(request):
    events = AuditEvent.objects.all()
    action = request.GET.get("action")
    if action:
        events = events.filter(action=action)
    return render(request, "audit/event_list.html", {"events": events[:300], "action": action})


@role_required(r.SECURITY)
@require_POST
def verify(request):
    ok, info = verify_chain()
    log_event(request, "audit_chain_verified", outcome="success" if ok else "failure", intact=ok)
    if ok:
        messages.success(request, f"The audit log is intact ({info} events checked).")
    else:
        messages.error(request, f"The audit log has been tampered with: the chain breaks at event {info}.")
    return redirect("audit:dashboard")


@role_required(r.SECURITY)
@require_POST
def lock_account(request, user_id):
    target = get_or_404(User, user_id)
    if target == request.user:
        messages.error(request, "You cannot lock your own account.")
    else:
        target.is_active = False
        target.save(update_fields=["is_active"])
        end_sessions(target)
        log_event(request, "account_locked_by_security", target)
        messages.success(request, f"{target.username} is locked and logged out everywhere.")
    return redirect(f"{reverse('audit:user_lookup')}?q={target.username}")


@role_required(r.SECURITY)
@require_POST
def unlock_account(request, user_id):
    """Reverses a security lock. Registry's unlock only clears failed-login lockouts, never this."""
    target = get_or_404(User, user_id)
    if target == request.user:
        messages.error(request, "You cannot unlock your own account.")
    else:
        target.is_active = True
        target.save(update_fields=["is_active"])
        log_event(request, "account_unlocked_by_security", target)
        messages.success(request, f"{target.username} is unlocked.")
    return redirect(f"{reverse('audit:user_lookup')}?q={target.username}")


@role_required(r.SECURITY)
@require_POST
@never_cache
def privileged_reset(request, user_id, action):
    """Password or 2FA reset for privileged accounts (Registry can't reset these)."""
    target = get_or_404(User, user_id)
    if action not in ("reset_password", "reset_2fa") or not is_privileged_account(target):
        raise Http404
    if not request.POST.get("id_checked"):
        messages.error(request, "Confirm that you have checked the user's university ID card first.")
        return redirect(f"{reverse('audit:user_lookup')}?q={target.username}")
    problem = check_reset_allowed(request, target, action)
    if problem:
        log_event(request, "reset_refused", target, outcome="denied", attempted=action)
        messages.error(request, problem)
        return redirect(f"{reverse('audit:user_lookup')}?q={target.username}")
    temp = perform_reset(request, target, action)
    if temp:
        return render(request, "accounts/temp_password.html", {"target": target, "temp": temp})
    messages.success(request, "Done.")
    return redirect(f"{reverse('audit:user_lookup')}?q={target.username}")


@role_required(r.SECURITY)
def pending_roles(request):
    """SR-24: privileged roles waiting for a second person's approval."""
    pending = (UserRole.objects.filter(role__name__in=r.PRIVILEGED_ROLES, approved_at__isnull=True)
               .select_related("user", "role", "granted_by").order_by("granted_at"))
    return render(request, "audit/pending_roles.html", {"pending": pending})


@role_required(r.SECURITY)
@require_POST
def decide_role(request, role_id):
    role = get_or_404(UserRole, role_id, approved_at__isnull=True)
    if request.user in (role.user, role.granted_by):   # SR-24: can't approve your own role or one you requested
        log_event(request, "role_approval_refused", role.user, outcome="denied", role=role.role.name)
        messages.error(request, "You cannot approve a role for yourself or one that you requested.")
        return redirect("audit:pending_roles")
    if request.POST.get("decision") == "approve":
        role.approved_by, role.approved_at = request.user, timezone.now()
        role.save(update_fields=["approved_by", "approved_at"])
        log_event(request, "role_approved", role.user, role=role.role.name, scope=role.scope_type, privileged=True)
        messages.success(request, f"{role.role.name} approved for {role.user.username}.")
    else:
        log_event(request, "role_rejected", role.user, role=role.role.name)
        role.delete()
        messages.info(request, "Role request rejected.")
    return redirect("audit:pending_roles")


@role_required(r.SECURITY)
def user_lookup(request):
    q = request.GET.get("q", "").strip()
    results = []
    if q:
        found = User.objects.filter(username__iexact=q) | User.objects.filter(university_id__iexact=q)
        results = [(u, is_privileged_account(u)) for u in found]
    return render(request, "audit/user_lookup.html", {"q": q, "results": results})


@role_required(r.SECURITY)
def export_personal_data(request, user_id):
    """GDPR right of access: one user's personal data as a JSON file (Data Protection Officer)."""
    target = get_or_404(User, user_id)
    profile = getattr(target, "profile", None)
    data = {
        "account": {"username": target.username, "university_id": target.university_id,
                    "first_name": target.first_name, "last_name": target.last_name, "email": target.email,
                    "date_joined": target.date_joined, "last_login": target.last_login},
        "profile": {"phone": profile.phone, "date_of_birth": profile.date_of_birth, "address": profile.address,
                    "emergency_contact": profile.emergency_contact} if profile else {},
        "roles": [{"role": ur.role.name, "scope": ur.scope_type} for ur in target.roles.select_related("role")],
        "enrolments": [e.module.code for e in target.enrolments.select_related("module")],
        "submissions": [{"assignment": s.assignment.title, "file": s.original_name, "submitted_at": s.submitted_at}
                        for s in target.submissions.select_related("assignment")],
        "released_grades": [{"assignment": s.assignment.title, "mark": s.grade.mark}
                            for s in target.submissions.select_related("assignment", "grade")
                            if hasattr(s, "grade") and s.grade.status == "released"],
        "consents": [{"purpose": c.purpose, "version": c.policy_version, "granted_at": c.granted_at}
                     for c in target.consents.all()],
    }
    log_event(request, "personal_data_exported", target)
    response = HttpResponse(json.dumps(data, indent=2, default=str), content_type="application/json")
    safe_id = "".join(c for c in target.university_id if c.isalnum()) or "user"
    response["Content-Disposition"] = f'attachment; filename="personal-data-{safe_id}.json"'
    response["Cache-Control"] = "no-store"
    return response
