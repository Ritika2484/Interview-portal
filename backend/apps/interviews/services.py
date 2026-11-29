import hashlib
import math
import re
from datetime import timedelta
from difflib import SequenceMatcher

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.accounts.errors import AccountError
from apps.accounts.services import locked_session_user
from apps.feedback.rubrics import make_rubric
from apps.jobs.models import JobDescription
from apps.resumes.models import Resume

from .models import (
    InterviewAnswer,
    InterviewConfiguration,
    InterviewSession,
    InterviewState,
    InterviewSummary,
    InterviewType,
    OrchestrationMode,
    SessionStatus,
)
from .orchestration.policy import snapshot_policy

TERMINAL = {SessionStatus.COMPLETED, SessionStatus.CANCELLED, SessionStatus.FAILED}
TRANSITIONS = {
    "start": {SessionStatus.CREATED: SessionStatus.IN_PROGRESS},
    "pause": {SessionStatus.IN_PROGRESS: SessionStatus.PAUSED},
    "resume": {SessionStatus.PAUSED: SessionStatus.IN_PROGRESS},
    "cancel": {
        status: SessionStatus.CANCELLED
        for status in (SessionStatus.CREATED, SessionStatus.PAUSED, SessionStatus.IN_PROGRESS)
    },
}


def selected_context(findings, categories):
    priorities = {name: rank for rank, name in enumerate(categories)}
    relevant = sorted(
        (item for item in findings if item["category"] in priorities),
        key=lambda item: priorities[item["category"]],
    )
    return [
        {"category": item["category"], "value": item["value"][:240], "source": item["source"]}
        for item in relevant[:24]
    ]


@transaction.atomic
def create_session(request, data):
    from .orchestration.planning import preferences

    owner = locked_session_user(request)
    data = data.copy()
    resume_id = data.pop("resume_id", None)
    job_id = data.pop("job_description_id", None)
    allow_external = data.pop("allow_external_ai", False)
    if InterviewSession.objects.filter(owner=owner).count() >= 50:
        raise AccountError(
            "Delete an older interview before creating another.", "INTERVIEW_LIMIT", 409
        )
    resume = (
        get_object_or_404(Resume.objects.defer("document"), owner=owner, pk=resume_id)
        if resume_id
        else None
    )
    job = (
        get_object_or_404(JobDescription.objects.defer("text"), owner=owner, pk=job_id)
        if job_id
        else None
    )
    if resume and (resume.status != "completed" or resume.corrections is None):
        raise AccountError(
            "Complete and review the resume before using it.", "RESUME_NOT_REVIEWED", 409
        )
    if job and job.status != "completed":
        raise AccountError("Wait for job analysis to complete.", "ANALYSIS_NOT_READY", 409)
    if data["interview_type"] in {InterviewType.RESUME, InterviewType.PROJECT} and not (
        resume and resume.corrections
    ):
        raise AccountError("Choose a resume with approved findings.", "REVIEWED_RESUME_REQUIRED")
    if data["interview_type"] == InterviewType.PROJECT and not any(
        item["category"] == "projects" for item in resume.corrections
    ):
        raise AccountError("Choose a resume with a reviewed project.", "REVIEWED_PROJECT_REQUIRED")
    provider = settings.ANALYSIS_PROVIDER if allow_external else "local"
    model_name = settings.ANALYSIS_MODEL if allow_external else ""
    if allow_external and (
        not model_name
        or len(model_name) > 120
        or not {"openai": settings.OPENAI_API_KEY, "gemini": settings.GEMINI_API_KEY}.get(provider)
    ):
        raise AccountError("Hosted interviews are unavailable.", "AI_NOT_CONFIGURED", 503)
    adaptive = data.get("orchestration") == OrchestrationMode.LANGGRAPH
    session = InterviewSession.objects.create(owner=owner, resume=resume, job_description=job)
    resume_categories = (
        ("projects", "work_experience")
        if data["interview_type"] == InterviewType.PROJECT
        else ("work_experience", "projects")
    )
    InterviewConfiguration.objects.create(
        session=session,
        resume_revision=resume.revision if resume else None,
        provider=provider,
        provider_model=model_name,
        evaluation_rubric=make_rubric(data["interview_type"]),
        orchestration_policy=snapshot_policy() if adaptive else {},
        context={
            **({"preferences": preferences(getattr(owner, "profile", None))} if adaptive else {}),
            "resume": selected_context(
                resume.corrections,
                (
                    *resume_categories,
                    "technical_skills",
                    "tools_and_technologies",
                    "soft_skills",
                    "education",
                    "certifications",
                ),
            )
            if resume
            else [],
            "job": selected_context(
                job.extracted,
                (
                    "title",
                    "required_skills",
                    "preferred_skills",
                    "responsibilities",
                    "experience_requirements",
                ),
            )
            if job
            else [],
        },
        **data,
    )
    InterviewState.objects.create(
        session=session, remaining=timedelta(minutes=data["duration_minutes"])
    )
    return session


def locked_session(session_id, **filters):
    return InterviewSession.objects.select_for_update().filter(pk=session_id, **filters).first()


def lock_interviews_for_erasure(**filters):
    # Cascades must acquire session locks before touching child rows used by a worker.
    list(
        InterviewSession.objects.filter(**filters)
        .order_by("pk")
        .select_for_update()
        .values_list("pk", flat=True)
    )


def latest_question(session):
    return session.questions.select_related("answer").order_by("-position").first()


def answer_for(question):
    return getattr(question, "answer", None)


def remaining_time(runtime, now):
    return max(timedelta(), runtime.deadline - now) if runtime.deadline else runtime.remaining


def remaining_seconds(runtime, now):
    return math.ceil(remaining_time(runtime, now).total_seconds())


def finish(session, runtime, status, reason, now):
    session.status = status
    session.ended_at = now
    session.save(update_fields=["status", "ended_at", "updated_at"])
    runtime.remaining = remaining_time(runtime, now)
    runtime.deadline = runtime.dispatch_after = runtime.lease_id = runtime.lease_until = None
    runtime.needs_work = False
    runtime.graph_report_pending = (
        session.configuration.orchestration == OrchestrationMode.LANGGRAPH
    )
    if runtime.graph_report_pending:
        runtime.interrupted_attempts = 0
    runtime.save()
    answers = list(
        InterviewAnswer.objects.filter(question__session=session).values_list(
            "assessment", flat=True
        )
    )
    assessments = [result for result in answers if result is not None]
    scores = [result["score"] for result in assessments if result["source"] == "ai"]
    InterviewSummary.objects.create(
        session=session,
        reason=reason,
        questions_asked=session.questions.count(),
        answers_submitted=len(answers),
        answers_assessed=len(assessments),
        ai_scored_count=len(scores),
        average_ai_score=round(sum(scores) / len(scores), 2) if scores else None,
    )
    if status == SessionStatus.COMPLETED:
        from apps.learning.services import mark_refresh

        mark_refresh(session.owner_id)


def expired(session, runtime, now):
    return session.status == SessionStatus.IN_PROGRESS and runtime.deadline <= now


@transaction.atomic
def expire_session(session_id):
    session = locked_session(session_id)
    if session and expired(session, session.runtime, now := timezone.now()):
        finish(session, session.runtime, SessionStatus.COMPLETED, "time_limit", now)


def reject_expired(session, runtime, now):
    if expired(session, runtime, now):
        raise AccountError("This interview has reached its time limit.", "INTERVIEW_EXPIRED", 409)


@transaction.atomic
def change_status(request, session_id, action):
    owner = locked_session_user(request)
    session = locked_session(session_id, owner=owner)
    if not session:
        raise AccountError("Resource not found.", "NOT_FOUND", 404)
    runtime, now = session.runtime, timezone.now()
    reject_expired(session, runtime, now)
    target = TRANSITIONS[action].get(session.status)
    if not target:
        raise AccountError(
            "This action is unavailable in the current state.", "INVALID_TRANSITION", 409
        )
    if action == "cancel":
        finish(session, runtime, target, "cancelled", now)
        return session
    if action == "pause":
        runtime.remaining = remaining_time(runtime, now)
        runtime.deadline = None
    else:
        runtime.deadline = now + runtime.remaining
        runtime.dispatch_after = None
        if action == "start":
            runtime.needs_work = True
            session.started_at = now
    session.status = target
    session.save(update_fields=["status", "started_at", "updated_at"])
    runtime.save()
    return session


def ensure_accepting_answer(session, question):
    runtime = session.runtime
    reject_expired(session, runtime, timezone.now())
    if (
        session.status != SessionStatus.IN_PROGRESS
        or runtime.needs_work
        or latest_question(session) != question
    ):
        raise AccountError("This question is not accepting answers.", "INVALID_ANSWER_STATE", 409)


def submit_answer_locked(session, question, text):
    existing = answer_for(question)
    if existing:
        if existing.text != text:
            raise AccountError(
                "An answer was already submitted for this question.", "ANSWER_EXISTS", 409
            )
        return existing, False
    ensure_accepting_answer(session, question)
    runtime = session.runtime
    answer = InterviewAnswer.objects.create(question=question, text=text)
    runtime.needs_work = True
    runtime.dispatch_after = None
    runtime.save(update_fields=["needs_work", "dispatch_after", "updated_at"])
    return answer, True


@transaction.atomic
def submit_answer(request, session_id, question_id, text):
    owner = locked_session_user(request)
    session = locked_session(session_id, owner=owner)
    if not session:
        raise AccountError("Resource not found.", "NOT_FOUND", 404)
    question = get_object_or_404(session.questions.select_related("answer"), pk=question_id)
    return submit_answer_locked(session, question, text)


def normalized_question(prompt):
    return " ".join(re.findall(r"\w+", prompt.casefold()))


def question_digest(prompt):
    return hashlib.sha256(normalized_question(prompt).encode()).hexdigest()


def redundant(prompt, earlier):
    normalized = normalized_question(prompt)
    return not normalized or any(
        SequenceMatcher(None, normalized, normalized_question(previous)).ratio() >= 0.86
        for previous in earlier
    )
