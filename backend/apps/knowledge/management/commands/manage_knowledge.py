from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from apps.knowledge.indexing import delete_document, reindex
from apps.knowledge.models import KnowledgeDocument


class Command(BaseCommand):
    help = "List, re-index, or delete reviewed knowledge revisions from an operator shell."

    def add_arguments(self, parser):
        actions = parser.add_subparsers(dest="action", required=True)
        actions.add_parser("list")
        actions.add_parser("reindex").add_argument("id", type=UUID)
        delete = actions.add_parser("delete")
        delete.add_argument("id", type=UUID)
        delete.add_argument("--confirm", action="store_true", required=True)

    def handle(self, *args, **options):
        action = options["action"]
        if action == "list":
            for doc in KnowledgeDocument.objects.defer("content").order_by("key", "revision"):
                current = " current" if doc.is_current else ""
                self.stdout.write(f"{doc.id} {doc} {doc.status}{current} {doc.error_code}".rstrip())
            return
        if action == "delete":
            if not delete_document(options["id"]):
                raise CommandError("Knowledge revision does not exist.")
            self.stdout.write("Knowledge revision deleted.")
            return
        if not reindex(options["id"]):
            raise CommandError("Knowledge revision does not exist.")
        self.stdout.write("Knowledge revision queued.")
