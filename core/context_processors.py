from . import roles as r


def roles(request):
    names = r.role_names(request.user) if request.user.is_authenticated else set()
    return {
        "my_roles": sorted(names),
        "is_student": r.STUDENT in names,
        "is_teaching": r.TEACHING in names,
        "is_manager": r.MANAGER in names,
        "is_reviewer": r.REVIEWER in names,
        "is_registry": r.REGISTRY in names,
        "is_security": r.SECURITY in names,
        "is_sysadmin": r.SYSADMIN in names,
    }
