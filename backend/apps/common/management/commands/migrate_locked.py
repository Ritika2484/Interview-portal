from django.core.management import BaseCommand, CommandError, call_command
from django.db import connection

LOCK = 847293501


class Command(BaseCommand):
    help = "Run forward Django migrations under a session-level PostgreSQL release lock."

    def handle(self, *args, **options):
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(%s)", [LOCK])
            if not cursor.fetchone()[0]:
                raise CommandError("A release migration is already running.")
            try:
                call_command("migrate", interactive=False, verbosity=options["verbosity"])
            finally:
                cursor.execute("SELECT pg_advisory_unlock(%s)", [LOCK])
