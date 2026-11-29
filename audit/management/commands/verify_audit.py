from django.core.management.base import BaseCommand, CommandError

from audit.models import verify_chain


class Command(BaseCommand):
    help = "Checks that the audit log's hash chain is intact (SR-16)."

    def handle(self, *args, **options):
        ok, info = verify_chain()
        if not ok:
            raise CommandError(f"Audit log tampered with: the chain breaks at event {info}.")
        self.stdout.write(self.style.SUCCESS(f"Audit log intact: {info} events checked."))
