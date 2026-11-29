from django.urls import path

from . import views

app_name = "audit"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("events/", views.event_list, name="event_list"),
    path("verify/", views.verify, name="verify"),
    path("users/", views.user_lookup, name="user_lookup"),
    path("users/<uuid:user_id>/lock/", views.lock_account, name="lock_account"),
    path("users/<uuid:user_id>/unlock/", views.unlock_account, name="unlock_account"),
    path("users/<uuid:user_id>/reset/<str:action>/", views.privileged_reset, name="privileged_reset"),
    path("users/<uuid:user_id>/export/", views.export_personal_data, name="export_personal_data"),
    path("roles/pending/", views.pending_roles, name="pending_roles"),
    path("roles/<uuid:role_id>/decide/", views.decide_role, name="decide_role"),
]
