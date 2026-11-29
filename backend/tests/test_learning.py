import json
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.db import transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.ai_services import providers
from apps.feedback.models import AnswerEvaluation, EvaluationStatus
from apps.interviews.models import (
    InterviewAnswer,
    InterviewConfiguration,
    InterviewQuestion,
    InterviewSession,
    InterviewState,
    SessionStatus,
)
from apps.interviews.services import finish
from apps.jobs.models import JobDescription
from apps.knowledge.models import KnowledgeChunk, KnowledgeDocument
from apps.learning.models import LearningPlan, UserSkillProgress
from apps.learning.tasks import dispatch_learning_plans, process_learning_plan
from apps.resumes.models import Resume
from tests.test_interviews import hosted, make_user, signed_in
from tests.test_phase3 import send

pytestmark = pytest.mark.django_db


@pytest.fixture
def learner(django_user_model):
    user = make_user(django_user_model)
    return signed_in(user), user


@pytest.fixture
def evidence_chunk():
    call_command("seed_knowledge", sync=True, verbosity=0)
    return KnowledgeChunk.objects.get(document__key="python-generators")


def request(client, method, path, values=None, expected=200):
    response = (
        client.get(f"/api/v1/learning/{path}/")
        if method == "get"
        else send(client, method, f"learning/{path}", values)
    )
    assert response.status_code == expected, response.data
    return response.json()


def new_plan(client, **values):
    return request(client, "post", "plans", {"duration_days": 7, **values}, 201)


def skills_by_key(client):
    return {row["key"]: row for row in request(client, "get", "progress")["skills"]}


def recs(client, plan_id):
    return {
        row["skill"]["key"]: row
        for row in request(client, "get", f"plans/{plan_id}/recommendations")
    }


def store_assessment(
    user,
    chunk,
    value,
    *,
    session=None,
    status=SessionStatus.COMPLETED,
    difficulty="intermediate",
    version="rubric-v1",
    result_status=EvaluationStatus.SCORED,
    follow_up=None,
):
    if not session:
        now = timezone.now()
        session = InterviewSession.objects.create(
            owner=user,
            status=status,
            started_at=now - timedelta(minutes=3),
            ended_at=now if status == SessionStatus.COMPLETED else None,
        )
        InterviewConfiguration.objects.create(
            session=session,
            job_role="Python Engineer",
            interview_type="technical",
            difficulty=difficulty,
            duration_minutes=10,
            question_count=5,
            token_budget=0,
            provider="local",
            knowledge_topic="python",
        )
        InterviewState.objects.create(session=session, remaining=timedelta(minutes=5))
    position = session.questions.count() + 1
    question = InterviewQuestion.objects.create(
        session=session,
        position=position,
        digest=str(position),
        source="local",
        prompt="How would you verify that a Python generator is exhausted?",
        follow_up_to=follow_up,
    )
    answer = InterviewAnswer.objects.create(question=question, text="PRIVATE_FICTIONAL_ANSWER")
    scored = result_status == EvaluationStatus.SCORED
    findings = (
        [
            {
                "dimension": "correctness",
                "concept": "generator",
                "citation": {"chunk_id": str(chunk.pk)},
            }
        ]
        if chunk
        else []
    )
    return AnswerEvaluation.objects.create(
        answer=answer,
        rubric={"key": "technical", "version": version},
        prompt_version="fixture-v1",
        provider="local",
        model_identifier="fixture",
        status=result_status,
        aggregate_score=Decimal(value * 25) if scored else None,
        result={
            "dimensions": [{"key": "correctness", "score": value}],
            "correct_concepts": findings if value >= 3 else [],
            "missing_or_incorrect_concepts": findings if value < 3 else [],
        },
    )


def job_for(user):
    return JobDescription.objects.create(
        owner=user,
        digest="b" * 64,
        status="completed",
        text="PRIVATE_JOB_REQUIREMENTS",
        extracted=[
            {"category": "required_skills", "value": "Python generators"},
            {"category": "preferred_skills", "value": "Django ORM"},
        ],
    )


@pytest.mark.parametrize("duration", [7, 14, 30])
def test_new_user_plan_has_daily_tasks_and_assessment_labels(learner, duration):
    client, _ = learner
    empty = request(client, "get", "progress")
    assert len(empty["topics"]) >= 9
    assert all(item["samples"] == 0 and item["average"] is None for item in empty["skills"])
    plan = new_plan(client, duration_days=duration, target_role="Python engineer")
    tasks = request(client, "get", f"plans/{plan['id']}/tasks")
    assert len(tasks) == duration
    assert [item["day"] for item in tasks] == list(range(1, duration + 1))
    assert tasks[0]["scheduled_for"] == plan["starts_on"]
    assert tasks[-1]["scheduled_for"] == plan["ends_on"]
    assert plan["coaching_status"] == "disabled"
    recommendations = recs(client, plan["id"])
    assert all(row["assessment_state"] == "insufficient_data" for row in recommendations.values())
    assert all(row["practice_question"].endswith("?") for row in recommendations.values())
    assert not UserSkillProgress.objects.exists()


def test_taxonomy_prerequisites_role_and_verified_resume_signals(learner, evidence_chunk):
    client, user = learner
    taxonomy = request(client, "get", "taxonomy")
    skills = {item["key"]: item for item in taxonomy["skills"]}
    assert set(skills["django-orm"]["prerequisites"]) == {"django-basics", "sql-basics"}
    job = job_for(user)
    resume = Resume.objects.create(
        owner=user,
        digest="c" * 64,
        status="completed",
        file_type="pdf",
        document=b"fixture",
        source_text="Built a prototype with Python generators.",
        corrections=[
            {
                "category": "technical_skills",
                "value": "Python generators",
                "evidence": {
                    "quote": "Python generators",
                    "start": 23,
                    "end": 40,
                },
            },
            {"category": "technical_skills", "value": "Django ORM", "evidence": None},
        ],
    )
    plan = new_plan(
        client,
        target_role="Python Backend Engineer",
        resume_id=str(resume.pk),
        job_description_id=str(job.pk),
    )
    rows = recs(client, plan["id"])
    python = rows["python-generators"]
    assert python["evidence"]["job_description_id"] == str(job.pk)
    assert python["evidence"]["resume_revision"] == resume.revision
    assert python["evidence"]["priority_factors"]["required_skill"] == 60
    assert rows["django-orm"]["evidence"]["resume_id"] is None
    assert python["resource"]["key"] == evidence_chunk.document.key
    assert python["resource"]["current"] is True
    tasks = request(client, "get", f"plans/{plan['id']}/tasks")
    assert tasks[0]["skill"] == skills["python-basics"]["label"]
    assert tasks[0]["kind"] == "prerequisite"
    assert tasks[1]["skill"] == skills["python-generators"]["label"]
    assert tasks[1]["kind"] == "assessment"


def test_partial_ungrounded_active_and_repeated_turns_are_not_extra_samples(
    learner,
    evidence_chunk,
):
    client, user = learner
    review = store_assessment(user, evidence_chunk, 1)
    session = review.answer.question.session
    store_assessment(user, evidence_chunk, 1, session=session)
    store_assessment(user, evidence_chunk, 1, session=session, follow_up=review.answer.question)
    store_assessment(user, evidence_chunk, 1, result_status=EvaluationStatus.PARTIAL)
    store_assessment(user, evidence_chunk, 1, status=SessionStatus.IN_PROGRESS)
    store_assessment(user, None, 1)
    output = skills_by_key(client)["python-generators"]
    assert output["assessment_state"] == "insufficient_data"
    assert output["samples"] == 1 and output["average"] == 25
    assert len(output["observations"][0]["evaluation_ids"]) == 2


def test_conflicting_comparable_results_and_incompatible_cohorts(learner, evidence_chunk):
    client, user = learner
    store_assessment(user, evidence_chunk, 1)
    store_assessment(user, evidence_chunk, 4)
    mixed = skills_by_key(client)["python-generators"]
    assert mixed["assessment_state"] == "mixed" and mixed["samples"] == 2
    assert mixed["weak_sessions"] == mixed["strong_sessions"] == 1
    store_assessment(user, evidence_chunk, 0, version="rubric-v2", difficulty="advanced")
    latest = skills_by_key(client)["python-generators"]
    assert latest["assessment_state"] == "insufficient_data" and latest["samples"] == 1
    assert latest["other_cohort_sessions"] == 2
    assert latest["cohort"]["rubric_version"] == "rubric-v2"


def test_interview_completion_refreshes_active_plan_preserving_completed_tasks(
    learner,
    evidence_chunk,
):
    client, user = learner
    job = job_for(user)
    store_assessment(user, evidence_chunk, 1)
    plan = new_plan(client, duration_days=14, job_description_id=str(job.pk))
    plan_path = f"plans/{plan['id']}"
    assert recs(client, plan["id"])["python-generators"]["assessment_state"] == "insufficient_data"
    day_one = client.get(f"/api/v1/learning/{plan_path}/tasks/?day=1")
    assert day_one.status_code == 200 and len(day_one.json()) == 1
    first = day_one.json()[0]
    completed = request(client, "patch", f"{plan_path}/tasks/{first['id']}", {"completed": True})
    assert completed["completed_at"]
    latest = store_assessment(user, evidence_chunk, 1, status=SessionStatus.IN_PROGRESS)
    session = latest.answer.question.session
    with transaction.atomic():
        finish(session, session.runtime, SessionStatus.COMPLETED, "question_limit", timezone.now())
    assert request(client, "get", plan_path)["needs_refresh"]
    dispatch_learning_plans.run()
    updated = request(client, "get", plan_path)
    assert not updated["needs_refresh"] and updated["revision"] == 2
    assert updated["completed_tasks"] == 1
    tasks = request(client, "get", f"{plan_path}/tasks")
    assert (tasks[0]["id"], tasks[0]["completed_at"]) == (first["id"], completed["completed_at"])
    status = recs(client, plan["id"])["python-generators"]
    assert status["assessment_state"] == "demonstrated_weakness"
    assert status["evidence"]["progress"]["samples"] == 2
    assert len([item for item in tasks if item["kind"] == "review"]) >= 2
    again = request(client, "post", f"{plan_path}/refresh", {})
    assert again["revision"] == updated["revision"]
    assert request(client, "get", f"{plan_path}/tasks") == tasks


def test_plan_permissions_idempotency_and_archive(learner, django_user_model):
    client, user = learner
    other_user = make_user(django_user_model, "other")
    other = signed_in(other_user)
    plan = new_plan(client)
    plan_path = f"plans/{plan['id']}"
    assert request(client, "post", "plans", {"duration_days": 7})["id"] == plan["id"]
    assert APIClient().get("/api/v1/learning/progress/").status_code == 401
    for url in (plan_path, f"{plan_path}/tasks", f"{plan_path}/recommendations"):
        request(other, "get", url, expected=404)
    request(other, "post", f"{plan_path}/refresh", {}, expected=404)
    task = request(client, "get", f"{plan_path}/tasks")[0]
    request(other, "patch", f"{plan_path}/tasks/{task['id']}", {"completed": True}, 404)
    assert request(other, "get", "plans")["results"] == []
    foreign_job = job_for(other_user)
    request(
        client,
        "post",
        "plans",
        {"duration_days": 7, "job_description_id": str(foreign_job.pk)},
        404,
    )
    new_plan(client, duration_days=30)
    assert LearningPlan.objects.filter(owner=user, active=True).count() == 1
    request(client, "patch", f"{plan_path}/tasks/{task['id']}", {"completed": True}, 409)


@pytest.mark.parametrize("valid", [True, False])
def test_hosted_coaching_uses_controlled_inputs_and_never_changes_plan(
    learner, settings, monkeypatch, valid
):
    client, user = learner
    first = job_for(user)
    hosted(settings)
    calls = []

    def respond(model, serialized, schema, **options):
        calls.append(1)
        assert options["max_output_tokens"] == 550 and options["timeout"] == 10
        assert "PRIVATE_JOB_REQUIREMENTS" not in serialized
        assert "PRIVATE_ROLE_TEXT" not in serialized and str(user.pk) not in serialized
        payload = json.loads(serialized)
        skill = payload["focus"][0]["skill"]
        coaching = {
            "skill": skill,
            "explanation": "An example helps you check your reasoning.",
            "activity": "Write a small example and compare two approaches."
            if valid
            else "Read https://example.invalid for the solution.",
        }
        return providers.Completion(json.dumps({"items": [coaching]}), 80, 40)

    monkeypatch.setattr(providers, "openai", respond)
    plan = new_plan(
        client,
        allow_external_ai=True,
        target_role="PRIVATE_ROLE_TEXT",
        job_description_id=str(first.pk),
    )
    assert plan["coaching_status"] == "queued"
    initial = recs(client, plan["id"])
    process_learning_plan.run(plan["id"])
    process_learning_plan.run(plan["id"])
    assert len(calls) == 1
    latest = request(client, "get", f"plans/{plan['id']}")
    assert latest["coaching_status"] == ("ready" if valid else "unavailable")
    refreshed = recs(client, plan["id"])
    assert any(item["coaching"] for item in refreshed.values()) == valid
    assert {key: row["priority"] for key, row in initial.items()} == {
        key: row["priority"] for key, row in refreshed.items()
    }


def test_erased_interview_clears_derived_progress_and_recommendation_evidence(
    learner,
    evidence_chunk,
):
    client, user = learner
    assessment = store_assessment(user, evidence_chunk, 1)
    store_assessment(user, evidence_chunk, 1)
    plan = new_plan(client, job_description_id=str(job_for(user).pk))
    assert UserSkillProgress.objects.get().assessment_state == "demonstrated_weakness"
    session_id = assessment.answer.question.session_id
    assert send(client, "delete", f"interviews/{session_id}").status_code == 204
    assert not UserSkillProgress.objects.exists()
    row = recs(client, plan["id"])["python-generators"]
    assert row["assessment_state"] == "insufficient_data" and row["evidence"] is None
    dispatch_learning_plans.run()
    assert skills_by_key(client)["python-generators"]["samples"] == 1


def test_retired_sources_disappear_and_personal_erasure_removes_learning(learner, evidence_chunk):
    client, user = learner
    store_assessment(user, evidence_chunk, 1)
    plan = new_plan(client, job_description_id=str(job_for(user).pk))
    assert recs(client, plan["id"])["python-generators"]["resource"]
    KnowledgeDocument.objects.filter(pk=evidence_chunk.document_id).update(is_current=False)
    assert recs(client, plan["id"])["python-generators"]["resource"] is None
    assert skills_by_key(client)["python-generators"]["samples"] == 0
    response = send(client, "delete", "me/personal-data", {"confirmation": "delete-personal-data"})
    assert response.status_code == 202
    assert not LearningPlan.objects.filter(owner=user).exists()
    assert not UserSkillProgress.objects.filter(owner=user).exists()
