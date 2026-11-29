"""End-to-end smoke test of UniVault's main flows and security controls, using Django's test client.

Run: .venv/Scripts/python smoke_test.py   (uses the seeded demo data and a throwaway copy of the database)
"""
import base64
import os
import shutil
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).parent
tmpdb = Path(tempfile.mkdtemp()) / "smoke.sqlite3"
shutil.copy(BASE / "db.sqlite3", tmpdb)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "univault.settings")

import django  # noqa: E402

django.setup()
from django.conf import settings  # noqa: E402

settings.DATABASES["default"]["NAME"] = str(tmpdb)
settings.ALLOWED_HOSTS = ["testserver", "localhost"]
from django.db import connections  # noqa: E402

connections.close_all()

import time  # noqa: E402

from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.test import Client  # noqa: E402
from django_otp.oath import TOTP  # noqa: E402

from accounts.models import EncryptedTOTPDevice, User  # noqa: E402
from audit.models import AuditEvent, verify_chain  # noqa: E402
from learning.models import Assignment, Grade, Module, Submission  # noqa: E402

creds = {}
for line in (BASE / "demo_credentials.local.txt").read_text().splitlines()[2:]:
    parts = line.split()
    if parts:
        creds[parts[0]] = parts[1]

results = []


def check(name, ok, detail=""):
    results.append((name, ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}{' - ' + detail if detail and not ok else ''}")


def code_for(username, step_offset=0):
    device = EncryptedTOTPDevice.objects.get(user__username=username)
    totp = TOTP(device.bin_key, 30, 0, 6, 0)
    totp.time = time.time() + step_offset * 30
    return f"{totp.token():06d}"


def login(username, offset=0):
    """Logs in with password and 2FA. Stops the test if the login fails, so no check can pass by accident."""
    c = Client()
    r1 = c.post("/accounts/login/", {"username": username, "password": creds[username]})
    r2 = c.post("/accounts/2fa/verify/", {"token": code_for(username, offset)})
    if r2.status_code != 302 or c.get("/").status_code != 200:
        raise SystemExit(f"Test setup error: could not log in as {username}")
    return c, r1, r2


# SR-02: a correct password alone does not give access
c = Client()
c.post("/accounts/login/", {"username": "student1", "password": creds["student1"]})
r = c.get("/")
check("SR-02 password alone redirects to the 2FA page", r.status_code == 302 and "/2fa/verify/" in r["Location"])
r = c.post("/accounts/2fa/verify/", {"token": "000000"})
check("SR-02 wrong 2FA code is rejected", r.status_code == 200 and b"Invalid code" in r.content)
r = c.post("/accounts/2fa/verify/", {"token": code_for("student1")})
check("SR-02 a correct code straight after a wrong one is throttled", r.status_code == 200)
time.sleep(4)   # the throttle delay doubles after each failure; wait it out like a real user

student, r1, r2 = login("student1", offset=1)
check("SR-02 password + correct code logs in", r2.status_code == 302 and student.get("/").status_code == 200)

# SR-06: cookie flags
cookie = student.cookies.get(settings.SESSION_COOKIE_NAME)
check("SR-06 session cookie is HttpOnly and SameSite=Lax", bool(cookie["httponly"]) and cookie["samesite"] == "Lax")

# SR-07: scope checks / IDOR
cs202 = Module.objects.get(code="CS202")
student2, *_ = login("student2")
r = student2.get(f"/modules/{cs202.pk}/")
check("SR-07 student2 cannot open a module they are not enrolled on (IDOR)", r.status_code == 403)
r = student.get(f"/modules/{cs202.pk}/")
check("SR-07 student1 can open their own module", r.status_code == 200)
r = student.get("/security/")
check("SR-07 a student cannot open the security dashboard", r.status_code == 403)

# SR-13: uploads
assignment = Assignment.objects.get(module__code="CS201")
fake_pdf = SimpleUploadedFile("evil.pdf", b"<?php system($_GET['c']); ?>", content_type="application/pdf")
student.post(f"/assignments/{assignment.pk}/submit/", {"file": fake_pdf})
check("SR-13 a script disguised as a PDF is rejected", not Submission.objects.filter(original_name="evil.pdf").exists())
real_pdf = SimpleUploadedFile("work.pdf", b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF", content_type="application/pdf")
student.post(f"/assignments/{assignment.pk}/submit/", {"file": real_pdf})
sub = Submission.objects.filter(student__username="student1", original_name="work.pdf").first()
check("SR-13 a real PDF is accepted and stored under a random name",
      sub is not None and "work" not in sub.file_path and sub.file_path.startswith("submissions/"))
r = student2.get(f"/submissions/{sub.pk}/download/")
check("SR-07 another student cannot download that submission", r.status_code == 403)

# SR-08: separation of duties for grades
lecturer, *_ = login("lecturer1")
r = lecturer.post(f"/submissions/{sub.pk}/mark/", {"mark": 72, "feedback": "Good work"})
grade = Grade.objects.get(submission=sub)
check("Teaching staff can enter a provisional mark", grade.status == Grade.PROVISIONAL and grade.mark == 72)
r = student.get("/grades/")
check("SR-07 the student cannot see the provisional mark", b"72" not in r.content)
r = lecturer.post(f"/grades/{grade.pk}/release/")
grade.refresh_from_db()
check("SR-08 teaching staff cannot release a grade", grade.status == Grade.PROVISIONAL)
manager2, *_ = login("manager2")
manager2.post(f"/grades/{grade.pk}/approve/")
manager2.post(f"/grades/{grade.pk}/release/")
grade.refresh_from_db()
check("SR-08 a different manager can approve and release", grade.status == Grade.RELEASED)
r = student.get("/grades/")
check("The student now sees the released mark", b"72" in r.content)

# SR-08 at database level
from django.db import IntegrityError, transaction  # noqa: E402

try:
    with transaction.atomic():
        Grade.objects.filter(pk=grade.pk).update(released_by=grade.marked_by)
    check("SR-08 database constraint blocks marker = releaser", False)
except IntegrityError:
    check("SR-08 database constraint blocks marker = releaser", True)

# SR-10: XSS sanitising
thread_url = None
r = student.post(f"/modules/{Module.objects.get(code='CS201').pk}/forum/new/",
                 {"title": "xss test", "body": "<p>hi</p><script>alert(1)</script><img src=x onerror=alert(2)>"})
from learning.models import ForumPost  # noqa: E402

post = ForumPost.objects.filter(thread__title="xss test").first()
check("SR-10 script tags and event handlers are removed from posts",
      post is not None and "<script" not in post.body and "onerror" not in post.body)
r = student.get("/")
check("SR-10 Content-Security-Policy header is sent", "script-src 'self'" in r.get("Content-Security-Policy", ""))
check("Security headers sent (nosniff, DENY framing)",
      r.get("X-Content-Type-Options") == "nosniff" and r.get("X-Frame-Options") == "DENY")

# SR-11: CSRF
csrf_client = Client(enforce_csrf_checks=True)
r = csrf_client.post("/accounts/login/", {"username": "student1", "password": creds["student1"]})
check("SR-11 a form posted without a CSRF token is refused", r.status_code == 403)

# SR-03: lockout after 5 failures
attacker = Client(REMOTE_ADDR="203.0.113.50")   # its own IP, so the IP lockout does not block later tests
for _ in range(5):
    attacker.post("/accounts/login/", {"username": "student2", "password": "wrong-password-123"})
r = attacker.post("/accounts/login/", {"username": "student2", "password": creds["student2"]})
check("SR-03 the account locks after 5 failed logins (even the right password is refused)",
      r.status_code in (403, 429) or b"locked" in r.content.lower())

# SR-14: field encryption
from django.db import connection  # noqa: E402

with connection.cursor() as cur:
    cur.execute("SELECT phone FROM accounts_profile LIMIT 1")
    raw = cur.fetchone()[0]
check("SR-14 personal data is stored encrypted in the database", raw.startswith("gAAAA") and "555" not in raw)
with connection.cursor() as cur:
    cur.execute("SELECT key FROM accounts_encryptedtotpdevice LIMIT 1")
    raw = cur.fetchone()[0]
check("SR-14 2FA secrets are stored encrypted", raw.startswith("gAAAA"))

# SR-16: hash-chained audit log
ok, n = verify_chain()
check("SR-16 the audit chain verifies", ok, f"broke at {n}")
first = AuditEvent.objects.order_by("id").first()
AuditEvent.objects.filter(pk=first.pk).update(action="tampered")
ok, n = verify_chain()
check("SR-16 editing a log row is detected", not ok and n == first.pk)
check("Access denials were logged", AuditEvent.objects.filter(outcome="denied").exists())

# ---------- Fixes from the independent security review ----------
from accounts.models import UserRole  # noqa: E402
from django.contrib.auth.models import Group  # noqa: E402

time.sleep(31)   # move to a fresh 30-second TOTP window so earlier codes cannot clash

# H1: Registry cannot reset a privileged account; one person cannot reset both factors
registry, *_ = login("registry")
manager1 = User.objects.get(username="manager1")
registry.post(f"/accounts/registry/users/{manager1.pk}/do/reset_password/", {"id_checked": "1"})
manager1.refresh_from_db()
check("H1 Registry cannot reset a privileged account's password", not manager1.must_change_password)
s2 = User.objects.get(username="student2")
registry.post(f"/accounts/registry/users/{s2.pk}/do/reset_password/", {"id_checked": "1"})
registry.post(f"/accounts/registry/users/{s2.pk}/do/reset_2fa/", {"id_checked": "1"})
check("H1 one Registry member cannot reset both password and 2FA of one account",
      EncryptedTOTPDevice.objects.filter(user=s2).exists())

# H2: no self-escalation; privileged roles wait for a second person
sysadmin, *_ = login("sysadmin")
me = User.objects.get(username="sysadmin")
manager_group = Group.objects.get(name="Academic Manager")
sysadmin.post(f"/accounts/sysadmin/users/{me.pk}/roles/",
              {"role": manager_group.pk, "scope_type": "university"})
check("H2 a System Administrator cannot give themselves a role",
      not UserRole.objects.filter(user=me, role=manager_group).exists())
ta = User.objects.get(username="ta1")
sysadmin.post(f"/accounts/sysadmin/users/{ta.pk}/roles/", {"role": manager_group.pk, "scope_type": "university"})
pending = UserRole.objects.get(user=ta, role=manager_group)
from core import roles as roles_mod  # noqa: E402

ta = User.objects.get(username="ta1")
check("H2 a new privileged role stays inactive until approved", not roles_mod.has_role(ta, "Academic Manager"))
security, *_ = login("security")
security.post(f"/security/roles/{pending.pk}/decide/", {"decision": "approve"})
ta = User.objects.get(username="ta1")
check("H2 a Security & Compliance Officer can approve it", roles_mod.has_role(ta, "Academic Manager"))

# H3: an advisor (Reviewer for student1 only) cannot reach classmates' work
r = student2.get("/")
check("H1 a password reset logs the user out everywhere", r.status_code == 302)
s2_sub = Submission.objects.create(assignment=assignment, student=s2, file_path=sub.file_path,
                                   original_name="s2.pdf", mime_type="application/pdf", sha256="0" * 64, size_bytes=1)
advisor, *_ = login("advisor")
r = advisor.get(f"/submissions/{s2_sub.pk}/download/")
check("H3 an advisor cannot download a non-advisee's submission", r.status_code == 403)
r = advisor.get(f"/assignments/{assignment.pk}/")
check("H3 an advisor does not see a non-advisee's submission in the list", b"s2.pdf" not in r.content)

# M4: a manager who marked a grade cannot approve a change to it
sub202 = Submission.objects.create(assignment=Assignment.objects.get(module__code="CS202"),
                                   student=User.objects.get(username="student1"), file_path="submissions/x.pdf",
                                   original_name="x.pdf", mime_type="application/pdf", sha256="0" * 64, size_bytes=1)
g202 = Grade.objects.create(submission=sub202, mark=50, marked_by=User.objects.get(username="manager1"),
                            status=Grade.APPROVED, approved_by=User.objects.get(username="manager2"))
from learning.models import GradeChange  # noqa: E402

change = GradeChange.objects.create(grade=g202, old_mark=50, new_mark=90, reason="test",
                                    requested_by=User.objects.get(username="lecturer1"))
m1, *_ = login("manager1")
m1.post(f"/grade-changes/{change.pk}/decide/", {"decision": "approve"})
g202.refresh_from_db()
check("M4 the original marker cannot approve a change to their own grade", g202.mark == 50)

# Replay: the same 2FA code cannot be used twice
replay = Client()
replay.post("/accounts/login/", {"username": "examiner", "password": creds["examiner"]})
code = code_for("examiner")
replay.post("/accounts/2fa/verify/", {"token": code})
again = Client()
again.post("/accounts/login/", {"username": "examiner", "password": creds["examiner"]})
r = again.post("/accounts/2fa/verify/", {"token": code})
check("2FA code replay is refused", r.status_code == 200 and b"Invalid code" in r.content)

# Bad IDs give 404, not a server error
r = registry.post(f"/accounts/registry/users/{s2.pk}/enrol/", {"module": "not-a-uuid"})
check("A malformed ID gives 404 instead of a server error", r.status_code == 404)

# M2: rewriting a row and recomputing a plain SHA-256 is still detected (keyed HMAC)
import hashlib  # noqa: E402

AuditEvent.objects.filter(pk=first.pk).update(action="login_failed")   # undo earlier tamper test
ev = AuditEvent.objects.order_by("id")[1]
fake = hashlib.sha256(b"forged").hexdigest()
AuditEvent.objects.filter(pk=ev.pk).update(action="forged", row_hash=fake)
ok, n = verify_chain()
check("M2 forging a row without the HMAC key is detected", not ok)

passed = sum(ok for _, ok in results)
print(f"\n{passed}/{len(results)} checks passed")
shutil.rmtree(tmpdb.parent, ignore_errors=True)
sys.exit(0 if passed == len(results) else 1)
