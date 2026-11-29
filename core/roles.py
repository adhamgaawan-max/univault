"""Roles and scope checks (SR-07: deny by default, role and scope checked for every record).

A user's roles come from UserRole rows (each linked to a Django Group). A role only counts while
it has not expired. Scope rules decide which modules and grades each role can reach.
"""
from django.db.models import Q

SYSADMIN = "System Administrator"
SECURITY = "Security & Compliance Officer"
REGISTRY = "Registry Staff"
MANAGER = "Academic Manager"
TEACHING = "Teaching Staff"
REVIEWER = "Reviewer"
STUDENT = "Student"

ALL_ROLES = [SYSADMIN, SECURITY, REGISTRY, MANAGER, TEACHING, REVIEWER, STUDENT]
PRIVILEGED_ROLES = {SYSADMIN, SECURITY, REGISTRY, MANAGER}   # marked with a star in the report


def active_roles(user):
    if not user.is_authenticated:
        return []
    cache = getattr(user, "_active_roles", None)
    if cache is None:
        cache = [r for r in user.roles.select_related("role") if r.is_active()]
        user._active_roles = cache
    return cache


def role_names(user):
    return {r.role.name for r in active_roles(user)}


def has_role(user, *names):
    return bool(role_names(user) & set(names))


def scopes(user, role_name):
    return [r for r in active_roles(user) if r.role.name == role_name]


def modules_for(user):
    """Every module the user may see. Anything not returned here is denied."""
    from learning.models import Module

    if not user.is_authenticated:
        return Module.objects.none()
    q = Q(pk__in=[])
    if has_role(user, STUDENT):
        q |= Q(enrolments__student=user, enrolments__status="active")
    if has_role(user, TEACHING):
        q |= Q(staff__user=user)
    for role_name in (MANAGER, REVIEWER):
        for r in scopes(user, role_name):
            if r.scope_type == "university":
                q |= Q(pk__isnull=False)
            elif r.scope_type == "faculty":
                q |= Q(programme__department__faculty_id=r.scope_id)
            elif r.scope_type == "department":
                q |= Q(programme__department_id=r.scope_id)
            elif r.scope_type == "programme":
                q |= Q(programme_id=r.scope_id)
            elif r.scope_type == "module":
                q |= Q(pk=r.scope_id)
            elif r.scope_type == "advisee":
                q |= Q(enrolments__student_id=r.scope_id)
    return Module.objects.filter(q).distinct()


def can_view_module(user, module):
    return modules_for(user).filter(pk=module.pk).exists()


def teaches(user, module):
    return has_role(user, TEACHING) and module.staff.filter(user=user).exists()


def manages(user, module):
    """Academic Manager whose faculty, department or programme covers this module."""
    for r in scopes(user, MANAGER):
        if r.scope_type == "university":
            return True
        prog = module.programme
        if prog is None:
            continue
        if (r.scope_type == "programme" and prog.pk == r.scope_id
                or r.scope_type == "department" and prog.department_id == r.scope_id
                or r.scope_type == "faculty" and prog.department.faculty_id == r.scope_id):
            return True
    return False


def _reviewer_module_q(user, prefix=""):
    """Modules covered by the user's non-advisee Reviewer scopes only (never their other roles)."""
    q = Q(pk__in=[]) if not prefix else Q(**{f"{prefix}pk__in": []})
    for role in scopes(user, REVIEWER):
        if role.scope_type == "university":
            q |= Q(**{f"{prefix}pk__isnull": False})
        elif role.scope_type == "faculty":
            q |= Q(**{f"{prefix}programme__department__faculty_id": role.scope_id})
        elif role.scope_type == "department":
            q |= Q(**{f"{prefix}programme__department_id": role.scope_id})
        elif role.scope_type == "programme":
            q |= Q(**{f"{prefix}programme_id": role.scope_id})
        elif role.scope_type == "module":
            q |= Q(**{f"{prefix}pk": role.scope_id})
    return q


def advisee_ids(user):
    return [role.scope_id for role in scopes(user, REVIEWER) if role.scope_type == "advisee"]


def reviewer_can_see_submission(user, submission):
    """A Reviewer sees a submission only through a module scope, or if it belongs to one of their advisees."""
    from learning.models import Module

    if not has_role(user, REVIEWER):
        return False
    if submission.student_id in advisee_ids(user):
        return True
    return Module.objects.filter(_reviewer_module_q(user), pk=submission.assignment.module_id).exists()


def grades_for(user):
    """Grades the user may see: students only their own released grades; staff within their scope."""
    from learning.models import Grade

    if not user.is_authenticated:
        return Grade.objects.none()
    q = Q(pk__in=[])
    if has_role(user, STUDENT):
        q |= Q(submission__student=user, status=Grade.RELEASED)
    if has_role(user, TEACHING):
        q |= Q(submission__assignment__module__staff__user=user)
    if has_role(user, MANAGER):
        q |= Q(submission__assignment__module__in=[m for m in modules_for(user) if manages(user, m)])
    if has_role(user, REVIEWER):
        q |= Q(submission__student_id__in=advisee_ids(user))
        q |= _reviewer_module_q(user, prefix="submission__assignment__module__")
    return Grade.objects.filter(q).distinct()


def can_mark(user, module):
    """Lecturers and teaching assistants on the module may enter marks; librarians may not."""
    return has_role(user, TEACHING) and module.staff.filter(user=user, staff_role__in=["lecturer", "ta"]).exists()
