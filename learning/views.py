from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import User
from accounts.views import get_or_404
from audit.services import log_event
from core import roles as r
from core.decorators import role_required

from .forms import (AnnouncementForm, AssignmentForm, GradeChangeForm, MarkForm, ModuleForm, PostForm,
                    SubmissionForm, ThreadForm, UploadForm)
from .models import (Announcement, Assignment, ForumPost, ForumThread, Grade, GradeChange, Material, Module,
                     ModuleStaff, Programme, Submission)
from .uploads import protected_download, store_upload


def deny(request, what, obj=None):
    """SR-07: refuse, and record the attempt for the Security & Compliance Officer."""
    log_event(request, "access_denied", obj, outcome="denied", attempted=what)
    request._denial_logged = True
    raise PermissionDenied


def module_or_deny(request, module_id):
    module = get_object_or_404(Module, pk=module_id)
    if not r.can_view_module(request.user, module):
        deny(request, "view_module", module)
    return module


# ---------- Modules ----------
@login_required
def module_list(request):
    return render(request, "learning/module_list.html", {"modules": r.modules_for(request.user)})


@login_required
def module_detail(request, module_id):
    module = module_or_deny(request, module_id)
    return render(request, "learning/module_detail.html", {
        "module": module,
        "teaches": r.teaches(request.user, module),
        "manages": r.manages(request.user, module),
        "materials": module.materials.order_by("-uploaded_at"),
        "assignments": module.assignments.all(),
        "announcements": module.announcements.all()[:10],
        "threads": module.threads.all(),
        "staff": module.staff.select_related("user"),
    })


# ---------- Materials ----------
@login_required
def material_upload(request, module_id):
    module = module_or_deny(request, module_id)
    if not r.teaches(request.user, module):
        deny(request, "upload_material", module)
    form = UploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            stored = store_upload(form.cleaned_data["file"], "materials")
        except ValidationError as exc:
            log_event(request, "upload_rejected", module, outcome="denied", reason=exc.messages[0])
            form.add_error("file", exc)
        else:
            material = Material.objects.create(module=module, title=form.cleaned_data["title"],
                                               uploaded_by=request.user, **stored)
            log_event(request, "material_uploaded", material, sha256=material.sha256)
            messages.success(request, "Material uploaded.")
            return redirect("learning:module_detail", module_id=module.pk)
    return render(request, "learning/form_page.html", {"form": form, "title": f"Upload material to {module.code}",
                                                        "multipart": True})


@login_required
def material_download(request, material_id):
    material = get_object_or_404(Material, pk=material_id)
    if not r.can_view_module(request.user, material.module):
        deny(request, "download_material", material)
    return protected_download(material.file_path, material.original_name)


# ---------- Assignments and submissions ----------
@login_required
def assignment_create(request, module_id):
    module = module_or_deny(request, module_id)
    if not r.teaches(request.user, module):
        deny(request, "create_assignment", module)
    form = AssignmentForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        assignment = form.save(commit=False)
        assignment.module = module
        assignment.created_by = request.user
        assignment.save()
        log_event(request, "assignment_created", assignment)
        return redirect("learning:assignment_detail", assignment_id=assignment.pk)
    return render(request, "learning/form_page.html", {"form": form, "title": f"New assignment for {module.code}"})


@login_required
def assignment_detail(request, assignment_id):
    assignment = get_object_or_404(Assignment, pk=assignment_id)
    module = assignment.module
    if not r.can_view_module(request.user, module):
        deny(request, "view_assignment", assignment)
    is_student = r.has_role(request.user, r.STUDENT) and module.enrolments.filter(student=request.user).exists()
    full_view = r.teaches(request.user, module) or r.manages(request.user, module)
    context = {"assignment": assignment, "module": module, "can_mark": r.can_mark(request.user, module)}
    if is_student:
        context["my_submissions"] = assignment.submissions.filter(student=request.user).order_by("-submitted_at")
        context["deadline"] = assignment.deadline_for(request.user)
        context["form"] = SubmissionForm()
    subs = assignment.submissions.select_related("student").order_by("student__username", "-submitted_at")
    if not full_view:   # Reviewers see only submissions inside their own scope (module or advisee)
        subs = [s for s in subs if r.reviewer_can_see_submission(request.user, s)]
    if subs:
        visible = set(r.grades_for(request.user).filter(submission__assignment=assignment).values_list("pk", flat=True))
        context["submissions"] = [(s, getattr(s, "grade", None) if getattr(s, "grade", None) and s.grade.pk in visible else None)
                                  for s in subs]
    return render(request, "learning/assignment_detail.html", context)


@login_required
@require_POST
def submit(request, assignment_id):
    assignment = get_object_or_404(Assignment, pk=assignment_id)
    if not (r.has_role(request.user, r.STUDENT)
            and assignment.module.enrolments.filter(student=request.user, status="active").exists()):
        deny(request, "submit_assignment", assignment)
    deadline = assignment.deadline_for(request.user)
    if timezone.now() > deadline:
        messages.error(request, "The deadline for this assignment has passed.")
        return redirect("learning:assignment_detail", assignment_id=assignment.pk)
    form = SubmissionForm(request.POST, request.FILES)
    if form.is_valid():
        try:
            stored = store_upload(form.cleaned_data["file"], "submissions")
        except ValidationError as exc:
            log_event(request, "upload_rejected", assignment, outcome="denied", reason=exc.messages[0])
            messages.error(request, exc.messages[0])
        else:
            sub = Submission.objects.create(assignment=assignment, student=request.user, is_late=False, **stored)
            log_event(request, "work_submitted", sub, sha256=sub.sha256)
            messages.success(request, "Your work has been submitted.")
    else:
        messages.error(request, "Choose a file to submit.")
    return redirect("learning:assignment_detail", assignment_id=assignment.pk)


@login_required
def submission_download(request, submission_id):
    sub = get_object_or_404(Submission, pk=submission_id)
    module = sub.assignment.module
    allowed = (sub.student_id == request.user.pk
               or r.teaches(request.user, module) or r.manages(request.user, module)
               or r.reviewer_can_see_submission(request.user, sub))
    if not allowed:
        deny(request, "download_submission", sub)
    return protected_download(sub.file_path, sub.original_name)


# ---------- Grades: enter (teaching), approve and release (manager), view (scoped) ----------
@login_required
def mark(request, submission_id):
    sub = get_object_or_404(Submission, pk=submission_id)
    if not r.can_mark(request.user, sub.assignment.module):
        deny(request, "enter_mark", sub)
    grade = getattr(sub, "grade", None)
    if grade is not None and grade.status != Grade.PROVISIONAL:
        return redirect("learning:grade_change", grade_id=grade.pk)
    form = MarkForm(request.POST or None, instance=grade, max_mark=sub.assignment.max_mark)
    if request.method == "POST" and form.is_valid():
        grade = form.save(commit=False)
        grade.submission = sub
        grade.marked_by = request.user
        grade.marked_at = timezone.now()
        grade.status = Grade.PROVISIONAL
        grade.save()
        log_event(request, "mark_entered", grade, mark=grade.mark)
        messages.success(request, "Mark saved as provisional. An Academic Manager must approve and release it.")
        return redirect("learning:assignment_detail", assignment_id=sub.assignment_id)
    return render(request, "learning/form_page.html", {"form": form, "title": f"Mark work by {sub.student.username}"})


@login_required
def grade_list(request):
    grades = r.grades_for(request.user).select_related(
        "submission__student", "submission__assignment__module").order_by("-marked_at")
    rows = [(g, r.manages(request.user, g.submission.assignment.module)) for g in grades]
    pending_changes = GradeChange.objects.filter(approved_by__isnull=True, decided_at__isnull=True,
                                                 grade__in=grades)
    return render(request, "learning/grade_list.html", {"rows": rows, "pending_changes": [
        c for c in pending_changes if r.manages(request.user, c.grade.submission.assignment.module)]})


def _manager_grade_or_deny(request, grade_id, what):
    grade = get_object_or_404(Grade, pk=grade_id)
    if not r.manages(request.user, grade.submission.assignment.module):
        deny(request, what, grade)
    if grade.marked_by_id == request.user.pk:   # SR-08, also blocked by the database constraint
        log_event(request, "separation_of_duties_blocked", grade, outcome="denied", attempted=what)
        messages.error(request, "You entered this mark, so another manager must approve or release it.")
        return None
    return grade


@login_required
@require_POST
def grade_approve(request, grade_id):
    grade = _manager_grade_or_deny(request, grade_id, "approve_grade")
    if grade and grade.status == Grade.PROVISIONAL:
        grade.status = Grade.APPROVED
        grade.approved_by = request.user
        grade.save()
        log_event(request, "grade_approved", grade, mark=grade.mark)
    return redirect("learning:grade_list")


@login_required
@require_POST
def grade_release(request, grade_id):
    grade = _manager_grade_or_deny(request, grade_id, "release_grade")
    if grade and grade.status == Grade.APPROVED:
        grade.status = Grade.RELEASED
        grade.released_by = request.user
        grade.released_at = timezone.now()
        grade.save()
        log_event(request, "grade_released", grade, mark=grade.mark)
    return redirect("learning:grade_list")


@login_required
def grade_change(request, grade_id):
    """After approval, a mark can only change through a request that a manager approves."""
    grade = get_object_or_404(Grade, pk=grade_id)
    if not r.can_mark(request.user, grade.submission.assignment.module):
        deny(request, "request_grade_change", grade)
    form = GradeChangeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if form.cleaned_data["new_mark"] > grade.submission.assignment.max_mark:
            form.add_error("new_mark", "Higher than the maximum mark.")
        else:
            change = GradeChange.objects.create(grade=grade, old_mark=grade.mark, requested_by=request.user,
                                                **form.cleaned_data)
            log_event(request, "grade_change_requested", change, old=grade.mark, new=change.new_mark)
            messages.success(request, "Change requested. An Academic Manager must approve it.")
            return redirect("learning:grade_list")
    return render(request, "learning/form_page.html", {"form": form, "title": "Request a mark change"})


@login_required
@require_POST
def grade_change_decide(request, change_id):
    change = get_object_or_404(GradeChange, pk=change_id, decided_at__isnull=True)
    grade = change.grade
    if (not r.manages(request.user, grade.submission.assignment.module)
            or request.user.pk in (change.requested_by_id, grade.marked_by_id)):
        deny(request, "approve_grade_change", change)
    approve = request.POST.get("decision") == "approve"
    with transaction.atomic():
        change.decided_at = timezone.now()
        if approve:
            change.approved_by = request.user
            grade.mark = change.new_mark
            # SR-08: a changed mark goes back to "approved" and must be released again by a manager.
            grade.status = Grade.APPROVED
            grade.approved_by = request.user
            grade.released_by = None
            grade.released_at = None
            grade.save()
        change.save()
    log_event(request, "grade_change_approved" if approve else "grade_change_rejected", change,
              old=change.old_mark, new=change.new_mark)
    return redirect("learning:grade_list")


# ---------- Announcements and forums ----------
@login_required
def announcement_create(request, module_id):
    module = module_or_deny(request, module_id)
    if not r.teaches(request.user, module):
        deny(request, "post_announcement", module)
    form = AnnouncementForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        ann = form.save(commit=False)
        ann.module, ann.author = module, request.user
        ann.save()
        log_event(request, "announcement_posted", ann)
        return redirect("learning:module_detail", module_id=module.pk)
    return render(request, "learning/form_page.html", {"form": form, "title": f"Announcement for {module.code}",
                                                        "html_help": True})


def _can_post(user, module):
    return r.teaches(user, module) or (r.has_role(user, r.STUDENT) and module.enrolments.filter(student=user).exists())


@login_required
def thread_create(request, module_id):
    module = module_or_deny(request, module_id)
    if not _can_post(request.user, module):
        deny(request, "create_thread", module)
    form = ThreadForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            thread = ForumThread.objects.create(module=module, author=request.user, title=form.cleaned_data["title"])
            ForumPost.objects.create(thread=thread, author=request.user, body=form.cleaned_data["body"])
        log_event(request, "forum_thread_created", thread)
        return redirect("learning:thread_detail", thread_id=thread.pk)
    return render(request, "learning/form_page.html", {"form": form, "title": "New discussion", "html_help": True})


@login_required
def thread_detail(request, thread_id):
    thread = get_object_or_404(ForumThread, pk=thread_id)
    module = thread.module
    if not r.can_view_module(request.user, module):
        deny(request, "view_thread", thread)
    form = PostForm(request.POST or None)
    if request.method == "POST":
        if not _can_post(request.user, module):
            deny(request, "post_reply", thread)
        if form.is_valid():
            post = ForumPost.objects.create(thread=thread, author=request.user, body=form.cleaned_data["body"])
            log_event(request, "forum_post_created", post)
            return redirect("learning:thread_detail", thread_id=thread.pk)
    return render(request, "learning/thread_detail.html", {
        "thread": thread, "posts": thread.posts.select_related("author"), "form": form,
        "can_post": _can_post(request.user, module), "can_moderate": r.teaches(request.user, module)})


@login_required
@require_POST
def post_delete(request, post_id):
    post = get_object_or_404(ForumPost, pk=post_id)
    if not r.teaches(request.user, post.thread.module):
        deny(request, "moderate_post", post)
    post.is_deleted, post.deleted_by = True, request.user
    post.save()
    log_event(request, "forum_post_removed", post)
    return redirect("learning:thread_detail", thread_id=post.thread_id)


# ---------- Academic Manager: modules and staff within their scope ----------
def _managed_programmes(user):
    q = Q(pk__in=[])
    for role in r.scopes(user, r.MANAGER):
        if role.scope_type == "university":
            q |= Q(pk__isnull=False)
        elif role.scope_type == "faculty":
            q |= Q(department__faculty_id=role.scope_id)
        elif role.scope_type == "department":
            q |= Q(department_id=role.scope_id)
        elif role.scope_type == "programme":
            q |= Q(pk=role.scope_id)
    return Programme.objects.filter(q)


@role_required(r.MANAGER)
def module_edit(request, module_id=None):
    module = get_object_or_404(Module, pk=module_id) if module_id else None
    if module and not r.manages(request.user, module):
        deny(request, "edit_module", module)
    form = ModuleForm(request.POST or None, instance=module, allowed_programmes=_managed_programmes(request.user))
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        log_event(request, "module_saved", saved, code=saved.code)
        return redirect("learning:module_detail", module_id=saved.pk)
    return render(request, "learning/form_page.html", {"form": form, "title": "Edit module" if module else "New module"})


@role_required(r.MANAGER)
def module_staff(request, module_id):
    module = get_object_or_404(Module, pk=module_id)
    if not r.manages(request.user, module):
        deny(request, "assign_staff", module)
    if request.method == "POST":
        user = get_or_404(User, request.POST.get("user"))
        staff_role = request.POST.get("staff_role", "lecturer")
        if staff_role not in dict(ModuleStaff.STAFF_ROLES):
            raise Http404
        if not r.has_role(user, r.TEACHING):
            messages.error(request, "Only Teaching Staff can be assigned to a module.")
        elif request.POST.get("remove"):
            ModuleStaff.objects.filter(module=module, user=user).delete()
            log_event(request, "staff_unassigned", module, staff=user.username)
        else:
            try:
                ModuleStaff.objects.create(module=module, user=user, staff_role=staff_role)
                log_event(request, "staff_assigned", module, staff=user.username)
            except IntegrityError:
                messages.info(request, "Already assigned.")
        return redirect("learning:module_staff", module_id=module.pk)
    teachers = User.objects.filter(roles__role__name=r.TEACHING).distinct().order_by("username")
    return render(request, "learning/module_staff.html", {"module": module, "teachers": teachers,
                                                          "staff": module.staff.select_related("user")})
