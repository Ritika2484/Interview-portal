import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.feedback.benchmark import CASES, benchmark, read_reviews
from apps.feedback.evaluator import rubric_payload
from apps.feedback.rubrics import make_rubric


class Command(BaseCommand):
    help = "Benchmark answer evaluation using synthetic cases and optional independent reviews."

    def add_arguments(self, parser):
        parser.add_argument(
            "--provider", choices=["fixture", "local", "openai", "gemini"], default="fixture"
        )
        parser.add_argument("--model", default="")
        parser.add_argument("--runs", type=int, default=3)
        parser.add_argument("--reviews", type=Path)
        parser.add_argument("--export-review", action="store_true")

    def handle(self, *args, **options):
        if options["export_review"]:
            dataset = json.loads(CASES.read_text(encoding="utf-8"))
            modes = sorted({case["mode"] for case in dataset["cases"]})
            rubrics = {mode: make_rubric(mode, use_config=False) for mode in modes}
            packet = {
                "dataset_version": dataset["version"],
                "rubrics": {
                    mode: {"version": rubric["version"], **rubric_payload(rubric)}
                    for mode, rubric in rubrics.items()
                },
                "cases": [
                    {
                        key: case[key]
                        for key in ("id", "mode", "question", "answer", "source", "concept")
                        if key in case
                    }
                    for case in dataset["cases"]
                ],
            }
            self.stdout.write(json.dumps(packet, indent=2))
            return
        provider, model, runs = (options[key] for key in ("provider", "model", "runs"))
        if not 1 <= runs <= 5:
            raise CommandError("--runs must be between 1 and 5.")
        if provider in {"openai", "gemini"}:
            model = model or settings.ANALYSIS_MODEL
            if not model or not getattr(settings, f"{provider.upper()}_API_KEY"):
                raise CommandError("Set the selected provider's key and a model before running.")
        try:
            dataset = json.loads(CASES.read_text(encoding="utf-8"))
            reviews = read_reviews(options["reviews"], dataset)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise CommandError("The dataset or reviews file is invalid.") from exc
        report = benchmark(dataset, provider=provider, model=model, runs=runs, reviews=reviews)
        self.stdout.write(json.dumps(report, sort_keys=True))
