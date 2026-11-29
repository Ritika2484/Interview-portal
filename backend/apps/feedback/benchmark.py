import json
from collections import defaultdict
from pathlib import Path
from statistics import median

from django.core.management.base import CommandError

from apps.ai_services.providers import AnalysisError, structured_output
from apps.interviews.grounding import Grounding
from apps.knowledge.retrieval import Hit, assemble, published_chunks

from . import evaluator
from .rubrics import make_rubric

CASES = Path(__file__).with_name("benchmark") / "cases.json"


def case_context(case):
    if not case.get("source"):
        return None
    chunks = published_chunks().filter(document__key=case["source"], document__version="1")
    hits = [Hit(chunk) for chunk in chunks.select_related("document").order_by("position")[:3]]
    context = assemble(hits)
    if not context:
        raise CommandError(f"Starter source {case['source']} version 1 must be current.")
    return Grounding(hits, context, case["concept"])


def reference(case, rubric):
    keys = [item["key"] for item in rubric["dimensions"]]
    return {
        "ratings": dict(zip(keys, case["ratings"], strict=True)),
        "facts": {case["concept"]: case["fact_status"]} if case.get("concept") else {},
    }


def read_reviews(path, dataset):
    if not path:
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if (
        data["dataset_version"] != dataset["version"]
        or len(set(data["reviewer_ids"])) < 2
        or set(data["cases"]) != {case["id"] for case in dataset["cases"]}
    ):
        raise CommandError("Reviews must name two independent reviewers and cover this dataset.")
    for case in dataset["cases"]:
        item = data["cases"][case["id"]]
        expected = reference(case, make_rubric(case["mode"], use_config=False))
        if (
            set(item["ratings"]) != set(expected["ratings"])
            or any(
                value is not None and (type(value) is not int or not 0 <= value <= 4)
                for value in item["ratings"].values()
            )
            or set(item["facts"]) != set(expected["facts"])
            or set(item["facts"].values()) - {"correct", "incorrect", "missing"}
        ):
            raise CommandError(f"Invalid review for case {case['id']}.")
    return data["cases"]


def fixture_response(case, rubric, ground):
    # Golden-fixture replay exercises the schema and guards. It is not a judge.
    quote = case["answer"][:200].strip()
    ratings = [
        {"key": item["key"], "value": value, "answer_quote": quote if value else ""}
        for item, value in zip(rubric["dimensions"], case["ratings"], strict=True)
    ]
    findings = []
    if ground:
        source = ground.context[0]
        findings = [
            {
                "dimension": item["key"],
                "concept": case["concept"],
                "status": case["fact_status"],
                "answer_quote": "" if case["fact_status"] == "missing" else quote,
                "evidence_id": source["id"],
                "evidence_quote": source["text"][:220].strip(),
            }
            for item in rubric["dimensions"]
            if item["needs_source"]
        ]
    return evaluator.RubricOutput.model_validate(
        {"ratings": ratings, "findings": findings}
    ).model_dump()


def prediction(case, rubric, ground, provider, model):
    if provider == "fixture":
        return fixture_response(case, rubric, ground)
    if provider == "local":
        return None
    return structured_output(
        provider,
        model,
        evaluator.RubricOutput,
        {
            "type": case["mode"],
            "question": case["question"],
            "answer": case["answer"],
            "rubric": evaluator.rubric_payload(rubric),
            "shared_evidence": ground.context if ground else [],
        },
        lambda usage: None,
        system=evaluator.SYSTEM,
        max_output_tokens=evaluator.OUTPUT_LIMIT,
        timeout=8,
    )


def benchmark(dataset, *, provider, model, runs, reviews):
    deltas, all_scores = [], defaultdict(list)
    facts_expected = facts_checked = facts_correct = attempted = verified = failures = count = 0
    for case in dataset["cases"]:
        rubric = make_rubric(case["mode"], use_config=False)
        ground = case_context(case)
        answer = case["answer"]
        expected = reviews.get(case["id"]) or reference(case, rubric)
        for _ in range(runs):
            count += 1
            facts_expected += len(expected["facts"])
            try:
                raw = prediction(case, rubric, ground, provider, model)
                attempted += len(raw["findings"]) if raw else 0
                outcome = evaluator.evaluate_result(raw, rubric, answer, answer, ground)
            except (AnalysisError, evaluator.InvalidEvidence):
                failures += 1
                continue
            if outcome.score is not None:
                all_scores[case["id"]].append(float(outcome.score))
            for dimension in outcome.result["dimensions"]:
                target = expected["ratings"][dimension["key"]]
                if dimension["score"] is not None and target is not None:
                    deltas.append(abs(dimension["score"] - target))
            findings = [
                *outcome.result["correct_concepts"],
                *outcome.result["missing_or_incorrect_concepts"],
            ]
            stored = {str(hit.chunk.pk): hit.chunk.text for hit in ground.hits} if ground else {}
            verified += sum(
                item["citation"]["quote"] in stored.get(item["citation"]["chunk_id"], "")
                for item in findings
            )
            for concept, target in expected["facts"].items():
                judgments = {item["status"] for item in findings if item["concept"] == concept}
                if judgments:
                    facts_checked += 1
                    facts_correct += judgments == {target}
    ranges = [
        max(scores) - min(scores)
        for scores in all_scores.values()
        if len(scores) == runs and runs > 1
    ]
    replay = provider == "fixture"
    return {
        "dataset_version": dataset["version"],
        "cases": len(dataset["cases"]),
        "runs_per_case": runs,
        "provider": provider,
        "model": model,
        "prompt_version": evaluator.PROMPT_VERSION,
        "rubric_versions": {
            mode: make_rubric(mode, use_config=False)["version"]
            for mode in sorted({case["mode"] for case in dataset["cases"]})
        },
        "reference_review": "external_review_attested" if reviews else dataset["review_status"],
        "scope": "fixture_replay" if replay else "evaluation_run",
        "scored_runs": sum(map(len, all_scores.values())),
        "evaluation_runs": count,
        "failed_runs": failures,
        "fully_scored_repeat_cases": len(ranges),
        "median_repeated_score_range": median(ranges) if ranges else None,
        "reference_dimension_pairs": len(deltas),
        "reference_dimension_mae_0_to_4": round(sum(deltas) / len(deltas), 4) if deltas else None,
        "factual_label_accuracy": round(facts_correct / facts_checked, 4)
        if facts_checked
        else None,
        "factual_labels_checked": facts_checked,
        "factual_labels_expected": facts_expected,
        "verified_citations": verified,
        "attempted_citations": attempted,
        "citation_correctness": round(verified / attempted, 4) if attempted else None,
    }
