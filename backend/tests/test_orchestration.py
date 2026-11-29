import json
from datetime import timedelta
from decimal import Decimal
from statistics import median
from time import perf_counter

import pytest
from django.core.management import call_command
from django.utils import timezone
from pydantic import ValidationError
from rest_framework.test import APIClient

from apps.ai_services import providers
from apps.feedback.models import AnswerEvaluation
from apps.interviews.models import InterviewCheckpoint, InterviewQuestion, InterviewState
from apps.interviews.orchestration import workflow
from apps.interviews.orchestration.planning import next_difficulty
from apps.interviews.orchestration.policy import MAX_TRANSITIONS
from apps.interviews.orchestration.state import GraphState
from apps.interviews.tasks import (
    claim_work,
    commit_result,
    dispatch_graph_reports,
    process_graph_report,
    process_interview,
)
from apps.jobs.models import JobDescription
from apps.knowledge.models import KnowledgeDocument
from apps.knowledge.retrieval import infer_topic
from tests.test_interviews import (
    action,
    begin,
    create,
    get,
    hosted,
    make_user,
    signed_in,
    source_models,
    submit,
)
from tests.test_phase3 import send

pytestmark = pytest.mark.django_db


def setup(django_user_model, **fields):
    user = make_user(django_user_model)
    client = signed_in(user)
    return client, create(client, orchestration="langgraph", **fields), user


def report(client, session):
    return get(client, session, "orchestration/")


def accept(client, session, question, text="I tested it."):
    assert submit(client, session, question["id"], text).status_code == 202
    process_interview.run(session)


def expired_lease(session):
    InterviewState.objects.filter(session_id=session).update(
        lease_until=timezone.now() - timedelta(seconds=1)
    )


def configure_provider(settings, cap=500000, pricing="1,2"):
    hosted(settings)
    settings.ANALYSIS_USD_PER_MILLION = pricing
    settings.INTERVIEW_GRAPH_MAX_COST_MICROS = cap


def recorded_nodes(session, key):
    return [
        item["node"]
        for item in InterviewCheckpoint.objects.get(session_id=session, operation=key).trace
    ]


def test_graph_planning_pause_resume_review_and_report(django_user_model):
    call_command("seed_knowledge", sync=True)
    owner = make_user(django_user_model)
    client = signed_in(owner)
    resume, job = source_models(owner)
    session = create(
        client,
        orchestration="langgraph",
        question_count=1,
        knowledge_topic="python",
        resume_id=str(resume.pk),
        job_description_id=str(job.pk),
    )
    pending = report(client, session)
    assert pending["report_status"] == "active" and pending["report"] is None
    question = begin(client, session)
    assert (
        question["planned_topic"] == "python" and question["planned_difficulty"] == "intermediate"
    )
    assert "generator" in question["prompt"].lower()
    assert recorded_nodes(session, "question:1") == [
        "profile",
        "plan",
        "supervisor",
        "retrieval",
        "question",
    ]
    checkpoint = InterviewCheckpoint.objects.get(session_id=session, operation="question:1")
    assert checkpoint.state["profile"]["has_resume"] and checkpoint.state["profile"]["has_job"]
    assert "Budget tracker" not in json.dumps(checkpoint.state)
    assert checkpoint.state["source_ids"]
    assert report(client, session)["topic_distribution"] == [{"topic": "python", "planned": 1}]
    assert action(client, session, "pause", 200)["status"] == "paused"
    process_interview.run(session)
    assert InterviewQuestion.objects.count() == 1
    assert action(client, session, "resume", 200)["current_question"]["id"] == question["id"]
    accept(client, session, question, "A Python generator suspends at yield.")
    assert report(client, session)["report_status"] == "pending"
    evaluation = AnswerEvaluation.objects.get()
    assert recorded_nodes(session, f"answer:{evaluation.answer_id}") == [
        "supervisor",
        "retrieval",
        "evaluation",
    ]
    dispatch_graph_reports.run()
    data = report(client, session)
    assert data["report_status"] == "ready"
    assert recorded_nodes(session, "report") == ["report", "learning"]
    assert data["report"]["topic_coverage"] == [{"topic": "python", "planned": 1, "asked": 1}]
    assert data["report"]["feedback"]["evaluated_answers"] == 1
    assert data["report"]["learning_plan"][0]["observations"] == 0
    process_graph_report.run(session)
    assert InterviewCheckpoint.objects.filter(operation="report").count() == 1
    other = signed_in(make_user(django_user_model, "other"))
    path = f"/api/v1/interviews/{session}/orchestration/"
    assert APIClient().get(path).status_code == 401 and other.get(path).status_code == 404
    assert send(client, "delete", f"interviews/{session}").status_code == 204
    assert not InterviewCheckpoint.objects.exists()


def test_followup_is_targeted_and_respects_session_coverage(
    django_user_model, settings, monkeypatch
):
    configure_provider(settings)
    calls = []

    def respond(model, document, schema, **options):
        payload = json.loads(document)
        if "ratings" in schema["properties"]:
            result = {
                "ratings": [
                    {
                        "key": item["key"],
                        "value": 1 if item["key"] == "outcomes" else 3,
                        "answer_quote": payload["answer"],
                    }
                    for item in payload["rubric"]["criteria"]
                ],
                "findings": [],
            }
        else:
            calls.append(payload)
            # Reject a duplicate so the existing question service uses the targeted local fallback.
            result = {"prompt": "How did you manage two competing deadlines on the same project?"}
        return providers.Completion(json.dumps(result), 100, 25)

    monkeypatch.setattr(providers, "openai", respond)
    client, session, _ = setup(
        django_user_model,
        question_count=6,
        interview_type="behavioral",
        allow_external_ai=True,
        token_budget=48000,
    )
    question = begin(client, session)
    observed = []
    for position in range(1, 7):
        observed.append(question)
        accept(client, session, question, "I asked my lead to compare timelines for the release.")
        if position < 6:
            process_interview.run(session)
            question = get(client, session)["current_question"]
    assert sum(question["follow_up_to"] is not None for question in observed) == 2
    assert observed[1]["follow_up_to"] == observed[0]["id"]
    assert "observe the result" in observed[1]["prompt"]
    assert "followup" in recorded_nodes(session, "question:2")
    assert calls[1]["interview_plan"]["target_dimension"] == "outcomes"
    assert not calls[2]["follow_up"] and "previous_answer" not in calls[2]
    assert len({item["prompt"] for item in observed}) == 6
    process_graph_report.run(session)
    output = report(client, session)["report"]
    assert output["follow_ups"] == 2
    assert any(task["focus"] == "Outcome explanation" for task in output["learning_plan"])


@pytest.mark.parametrize(
    ("scores", "expected"),
    [
        ([90, 82], "advanced"),
        ([30, 35], "beginner"),
        ([30, 72], "intermediate"),
        ([100], "intermediate"),
    ],
)
def test_adaptation_needs_two_consistent_scores(scores, expected):
    assert next_difficulty("intermediate", scores) == expected
    assert next_difficulty("advanced", [100, 100]) == "advanced"


@pytest.mark.parametrize("crash", ["after_result", "during_call", "after_plan"])
def test_checkpoint_recovery_fences_replay(django_user_model, settings, monkeypatch, crash):
    configure_provider(settings)
    calls = []

    def respond(*args, **kwargs):
        calls.append(1)
        if crash == "during_call":
            raise RuntimeError("simulated process interruption")
        return providers.Completion(
            '{"prompt":"How would you use a Python generator here?"}', 70, 18
        )

    monkeypatch.setattr(providers, "openai", respond)
    client, session, _ = setup(django_user_model, question_count=1, allow_external_ai=True)
    action(client, session, "start", 202)
    original = claim_work(session)
    original_invoke = workflow.Execution.save
    if crash == "after_plan":

        def stop_after_plan(self, state, node, started, reason):
            original_invoke(self, state, node, started, reason)
            if node == "plan":
                raise RuntimeError("worker stopped after plan")

        monkeypatch.setattr(workflow.Execution, "save", stop_after_plan)
    first_usage = []
    if crash == "after_result":
        first_result = workflow.run_turn(original, first_usage)
        assert not InterviewQuestion.objects.exists()
    else:
        with pytest.raises(RuntimeError):
            workflow.run_turn(original, first_usage)
    monkeypatch.setattr(workflow.Execution, "save", original_invoke)
    expired_lease(session)
    recovered = claim_work(session)
    usage = []
    result, reason, state = workflow.run_turn(recovered, usage)
    if crash == "after_result":
        assert (result, reason, state) == first_result and usage == first_usage
    if crash == "during_call":
        assert result[2] == "local" and reason == "graph_recovery"
    commit_result(session, original, result, reason, usage, graph=state)
    assert not InterviewQuestion.objects.exists()
    commit_result(session, recovered, result, reason, usage, graph=state)
    commit_result(session, recovered, result, reason, usage, graph=state)
    assert InterviewQuestion.objects.count() == 1 and len(calls) == 1
    assert recorded_nodes(session, "question:1").count("plan") == 1


@pytest.mark.parametrize(
    ("cap", "pricing", "tokens", "reason"),
    [
        (0, "1,2", 24000, "graph_cost_budget"),
        (1, "1,2", 24000, "graph_cost_budget"),
        (500000, "", 24000, "graph_unpriced_provider"),
        (500000, "1,2", 1, "token_budget"),
    ],
)
def test_budget_exhaustion_falls_back_before_provider(
    django_user_model, settings, monkeypatch, cap, pricing, tokens, reason
):
    configure_provider(settings, cap, pricing)
    monkeypatch.setattr(providers, "openai", lambda *a, **kw: pytest.fail("Provider called"))
    client, session, _ = setup(
        django_user_model, allow_external_ai=True, question_count=1, token_budget=tokens
    )
    question = begin(client, session)
    assert question["source"] == "local"
    checkpoint = InterviewCheckpoint.objects.get(session_id=session, operation="question:1")
    assert not checkpoint.effect_started and checkpoint.output["reason"] == reason
    assert report(client, session)["reserved_cost_micros"] <= cap


def test_checkpoint_rechecks_retired_sources_before_generation(django_user_model, monkeypatch):
    call_command("seed_knowledge", sync=True)
    client, session, _ = setup(django_user_model, question_count=1, knowledge_topic="python")
    action(client, session, "start", 202)
    work = claim_work(session)
    original = workflow.Execution.save

    def interrupt(self, state, node, started, reason):
        original(self, state, node, started, reason)
        if node == "retrieval":
            assert state.source_ids
            raise RuntimeError("interrupted after retrieval")

    monkeypatch.setattr(workflow.Execution, "save", interrupt)
    with pytest.raises(RuntimeError):
        workflow.run_turn(work, [])
    KnowledgeDocument.objects.filter(topic="python").update(is_current=False)
    expired_lease(session)
    monkeypatch.setattr(workflow.Execution, "save", original)
    result, _, _ = workflow.run_turn(claim_work(session), [])
    assert result[2] == "local" and not result[3]
    assert recorded_nodes(session, "question:1").count("retrieval") == 1


def test_invalid_provider_result_has_safe_question_and_report(
    django_user_model, settings, monkeypatch
):
    configure_provider(settings)
    monkeypatch.setattr(
        providers,
        "openai",
        lambda *a, **kw: providers.Completion('{"arbitrary_command":"never execute"}', 100, 10),
    )
    client, session, _ = setup(
        django_user_model, interview_type="hr", allow_external_ai=True, question_count=1
    )
    question = begin(client, session)
    assert question["source"] == "local" and "command" not in question["prompt"]
    accept(client, session, question)
    assert AnswerEvaluation.objects.get().aggregate_score is None
    assert all(
        "arbitrary_command" not in json.dumps(checkpoint.trace)
        for checkpoint in InterviewCheckpoint.objects.all()
    )
    process_graph_report.run(session)
    assert report(client, session)["report"]["feedback"]["scored_answers"] == 0


@pytest.mark.parametrize("limit", ["steps", "time"])
def test_graph_operation_limits_switch_to_local(django_user_model, settings, monkeypatch, limit):
    configure_provider(settings)
    monkeypatch.setattr(providers, "openai", lambda *a, **kw: pytest.fail("Provider called"))
    client, session, _ = setup(django_user_model, allow_external_ai=True, question_count=1)
    action(client, session, "start", 202)
    work = claim_work(session)
    if limit == "steps":
        state = GraphState(stage="question", cursor="profile", transitions=MAX_TRANSITIONS)
        InterviewCheckpoint.objects.create(
            session_id=session, operation="question:1", state=state.model_dump(mode="json")
        )
    else:
        monkeypatch.setattr(workflow, "TURN_TIMEOUT_SECONDS", -1)
    result, reason, state = workflow.run_turn(work, [])
    assert reason == "graph_limit" and result[2] == "local" and state.cursor == "done"
    assert state.transitions <= MAX_TRANSITIONS
    with pytest.raises(ValidationError):
        GraphState(stage="question", cursor="report")


def test_cancel_before_start_can_generate_report_without_question(django_user_model):
    client, session, _ = setup(django_user_model)
    action(client, session, "cancel", 200)
    assert report(client, session)["report_status"] == "pending"
    process_graph_report.run(session)
    data = report(client, session)["report"]
    assert data["completion_reason"] == "cancelled" and data["questions_asked"] == 0


def test_report_checkpoint_resumes_learning_without_regenerating_report(
    django_user_model, monkeypatch
):
    client, session, _ = setup(django_user_model)
    action(client, session, "cancel", 200)
    original = workflow.Execution.save

    def stop_after_report(self, state, node, started, reason):
        original(self, state, node, started, reason)
        if node == "report":
            raise RuntimeError("interrupted between report and learning")

    monkeypatch.setattr(workflow.Execution, "save", stop_after_report)
    with pytest.raises(RuntimeError):
        process_graph_report.run(session)
    assert report(client, session)["report_status"] == "pending"
    assert recorded_nodes(session, "report") == ["report"]
    expired_lease(session)
    monkeypatch.setattr(workflow.Execution, "save", original)
    process_graph_report.run(session)
    assert recorded_nodes(session, "report") == ["report", "learning"]
    assert report(client, session)["report_status"] == "ready"


def test_hosted_fixture_comparison_and_difficulty(django_user_model, settings, monkeypatch, capsys):
    configure_provider(settings)
    client = signed_in(make_user(django_user_model))
    rows = {}
    for mode in ("deterministic", "langgraph"):
        question_index = 0
        retry = True
        prompts = iter(
            [
                "How did you manage a deadline that conflicted with a release?",
                "What did you change after a teammate reviewed your proposal?",
                "Describe how you investigated a mistake during a handoff?",
            ]
        )

        def respond(model, document, schema, *, question_prompts=prompts, **options):
            nonlocal question_index, retry
            payload = json.loads(document)
            if "ratings" not in schema["properties"]:
                question_index += 1
                result = {"prompt": next(question_prompts)}
            else:
                if retry:
                    retry = False
                    raise providers.AnalysisError("AI_PROVIDER_UNAVAILABLE", retryable=True)
                result = {
                    "ratings": [
                        {"key": item["key"], "value": 4, "answer_quote": payload["answer"]}
                        for item in payload["rubric"]["criteria"]
                    ],
                    "findings": [],
                }
            return providers.Completion(json.dumps(result), 100, 40)

        monkeypatch.setattr(providers, "openai", respond)
        session = create(
            client,
            orchestration=mode,
            interview_type="behavioral",
            question_count=3,
            allow_external_ai=True,
            token_budget=48000,
        )
        question = begin(client, session)
        for turn in range(3):
            if turn == 2:
                assert question.get("planned_difficulty", "") == (
                    "advanced" if mode == "langgraph" else ""
                )
            accept(client, session, question, "I compared constraints and verified the result.")
            if turn < 2:
                process_interview.run(session)
                question = get(client, session)["current_question"]
        runtime = InterviewState.objects.get(session_id=session)
        estimated = sum(
            Decimal(item["estimated_cost_usd"])
            for item in runtime.provider_usage
            if item["estimated_cost_usd"] is not None
        )
        rows[mode] = {
            "questions": question_index,
            "status": get(client, session)["status"],
            "attempts": len(runtime.provider_usage),
            "estimated_usd": str(estimated),
        }
    with capsys.disabled():
        print("HOSTED FIXTURE BENCHMARK", json.dumps(rows, sort_keys=True))
    assert (
        rows["deterministic"]
        == rows["langgraph"]
        == {
            "questions": 3,
            "status": "completed",
            "attempts": 7,
            "estimated_usd": "0.00108",
        }
    )


def test_local_orchestration_comparison(django_user_model, capsys):
    call_command("seed_knowledge", sync=True)
    user = make_user(django_user_model)
    client = signed_in(user)
    job = JobDescription.objects.create(
        owner=user,
        text="Technologies required for this backend role.",
        status="completed",
        digest="a" * 64,
        extracted=[
            {"category": "required_skills", "value": value, "source": "local", "evidence": None}
            for value in ("Python", "Django", "SQL")
        ],
    )
    results = {}
    for mode in ("deterministic", "langgraph"):
        durations, coverages, duplicates = [], [], []
        for _ in range(3):
            session = create(
                client,
                orchestration=mode,
                question_count=3,
                job_description_id=str(job.pk),
                job_role="Backend engineer",
            )
            start = perf_counter()
            question = begin(client, session)
            topics, prompts = set(), []
            for turn in range(3):
                prompts.append(question["prompt"])
                if topic := infer_topic(question["prompt"]):
                    topics.add(topic)
                accept(
                    client,
                    session,
                    question,
                    "I would start with a small representative example, observe its effects, and "
                    "validate the result with an independent check against the requirement.",
                )
                if turn < 2:
                    process_interview.run(session)
                    question = get(client, session)["current_question"]
            durations.append(1000 * (perf_counter() - start))
            coverages.append(len(topics & {"python", "django", "sql"}))
            duplicates.append(len(prompts) - len(set(prompts)))
            assert get(client, session)["status"] == "completed"
            assert report(client, session)["reserved_cost_micros"] == 0
        results[mode] = {
            "completed": len(durations),
            "median_wall_ms": round(median(durations), 2),
            "median_relevant_topics": median(coverages),
            "duplicate_questions": sum(duplicates),
            "hosted_cost_usd": 0,
        }
    with capsys.disabled():
        print("ORCHESTRATION BENCHMARK", json.dumps(results, sort_keys=True))
    assert results["langgraph"]["median_relevant_topics"] == 3
    assert all(item["duplicate_questions"] == 0 for item in results.values())
