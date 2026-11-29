import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

USER = settings.AUTH_USER_MODEL


class UUIDModel(models.Model):
    """Every record uses a random UUID as its ID (SR-07)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


# ---------- Academic structure ----------
class Faculty(UUIDModel):
    name = models.CharField(max_length=120)
    dean = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    def __str__(self):
        return self.name


class Department(UUIDModel):
    faculty = models.ForeignKey(Faculty, on_delete=models.PROTECT, related_name="departments")
    name = models.CharField(max_length=120)
    head = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    def __str__(self):
        return self.name


class Programme(UUIDModel):
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="programmes")
    code = models.CharField(max_length=20, unique=True)
    title = models.CharField(max_length=200)
    level = models.CharField(max_length=40, blank=True)
    leader = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    def __str__(self):
        return f"{self.code} {self.title}"


class Module(UUIDModel):
    programme = models.ForeignKey(Programme, null=True, blank=True, on_delete=models.PROTECT, related_name="modules")
    code = models.CharField(max_length=20, unique=True)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    credits = models.PositiveSmallIntegerField(default=15)
    academic_year = models.CharField(max_length=9, default="2026/27")
    term = models.CharField(max_length=20, blank=True)
    is_library = models.BooleanField(default=False)   # the library resources area used by librarians

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} {self.title}"


class ModuleStaff(models.Model):
    STAFF_ROLES = [("lecturer", "Lecturer"), ("ta", "Teaching assistant"), ("librarian", "Librarian")]
    module = models.ForeignKey(Module, on_delete=models.CASCADE, related_name="staff")
    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="teaching")
    staff_role = models.CharField(max_length=20, choices=STAFF_ROLES, default="lecturer")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["module", "user"], name="unique_module_staff")]


class Enrolment(UUIDModel):
    student = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="enrolments")
    module = models.ForeignKey(Module, on_delete=models.CASCADE, related_name="enrolments")
    status = models.CharField(max_length=20, default="active")
    enrolled_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["student", "module"], name="unique_enrolment")]


# ---------- Teaching and assessment ----------
class Material(UUIDModel):
    module = models.ForeignKey(Module, on_delete=models.CASCADE, related_name="materials")
    title = models.CharField(max_length=200)
    file_path = models.CharField(max_length=255)          # random file name, outside the web root (SR-13)
    original_name = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=100)
    sha256 = models.CharField(max_length=64)
    size_bytes = models.PositiveIntegerField()
    uploaded_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    uploaded_at = models.DateTimeField(auto_now_add=True)


class Assignment(UUIDModel):
    module = models.ForeignKey(Module, on_delete=models.CASCADE, related_name="assignments")
    title = models.CharField(max_length=200)
    brief = models.TextField()
    due_at = models.DateTimeField()
    max_mark = models.PositiveSmallIntegerField(default=100)
    created_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["due_at"]

    def __str__(self):
        return self.title

    def deadline_for(self, student):
        ext = self.extensions.filter(student=student).order_by("-new_due_at").first()
        return ext.new_due_at if ext else self.due_at


class Extension(UUIDModel):
    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE, related_name="extensions")
    student = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="extensions")
    new_due_at = models.DateTimeField()
    reason = models.CharField(max_length=255)
    granted_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    granted_at = models.DateTimeField(auto_now_add=True)


class Submission(UUIDModel):
    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE, related_name="submissions")
    student = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="submissions")
    file_path = models.CharField(max_length=255)
    original_name = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=100)
    sha256 = models.CharField(max_length=64)               # proves the file was not changed later
    size_bytes = models.PositiveIntegerField()
    submitted_at = models.DateTimeField(auto_now_add=True)
    is_late = models.BooleanField(default=False)


class Grade(UUIDModel):
    """Separation of duties (SR-08): the marker can never approve or release the same grade."""
    PROVISIONAL, APPROVED, RELEASED = "provisional", "approved", "released"
    STATUS_CHOICES = [(PROVISIONAL, "Provisional"), (APPROVED, "Approved"), (RELEASED, "Released")]

    submission = models.OneToOneField(Submission, on_delete=models.CASCADE, related_name="grade")
    mark = models.PositiveSmallIntegerField()
    feedback = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PROVISIONAL)
    marked_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    marked_at = models.DateTimeField(default=timezone.now)
    approved_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    released_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    released_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(approved_by__isnull=True) | ~Q(approved_by=F("marked_by")),
                                   name="grade_approver_is_not_marker"),
            models.CheckConstraint(condition=Q(released_by__isnull=True) | ~Q(released_by=F("marked_by")),
                                   name="grade_releaser_is_not_marker"),
        ]


class GradeChange(UUIDModel):
    """Append-only history of mark changes; a change made after approval needs a manager's approval."""
    grade = models.ForeignKey(Grade, on_delete=models.CASCADE, related_name="changes")
    old_mark = models.PositiveSmallIntegerField()
    new_mark = models.PositiveSmallIntegerField()
    reason = models.CharField(max_length=255)
    requested_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    requested_at = models.DateTimeField(auto_now_add=True)
    approved_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(approved_by__isnull=True) | ~Q(approved_by=F("requested_by")),
                                   name="change_approver_is_not_requester"),
        ]


# ---------- Communication ----------
class Announcement(UUIDModel):
    module = models.ForeignKey(Module, on_delete=models.CASCADE, related_name="announcements")
    author = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    title = models.CharField(max_length=200)
    body = models.TextField()   # sanitised with nh3 before saving (SR-10)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class ForumThread(UUIDModel):
    module = models.ForeignKey(Module, on_delete=models.CASCADE, related_name="threads")
    author = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    title = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class ForumPost(UUIDModel):
    thread = models.ForeignKey(ForumThread, on_delete=models.CASCADE, related_name="posts")
    author = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    body = models.TextField()   # sanitised with nh3 before saving (SR-10)
    created_at = models.DateTimeField(auto_now_add=True)
    is_deleted = models.BooleanField(default=False)
    deleted_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["created_at"]
