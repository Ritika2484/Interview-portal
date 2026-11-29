import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from django.db import close_old_connections
from django.utils import timezone
from rest_framework.test import APIClient

from apps.ai_services import providers
from apps.interviews.intelligence import local_question
from apps.interviews.models import (
    InterviewAnswer,
    InterviewQuestion,
    InterviewSession,
    InterviewState,
)
from apps.interviews.tasks import (
    claim_work,
    commit_result,
    decide,
    dispatch_interviews,
    process_interview,
)
from apps.jobs.models import JobDescription
from apps.resumes.models import Resume
from tests.test_authentication import PASSWORD, login
from tests.test_phase3 import send

pytestmark = pytest.mark.django_db
CONFIG = {
    "job_role": "Backend Engineer",
    "interview_type": "technical",
    "difficulty": "intermediate",
    "duration_minutes": 10,
    "question_count": 2,
}


def make_user(django_user_model, identifier="candidate"):
    return django_user_model.objects.create_user(
        f"{identifier}@example.invalid", PASSWORD, email_verified_at=timezone.now()
    )


def signed_in(user):
    client = APIClient(enforce_csrf_checks=True)
    login(client, user)
    return client


@pytest.fixture
def candidate(django_user_model):
    user = make_user(django_user_model)
    return signed_in(user), user


def create(client, **overrides):
    response = send(client, "post", "interviews", {**CONFIG, **overrides})
    assert response.status_code == 201, response.data
    return response.json()["id"]


def get(client, session_id, suffix=""):
    response = client.get(f"/api/v1/interviews/{session_id}/{suffix}")
    assert response.status_code == 200, response.data
    return response.json()


def action(client, session_id, action_name, expected):
    response = send(client, "post", f"interviews/{session_id}/{action_name}", {})
    assert response.status_code == expected, response.data
    return response.json()


def submit(client, session_id, question_id, text):
    return send(
        client, "post", f"interviews/{session_id}/questions/{question_id}/answers", {"text": text}
    )


def begin(client, session_id):
    assert action(client, session_id, "start", 202)["processing"]
    process_interview.run(session_id)
    return get(client, session_id)["current_question"]


def source_models(user):
    correction = {
        "category": "projects",
        "value": "Budget tracker",
        "source": "user",
        "evidence": None,
    }
    resume = Resume.objects.create(
        owner=user,
        digest="a" * 64,
        file_type="pdf",
        status="completed",
        revision=2,
        document=b"private blob",
        source_text="Private original",
        corrections=[correction],
    )
    job = JobDescription.objects.create(
        owner=user,
        digest="b" * 64,
        status="completed",
        text="Private job body",
        extracted=[
            {
                "category": "required_skills",
                "value": "PostgreSQL",
                "source": "local",
                "evidence": None,
            }
        ],
    )
    return resume, job


def test_full_lifecycle_pause_replay_follow_up_and_summary(candidate):
    client, _ = candidate
    session_id = create(client)
    assert get(client, session_id)["status"] == "created"
    action(client, session_id, "pause", 409)
    action(client, session_id, "resume", 409)
    assert client.get(f"/api/v1/interviews/{session_id}/summary/").status_code == 409
    question = begin(client, session_id)
    assert question["position"] == 1
    assert set(question) == {"id", "position", "prompt", "source", "follow_up_to", "created_at"}
    action(client, session_id, "start", 409)
    paused = action(client, session_id, "pause", 200)
    assert paused["status"] == "paused" and paused["current_question"] is None
    assert get(client, session_id)["remaining_seconds"] == paused["remaining_seconds"]
    assert submit(client, session_id, question["id"], "I tested it.").status_code == 409
    assert action(client, session_id, "resume", 200)["current_question"]["id"] == question["id"]
    accepted = submit(client, session_id, question["id"], "I tested it.")
    assert accepted.status_code == 202
    duplicate = submit(client, session_id, question["id"], "I tested it.")
    assert duplicate.status_code == 200 and duplicate.json()["id"] == accepted.json()["id"]
    assert submit(client, session_id, question["id"], "A different answer").status_code == 409
    assert get(client, session_id)["current_question"] is None
    process_interview.run(session_id)
    assert get(client, session_id, "history/")[0]["assessment"] is None
    process_interview.run(session_id)
    second = get(client, session_id)["current_question"]
    assert second["follow_up_to"] == question["id"] and second["position"] == 2
    assert submit(client, session_id, second["id"], "I added regression tests.").status_code == 202
    process_interview.run(session_id)
    process_interview.run(session_id)
    assert get(client, session_id)["status"] == "completed"
    assert submit(client, session_id, second["id"], "I added regression tests.").status_code == 200
    terminal = get(client, session_id, "summary/")
    assert (terminal["reason"], terminal["questions_asked"], terminal["answers_assessed"]) == (
        "question_limit",
        2,
        2,
    )
    assert terminal["average_ai_score"] is None
    assert get(client, session_id, "history/")[0]["assessment"]["source"] == "local"
    action(client, session_id, "resume", 409)
    action(client, session_id, "cancel", 409)


@pytest.mark.parametrize(
    "kind", ["technical", "behavioral", "hr", "resume_based", "project_based", "system_design"]
)
def test_supported_types_and_reviewed_context(candidate, kind):
    client, user = candidate
    resume, job = source_models(user)
    session_id = create(
        client,
        interview_type=kind,
        resume_id=str(resume.pk),
        job_description_id=str(job.pk),
        difficulty="advanced",
    )
    question = begin(client, session_id)
    if kind == "project_based":
        assert "Budget tracker" in question["prompt"]
    assert question["prompt"] and "trade-offs" in question["prompt"]
    configuration = get(client, session_id)["configuration"]
    assert configuration["resume_revision"] == 2
    assert "context" not in configuration
    resume.corrections = []
    resume.save(update_fields=["corrections"])
    assert (
        InterviewSession.objects.get(pk=session_id).configuration.context["resume"][0]["value"]
        == "Budget tracker"
    )


def test_validation_requires_approved_resume_and_limits(candidate):
    client, user = candidate
    assert send(client, "post", "interviews", {**CONFIG, "question_count": 21}).status_code == 400
    assert send(client, "post", "interviews", {**CONFIG, "token_budget": 48001}).status_code == 400
    assert send(client, "post", "interviews", {**CONFIG, "duration_minutes": 0}).status_code == 400
    assert (
        send(
            client, "post", "interviews", {**CONFIG, "interview_type": "project_based"}
        ).status_code
        == 400
    )
    resume, _ = source_models(user)
    resume.corrections = None
    resume.save(update_fields=["corrections"])
    response = send(client, "post", "interviews", {**CONFIG, "resume_id": str(resume.pk)})
    assert response.status_code == 409 and response.json()["code"] == "RESUME_NOT_REVIEWED"


def test_local_questions_remain_distinct_at_the_maximum_budget(candidate):
    client, _ = candidate
    session_id = create(client, question_count=20, difficulty="beginner")
    configuration = InterviewSession.objects.get(pk=session_id).configuration
    prompts = []
    for position in range(1, 21):
        prompt, follow_up = local_question(configuration, position, prompts)
        assert not follow_up and "basic steps" in prompt
        prompts.append(prompt)
    assert len(set(prompts)) == 20


def test_dispatch_cooldown_and_pause_during_worker_claim(candidate, monkeypatch):
    client, _ = candidate
    session_id = create(client)
    action(client, session_id, "start", 202)
    queued = []
    monkeypatch.setattr(process_interview, "delay", queued.append)
    dispatch_interviews.run()
    dispatch_interviews.run()
    assert queued == [session_id]
    work = claim_work(session_id)
    assert work and claim_work(session_id) is None
    action(client, session_id, "pause", 200)
    result, reason = decide(work, [])
    commit_result(session_id, work, result, reason, [])
    assert get(client, session_id)["current_question"] is None
    resumed = action(client, session_id, "resume", 200)
    assert resumed["current_question"]["position"] == 1


def test_question_from_another_session_is_rejected(candidate):
    client, _ = candidate
    first, second = create(client), create(client)
    question = begin(client, first)
    begin(client, second)
    assert submit(client, second, question["id"], "Wrong session").status_code == 404
    assert InterviewAnswer.objects.count() == 0


def test_deadline_fences_worker_and_retains_submitted_answer(candidate):
    client, _ = candidate
    session_id = create(client)
    question = begin(client, session_id)
    assert submit(client, session_id, question["id"], "A timely answer").status_code == 202
    work = claim_work(session_id)
    InterviewState.objects.filter(session_id=session_id).update(
        deadline=timezone.now() - timedelta(seconds=1)
    )
    dispatch_interviews.run()
    result, reason = decide(work, [])
    commit_result(session_id, work, result, reason, [])
    assert get(client, session_id)["status"] == "completed"
    summary = get(client, session_id, "summary/")
    assert summary["reason"] == "time_limit" and summary["answers_submitted"] == 1
    history = get(client, session_id, "history/")
    assert history[0]["answer"]["text"] == "A timely answer" and history[0]["assessment"] is None


def test_expired_session_rejects_new_answers_and_cancel_preserves_history(candidate):
    client, _ = candidate
    session_id = create(client)
    question = begin(client, session_id)
    InterviewState.objects.filter(session_id=session_id).update(
        deadline=timezone.now() - timedelta(seconds=1)
    )
    response = submit(client, session_id, question["id"], "Too late")
    assert response.status_code == 409 and response.json()["code"] == "INTERVIEW_EXPIRED"
    assert get(client, session_id)["status"] == "completed"
    assert get(client, session_id, "summary/")["answers_submitted"] == 0
    session_id = create(client)
    question = begin(client, session_id)
    assert submit(client, session_id, question["id"], "Kept in history").status_code == 202
    assert action(client, session_id, "cancel", 200)["status"] == "cancelled"
    process_interview.run(session_id)
    assert get(client, session_id, "history/")[0]["answer"]["text"] == "Kept in history"


def test_two_interrupted_workers_move_session_to_failed(candidate):
    client, _ = candidate
    session_id = create(client)
    action(client, session_id, "start", 202)
    original = claim_work(session_id)
    InterviewState.objects.filter(session_id=session_id).update(
        lease_until=timezone.now() - timedelta(seconds=1)
    )
    replacement = claim_work(session_id)
    assert replacement.lease != original.lease
    result, reason = decide(original, [])
    commit_result(session_id, original, result, reason, [])
    assert not InterviewQuestion.objects.filter(session_id=session_id).exists()
    InterviewState.objects.filter(session_id=session_id).update(
        lease_until=timezone.now() - timedelta(seconds=1)
    )
    assert claim_work(session_id) is None
    assert get(client, session_id)["status"] == "failed"
    assert get(client, session_id, "summary/")["reason"] == "processing_interrupted"


def hosted(settings):
    settings.ANALYSIS_PROVIDER = "openai"
    settings.ANALYSIS_MODEL = "test-model"
    settings.OPENAI_API_KEY = "test-key"


def test_hosted_generation_assessment_redaction_and_duplicate_fallback(
    candidate, settings, monkeypatch
):
    hosted(settings)
    client, user = candidate
    resume, job = source_models(user)
    session_id = create(
        client,
        interview_type="behavioral",
        allow_external_ai=True,
        resume_id=str(resume.pk),
        job_description_id=str(job.pk),
    )
    calls = []

    def respond(model, document, schema, *, system, max_output_tokens, timeout=15):
        assert model == "test-model" and system
        assert "Private original" not in document and "Private job body" not in document
        assert (
            str(user.pk) not in document
            and user.email not in document
            and "candidate@private.invalid" not in document
        )
        payload = json.loads(document)
        calls.append(payload)
        if "ratings" in schema["properties"]:
            assert max_output_tokens == 1500 and timeout == 8
            result = {
                "ratings": [
                    {
                        "key": item["key"],
                        "value": 2 if item["key"] == "relevance" else 3,
                        "answer_quote": "migration" if len(calls) == 2 else "I timed each stage",
                    }
                    for item in payload["rubric"]["criteria"]
                ],
                "findings": [],
            }
        else:
            assert max_output_tokens == 512
            assert any(item["value"] == "PostgreSQL" for item in payload["job"])
            result = {"prompt": "How would you make a PostgreSQL schema safe to migrate?"}
        return providers.Completion(json.dumps(result), 100, 25)

    monkeypatch.setattr(providers, "openai", respond)
    first = begin(client, session_id)
    assert first["source"] == "ai"
    assert (
        submit(
            client,
            session_id,
            first["id"],
            "Email candidate@private.invalid. I tested the migration.",
        ).status_code
        == 202
    )
    process_interview.run(session_id)
    process_interview.run(session_id)
    second = get(client, session_id)["current_question"]
    assert second["source"] == "local" and first["prompt"] != second["prompt"]
    assert calls[2]["follow_up"] is True
    assert (
        submit(client, session_id, second["id"], "I timed each stage on a copy.").status_code == 202
    )
    process_interview.run(session_id)
    summary = get(client, session_id, "summary/")
    assert summary["ai_scored_count"] == 1 and summary["average_ai_score"] == 70
    state = InterviewState.objects.get(session_id=session_id)
    assert 0 < state.reserved_tokens <= 24000
    assert len(state.provider_usage) == 4


@pytest.mark.parametrize("error", ["invalid", "unavailable", "budget"])
def test_worker_fallback_keeps_answers_and_respects_budget(candidate, settings, monkeypatch, error):
    hosted(settings)
    client, _ = candidate
    session_id = create(
        client,
        question_count=1,
        allow_external_ai=True,
        token_budget=1 if error == "budget" else 24000,
    )
    calls = []

    def respond(*args, **kwargs):
        calls.append(1)
        if error == "unavailable":
            raise providers.AnalysisError("AI_PROVIDER_UNAVAILABLE", retryable=True)
        return providers.Completion('{"wrong": true}', 100, 1)

    monkeypatch.setattr(providers, "openai", respond)
    question = begin(client, session_id)
    assert question["source"] == "local"
    assert submit(client, session_id, question["id"], "Preserve this answer.").status_code == 202
    process_interview.run(session_id)
    assert get(client, session_id)["status"] == "completed"
    history = get(client, session_id, "history/")
    assert history[0]["answer"]["text"] == "Preserve this answer."
    assert history[0]["assessment"]["score"] is None
    assert len(calls) == (0 if error == "budget" else 1)


def test_ownership_csrf_and_source_erasure(candidate, django_user_model):
    client, user = candidate
    other = signed_in(make_user(django_user_model, "other"))
    resume, job = source_models(user)
    assert (
        send(other, "post", "interviews", {**CONFIG, "resume_id": str(resume.pk)}).status_code
        == 404
    )
    assert (
        send(other, "post", "interviews", {**CONFIG, "job_description_id": str(job.pk)}).status_code
        == 404
    )
    session_id = create(client, resume_id=str(resume.pk))
    question = begin(client, session_id)
    assert APIClient().get(f"/api/v1/interviews/{session_id}/").status_code == 401
    path = f"/api/v1/interviews/{session_id}/questions/{question['id']}/answers/"
    assert client.post(path, {"text": "Missing CSRF"}, format="json").status_code == 403
    assert other.get(f"/api/v1/interviews/{session_id}/").status_code == 404
    assert other.get(f"/api/v1/interviews/{session_id}/history/").status_code == 404
    action(other, session_id, "cancel", 404)
    assert submit(other, session_id, question["id"], "Foreign answer").status_code == 404
    assert submit(client, session_id, question["id"], "Private answer").status_code == 202
    work = claim_work(session_id)
    result, reason = decide(work, [])
    assert send(client, "delete", f"resumes/{resume.pk}").status_code == 204
    commit_result(session_id, work, result, reason, [])
    assert not InterviewSession.objects.filter(pk=session_id).exists()
    assert not InterviewAnswer.objects.filter(question_id=question["id"]).exists()
    unlinked = create(client)
    assert (
        send(
            client, "delete", "me/personal-data", {"confirmation": "delete-personal-data"}
        ).status_code
        == 202
    )
    assert not InterviewSession.objects.filter(pk=unlinked).exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_answers_and_worker_claims_advance_once(django_user_model):
    user = make_user(django_user_model)
    first, second = signed_in(user), signed_in(user)
    session_id = create(first, question_count=1)
    action(first, session_id, "start", 202)
    gate = Barrier(2)

    def race(fn):
        close_old_connections()
        try:
            gate.wait(timeout=5)
            return fn()
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(race, lambda: process_interview.run(session_id)) for _ in range(2)
        ]
        for future in futures:
            future.result(timeout=15)
    question = get(first, session_id)["current_question"]
    assert InterviewQuestion.objects.filter(session_id=session_id).count() == 1

    def send_answer(client, text):
        return submit(client, session_id, question["id"], text).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(race, lambda client=client, text=text: send_answer(client, text))
            for client, text in ((first, "First"), (second, "Second"))
        ]
        assert sorted(future.result(timeout=15) for future in futures) == [202, 409]
    assert InterviewAnswer.objects.filter(question__session_id=session_id).count() == 1
    process_interview.run(session_id)
    assert get(first, session_id, "summary/")["answers_submitted"] == 1
