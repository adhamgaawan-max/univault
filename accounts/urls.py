from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.UniVaultLoginView.as_view(), name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("2fa/setup/", views.otp_setup, name="otp_setup"),
    path("2fa/verify/", views.otp_verify, name="otp_verify"),
    path("password/change/", views.ForcedPasswordChangeView.as_view(), name="password_change"),
    path("consent/", views.consent, name="consent"),
    # Registry Staff
    path("registry/", views.registry_home, name="registry_home"),
    path("registry/students/new/", views.create_student, name="create_student"),
    path("registry/users/<uuid:user_id>/", views.registry_user, name="registry_user"),
    path("registry/users/<uuid:user_id>/do/<str:action>/", views.registry_action, name="registry_action"),
    path("registry/users/<uuid:user_id>/enrol/", views.enrol, name="enrol"),
    path("registry/users/<uuid:user_id>/extension/", views.grant_extension, name="grant_extension"),
    # System Administrator
    path("sysadmin/", views.sysadmin_home, name="sysadmin_home"),
    path("sysadmin/staff/new/", views.create_staff, name="create_staff"),
    path("sysadmin/users/<uuid:user_id>/roles/", views.manage_roles, name="manage_roles"),
    path("sysadmin/users/<uuid:user_id>/roles/<uuid:role_id>/remove/", views.remove_role, name="remove_role"),
    path("sysadmin/users/<uuid:user_id>/active/", views.set_active, name="set_active"),
]
