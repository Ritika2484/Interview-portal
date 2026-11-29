from django.core.management.base import BaseCommand, CommandError

from apps.knowledge.evaluation import load_corpus
from apps.knowledge.indexing import KnowledgeConflict, ingest
from apps.knowledge.models import IndexStatus
from apps.knowledge.tasks import index_document


class Command(BaseCommand):
    help = "Queue the bundled, reviewed shared source catalog for indexing."

    def add_arguments(self, parser):
        parser.add_argument(
            "--sync", action="store_true", help="Index inline for local evaluation."
        )

    def handle(self, *args, **options):
        count = 0
        rows = load_corpus("seed.json")
        for row in rows:
            try:
                doc, created = ingest(version="1", license="CC0-1.0", **row)
            except KnowledgeConflict as exc:
                raise CommandError(f"{row['key']}: {exc}") from None
            count += created
            if options["sync"]:
                index_document.run(str(doc.pk))
                doc.refresh_from_db()
                if doc.status != IndexStatus.READY:
                    raise CommandError(f"{doc.key}: {doc.error_code or doc.status}")
        self.stdout.write(f"Seed sources accepted: {count} new, {len(rows) - count} existing.")
