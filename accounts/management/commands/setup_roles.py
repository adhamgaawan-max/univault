from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand

from core.roles import ALL_ROLES


class Command(BaseCommand):
    help = "Creates the UniVault roles as Django groups (Guest needs no group, as guests do not log in)."

    def handle(self, *args, **options):
        for name in ALL_ROLES:
            _, created = Group.objects.get_or_create(name=name)
            self.stdout.write(f"{'created' if created else 'exists '}  {name}")
