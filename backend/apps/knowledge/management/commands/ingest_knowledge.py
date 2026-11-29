from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.knowledge.content import read_source
from apps.knowledge.indexing import ingest
from apps.knowledge.models import SourceKind, Topic


class Command(BaseCommand):
    help = "Queue an approved, licensed local Markdown, text, PDF or DOCX document."

    def add_arguments(self, parser):
        parser.add_argument("file")
        for option in ("key", "version", "title", "license"):
            parser.add_argument(f"--{option}", required=True)
        parser.add_argument("--topic", choices=Topic.values, required=True)
        parser.add_argument("--kind", choices=SourceKind.values, required=True)
        parser.add_argument("--difficulty", default="")
        parser.add_argument("--source-url", default="")
        parser.add_argument("--related-url", default="")
        parser.add_argument("--approved", required=True, action="store_true")

    def handle(self, *args, **options):
        try:
            data = {
                key: options[key]
                for key in (
                    "key",
                    "version",
                    "title",
                    "license",
                    "topic",
                    "kind",
                    "difficulty",
                    "source_url",
                    "related_url",
                )
            }
            doc, created = ingest(content=read_source(options["file"]), **data)
        except (ValueError, ValidationError, OSError) as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(f"{doc.id} {'queued' if created else doc.status}")
