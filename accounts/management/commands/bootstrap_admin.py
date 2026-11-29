"""Creates the very first staff accounts on a new server.

Privileged roles normally need a second person's approval, which is impossible before anyone exists.
This command is run by the server operator from an SSH session (already a trusted, logged action), so
the roles it creates are approved straight away and the action is written to the audit log.
"""
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.models import User, UserRole
from accounts.services import make_temporary_password
from audit.services import log_event
from core import roles as r


class Command(BaseCommand):
    help = "Creates a first staff account with an approved role (for setting up a new server)."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--email", required=True)
        parser.add_argument("--university-id", required=True)
        parser.add_argument("--role", required=True, choices=[r.SYSADMIN, r.SECURITY, r.REGISTRY, r.MANAGER])

    def handle(self, *args, **opts):
        call_command("setup_roles", verbosity=0)
        if User.objects.filter(username=opts["username"]).exists():
            raise CommandError("That username already exists.")
        temp = make_temporary_password()
        user = User.objects.create_user(username=opts["username"], email=opts["email"],
                                        university_id=opts["university_id"], password=temp,
                                        must_change_password=True)
        UserRole.objects.create(user=user, role=Group.objects.get(name=opts["role"]), scope_type="university",
                                approved_at=timezone.now())
        log_event(None, "bootstrap_account_created", user, actor=None, username="server-operator",
                  role=opts["role"], privileged=True)
        self.stdout.write(f"Created {user.username} ({opts['role']}).")
        self.stdout.write(f"Temporary password (shown once, must be changed at first login): {temp}")
        self.stdout.write("They will set up 2FA with an authenticator app at first login.")
