"""Demo data and test accounts for local testing and the presentation.

Every account gets a random password, written only to demo_credentials.local.txt (ignored by Git).
With --totp, each account also gets a confirmed authenticator secret, written to the same file, so
it can be added to an authenticator app manually. Never run this on the production server.
"""
import base64
import secrets
import string
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import Consent, EncryptedTOTPDevice, Profile, User, UserRole
from core import roles as r
from learning.models import (Announcement, Assignment, Department, Enrolment, Faculty, ForumPost, ForumThread, Module,
                             ModuleStaff, Programme)

OUT_FILE = settings.BASE_DIR / "demo_credentials.local.txt"


def random_password():
    alphabet = string.ascii_letters + string.digits
    return "Uv-" + "".join(secrets.choice(alphabet) for _ in range(14))


class Command(BaseCommand):
    help = "Creates demo modules and one test account per role (local development only)."

    def add_arguments(self, parser):
        parser.add_argument("--totp", action="store_true", help="Pre-create authenticator secrets for every account")

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_demo only runs with DJANGO_DEBUG=True (never on the production server).")
        if User.objects.filter(username="student1").exists():
            raise CommandError("Demo data already exists.")
        call_command("setup_roles", verbosity=0)
        g = {name: Group.objects.get(name=name) for name in r.ALL_ROLES}

        fac = Faculty.objects.create(name="Faculty of Computing")
        dep = Department.objects.create(faculty=fac, name="Department of Computer Science")
        prog = Programme.objects.create(department=dep, code="BSCCS", title="BSc Computer Science", level="Undergraduate")
        cs201 = Module.objects.create(programme=prog, code="CS201", title="Secure Web Development", term="Autumn",
                                      description="Building web applications that resist common attacks.")
        cs202 = Module.objects.create(programme=prog, code="CS202", title="Databases", term="Autumn",
                                      description="Relational databases and SQL.")
        lib = Module.objects.create(programme=None, code="LIB", title="Library Resources", is_library=True,
                                    description="Shared reading materials from the library.")

        people = [
            # username, first, last, university_id, [(role, scope_type, scope_id, expires_in_days)]
            ("sysadmin", "Sam", "Admin", "S0001", [(r.SYSADMIN, "university", None, None)]),
            ("security", "Sara", "Shield", "S0002", [(r.SECURITY, "university", None, None)]),
            ("registry", "Rita", "Records", "S0003", [(r.REGISTRY, "university", None, None)]),
            ("manager1", "Maya", "Hart", "S0004", [(r.MANAGER, "department", dep.pk, None), (r.TEACHING, "university", None, None)]),
            ("manager2", "Omar", "Reed", "S0005", [(r.MANAGER, "department", dep.pk, None)]),
            ("lecturer1", "Lena", "Cole", "S0006", [(r.TEACHING, "university", None, None)]),
            ("ta1", "Theo", "Ash", "S0007", [(r.TEACHING, "university", None, None)]),
            ("librarian", "Lia", "Page", "S0008", [(r.TEACHING, "university", None, None)]),
            ("examiner", "Eve", "Marsh", "S0009", [(r.REVIEWER, "module", cs201.pk, 60)]),
            ("student1", "Adam", "Stone", "2600001", [(r.STUDENT, "university", None, None)]),
            ("student2", "Bella", "Ward", "2600002", [(r.STUDENT, "university", None, None)]),
            ("advisor", "Ali", "Grant", "S0010", []),   # advisee scope added below once student1 exists
        ]
        lines = ["UniVault demo accounts (local testing only). Keep this file private; it is ignored by Git.", ""]
        users = {}
        for username, first, last, uid, roles in people:
            password = random_password()
            user = User.objects.create_user(username=username, password=password, first_name=first, last_name=last,
                                            university_id=uid, email=f"{username}@simpsons.example")
            Consent.objects.create(user=user, purpose="acceptable_use_policy", policy_version=settings.POLICY_VERSION)
            Consent.objects.create(user=user, purpose="privacy_notice", policy_version=settings.POLICY_VERSION)
            for role, scope_type, scope_id, days in roles:
                UserRole.objects.create(user=user, role=g[role], scope_type=scope_type, scope_id=scope_id,
                                        approved_at=timezone.now(),   # demo roles start approved
                                        expires_at=timezone.now() + timedelta(days=days) if days else None)
            line = f"{username:10} {password}"
            if options["totp"]:
                device = EncryptedTOTPDevice.objects.create(user=user, name="Demo authenticator", confirmed=True)
                line += f"   TOTP secret: {base64.b32encode(device.bin_key).decode()}"
            lines.append(line)
            users[username] = user
        UserRole.objects.create(user=users["advisor"], role=g[r.REVIEWER], scope_type="advisee",
                                scope_id=users["student1"].pk, approved_at=timezone.now())

        for student, phone in (("student1", "+1 555 0101"), ("student2", "+1 555 0102")):
            Profile.objects.create(user=users[student], phone=phone, date_of_birth="2004-03-14",
                                   address="12 Campus Road, Springfield", emergency_contact="Parent, +1 555 0199")

        ModuleStaff.objects.create(module=cs201, user=users["lecturer1"], staff_role="lecturer")
        ModuleStaff.objects.create(module=cs201, user=users["ta1"], staff_role="ta")
        ModuleStaff.objects.create(module=cs202, user=users["manager1"], staff_role="lecturer")
        ModuleStaff.objects.create(module=lib, user=users["librarian"], staff_role="librarian")
        for m in (cs201, cs202, lib):
            Enrolment.objects.create(student=users["student1"], module=m)
        Enrolment.objects.create(student=users["student2"], module=cs201)

        Assignment.objects.create(module=cs201, title="Coursework 1: Threat model", created_by=users["lecturer1"],
                                  brief="Submit a STRIDE threat model of a small web application as a PDF.",
                                  due_at=timezone.now() + timedelta(days=14))
        Assignment.objects.create(module=cs202, title="Lab 1: SQL queries", created_by=users["manager1"],
                                  brief="Submit your SQL answers as a PDF.", due_at=timezone.now() + timedelta(days=7))
        Announcement.objects.create(module=cs201, author=users["lecturer1"], title="Welcome",
                                    body="<p>Welcome to <strong>Secure Web Development</strong>.</p>")
        thread = ForumThread.objects.create(module=cs201, author=users["student1"], title="Question about the threat model")
        ForumPost.objects.create(thread=thread, author=users["student1"], body="<p>Should we include the database?</p>")

        OUT_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.stdout.write(self.style.SUCCESS(f"Demo data created. Account details written to {OUT_FILE.name}"))
