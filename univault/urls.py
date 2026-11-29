"""UniVault URLs. The Django admin site is deliberately not installed, to keep the attack surface small."""
from django.urls import include, path

from core import views as core_views

urlpatterns = [
    path("", include("core.urls")),
    path("accounts/", include("accounts.urls")),
    path("", include("learning.urls")),
    path("security/", include("audit.urls")),
]

handler403 = "core.views.error_403"
handler404 = "core.views.error_404"
handler500 = "core.views.error_500"
