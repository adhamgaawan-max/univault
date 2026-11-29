from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from learning.models import Module

from . import roles as r


@login_required
def home(request):
    user = request.user
    return render(request, "core/home.html", {
        "modules": r.modules_for(user)[:12],
        "previous_login_at": user.previous_login_at,
        "previous_login_ip": user.previous_login_ip,
    })


def catalogue(request):
    """Public module catalogue: the only content a Guest can see (no login needed)."""
    modules = Module.objects.filter(is_library=False).select_related("programme")
    return render(request, "core/catalogue.html", {"modules": modules})


def policy(request, name):
    templates = {"privacy": "core/privacy.html", "acceptable-use": "core/aup.html", "security-tips": "core/tips.html"}
    return render(request, templates.get(name, "core/tips.html"))


def error_403(request, exception=None):
    if request.user.is_authenticated:
        from audit.services import log_event
        if not getattr(request, "_denial_logged", False):
            log_event(request, "access_denied", outcome="denied", path=request.path[:200])
    return render(request, "errors/403.html", status=403)


def error_404(request, exception=None):
    return render(request, "errors/404.html", status=404)


def error_500(request):
    return render(request, "errors/500.html", status=500)
