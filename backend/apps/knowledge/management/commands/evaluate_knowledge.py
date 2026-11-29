import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.knowledge.evaluation import evaluate, load_corpus


class Command(BaseCommand):
    help = "Evaluate retrieval against a labeled, public dataset."

    def add_arguments(self, parser):
        parser.add_argument("--k", type=int, default=3)
        parser.add_argument("--dataset", type=Path)

    def handle(self, *args, **options):
        k = options["k"]
        if not 1 <= k <= 10:
            raise CommandError("--k must be between 1 and 10")
        dataset = options["dataset"]
        cases = (
            json.loads(dataset.read_text(encoding="utf-8"))
            if dataset
            else load_corpus("evaluation.json")
        )
        self.stdout.write(json.dumps(evaluate(cases, k), sort_keys=True))
