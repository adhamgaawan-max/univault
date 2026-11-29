from django.urls import path

from . import views

app_name = "learning"

urlpatterns = [
    path("modules/", views.module_list, name="module_list"),
    path("modules/new/", views.module_edit, name="module_new"),
    path("modules/<uuid:module_id>/", views.module_detail, name="module_detail"),
    path("modules/<uuid:module_id>/edit/", views.module_edit, name="module_edit"),
    path("modules/<uuid:module_id>/staff/", views.module_staff, name="module_staff"),
    path("modules/<uuid:module_id>/materials/upload/", views.material_upload, name="material_upload"),
    path("modules/<uuid:module_id>/assignments/new/", views.assignment_create, name="assignment_create"),
    path("modules/<uuid:module_id>/announcements/new/", views.announcement_create, name="announcement_create"),
    path("modules/<uuid:module_id>/forum/new/", views.thread_create, name="thread_create"),
    path("materials/<uuid:material_id>/download/", views.material_download, name="material_download"),
    path("assignments/<uuid:assignment_id>/", views.assignment_detail, name="assignment_detail"),
    path("assignments/<uuid:assignment_id>/submit/", views.submit, name="submit"),
    path("submissions/<uuid:submission_id>/download/", views.submission_download, name="submission_download"),
    path("submissions/<uuid:submission_id>/mark/", views.mark, name="mark"),
    path("grades/", views.grade_list, name="grade_list"),
    path("grades/<uuid:grade_id>/approve/", views.grade_approve, name="grade_approve"),
    path("grades/<uuid:grade_id>/release/", views.grade_release, name="grade_release"),
    path("grades/<uuid:grade_id>/change/", views.grade_change, name="grade_change"),
    path("grade-changes/<uuid:change_id>/decide/", views.grade_change_decide, name="grade_change_decide"),
    path("forum/<uuid:thread_id>/", views.thread_detail, name="thread_detail"),
    path("forum/posts/<uuid:post_id>/delete/", views.post_delete, name="post_delete"),
]
