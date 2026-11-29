import json
import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta

from billiard.exceptions import SoftTimeLimitExceeded
from celery import shared_task
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from pydantic import BaseModel

from apps.ai_services.providers import AnalysisError, structured_output
from apps.feedback import evaluator
from apps.feedback.evaluator import InvalidEvidence, Outcome, RubricOutput
from apps.feedback.models import AnswerEvaluation
from apps.feedback.rubrics import make_rubric

from .grounding import (
    EVIDENCE_RULE,
    RAG_BYTES,
    TECHNICAL_TYPES,
    evidence_for,
)
from .intelligence import (
    OUTPUT_LIMIT,
    PRIVATE_MATERIAL,
    QUESTION_SYSTEM,
    QuestionOutput,
    local_assessment,
    local_question,
    provider_payload,
    safe_text,
    token_reservation,
)
from .models import (
    InterviewAnswer,
    InterviewConfiguration,
    InterviewQuestion,
    InterviewState,
    SessionStatus,
)
from .services import (
    TERMINAL,
    answer_for,
    expire_session,
    expired,
    finish,
    latest_question,
    locked_session,
    question_digest,
    redundant,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Work:
    lease: uuid.UUID
    configuration: InterviewConfiguration
    question: InterviewQuestion | None
    answer: InterviewAnswer | None
    stage: str
    position: int
    previous: list[str]
    follow_up: bool
    schema: type[BaseModel]
    system: str
    payload: dict
    call_provider: bool
    fallback_reason: str
    rubric: dict
    retry_reservation: int


@shared_task(ignore_result=True)
def dispatch_interviews():
    now = timezone.now()
    expired_ids = list(
        InterviewState.objects.filter(
            session__status=SessionStatus.IN_PROGRESS,
            deadline__lte=now,
        )
        .order_by("deadline")
        .values_list("session_id", flat=True)[:50]
    )
    for session_id in expired_ids:
        expire_session(session_id)
    with transaction.atomic():
        ids = list(
            InterviewState.objects.select_for_update(of=("self",), skip_locked=True)
            .filter(
                session__status=SessionStatus.IN_PROGRESS,
                needs_work=True,
                deadline__gt=now,
            )
            .filter(Q(dispatch_after__isnull=True) | Q(dispatch_after__lte=now))
            .filter(Q(lease_until__isnull=True) | Q(lease_until__lte=now))
            .order_by(F("dispatch_after").asc(nulls_first=True), "session_id")
            .values_list("session_id", flat=True)[:20]
        )
        InterviewState.objects.filter(session_id__in=ids).update(
            dispatch_after=now + timedelta(seconds=30)
        )
    for session_id in ids:
        process_interview.delay(str(session_id))


@transaction.atomic
def claim_work(session_id):
    session = locked_session(session_id)
    if not session or session.status != SessionStatus.IN_PROGRESS:
        return None
    now = timezone.now()
    runtime = session.runtime
    if expired(session, runtime, now):
        finish(session, runtime, SessionStatus.COMPLETED, "time_limit", now)
        return None
    if not runtime.needs_work or (runtime.lease_until and runtime.lease_until > now):
        return None
    if runtime.lease_id:
        runtime.interrupted_attempts += 1
        if runtime.interrupted_attempts >= 2:
            finish(session, runtime, SessionStatus.FAILED, "processing_interrupted", now)
            return None
    configuration = session.configuration
    question = latest_question(session)
    answer = answer_for(question)
    if question and not answer:
        runtime.needs_work = False
        runtime.lease_until = runtime.lease_id = None
        runtime.save()
        return None
    position = (question.position if question else 0) + 1
    assessment = answer is not None and answer.assessment is None
    if position > configuration.question_count and not assessment:
        finish(session, runtime, SessionStatus.COMPLETED, "question_limit", now)
        return None
    stage = "assessment" if assessment else "question"
    technical = configuration.interview_type in TECHNICAL_TYPES
    rubric = {}
    schema, system = QuestionOutput, QUESTION_SYSTEM + (EVIDENCE_RULE if technical else "")
    if assessment:
        schema, system = RubricOutput, evaluator.SYSTEM
        rubric = configuration.evaluation_rubric or make_rubric(
            configuration.interview_type, use_config=False
        )
        if not configuration.evaluation_rubric:
            configuration.evaluation_rubric = rubric
            configuration.save(update_fields=["evaluation_rubric", "updated_at"])
    follow_up = bool(
        not assessment
        and question
        and not question.follow_up_to_id
        and answer.assessment["needs_detail"]
    )
    previous = list(session.questions.values_list("prompt", flat=True)) if not assessment else []
    payload = provider_payload(
        configuration,
        stage,
        question=question,
        answer=answer,
        previous=previous,
        follow_up=follow_up,
    )
    extra = RAG_BYTES if technical else 0
    if assessment:
        rubric_data = evaluator.rubric_payload(rubric)
        extra += len(json.dumps({"rubric": rubric_data}, ensure_ascii=False).encode()) + 2
    reservation = token_reservation(
        schema,
        system,
        payload,
        extra_bytes=extra,
        output_limit=evaluator.OUTPUT_LIMIT if assessment else OUTPUT_LIMIT,
    )
    if assessment:
        payload["rubric"] = rubric_data
    call_provider = False
    retry_reservation = 0
    reason = "local_mode"
    if configuration.provider != "local":
        if assessment and not payload["answer"]:
            reason = "no_usable_answer"
        elif reservation is None:
            reason = "input_limit"
        elif runtime.reserved_tokens + reservation > configuration.token_budget:
            reason = "token_budget"
        else:
            call_provider = True
            reason = ""
            runtime.reserved_tokens += reservation
            if assessment and runtime.reserved_tokens + reservation <= configuration.token_budget:
                retry_reservation = reservation
                runtime.reserved_tokens += retry_reservation
    runtime.lease_id = uuid.uuid4()
    runtime.lease_until = now + timedelta(seconds=60)
    runtime.save()
    return Work(
        runtime.lease_id,
        configuration,
        question,
        answer,
        stage,
        position,
        previous,
        follow_up,
        schema,
        system,
        payload,
        call_provider,
        reason,
        rubric,
        retry_reservation,
    )


def decide(work, usage):
    result = None
    reason = work.fallback_reason
    technical = work.configuration.interview_type in TECHNICAL_TYPES
    ground = evidence_for(work) if technical else None
    context = ground.context if ground else []
    assessment = work.stage == "assessment"
    if work.call_provider and not (technical and assessment and not context):
        payload = {**work.payload, "shared_evidence": context} if context else work.payload
        try:
            result = structured_output(
                work.configuration.provider,
                work.configuration.provider_model,
                work.schema,
                payload,
                usage.append,
                system=work.system,
                **(
                    {
                        "max_output_tokens": evaluator.OUTPUT_LIMIT,
                        "attempts": 2 if work.retry_reservation else 1,
                        "timeout": 8,
                    }
                    if assessment
                    else {"max_output_tokens": OUTPUT_LIMIT}
                ),
            )
        except AnalysisError as exc:
            reason = str(exc)
        except SoftTimeLimitExceeded:
            reason = "AI_PROVIDER_TIMEOUT"
    if assessment:
        args = (work.rubric, work.answer.text, work.payload["answer"], ground)
        try:
            return evaluator.evaluate_result(result, *args, reason=reason), reason
        except InvalidEvidence as exc:
            reason = str(exc)
            return evaluator.evaluate_result(None, *args, reason=reason), reason
    included = {item["id"] for item in context}
    citations = (
        [hit.citation() for hit in ground.hits if str(hit.chunk.id) in included] if ground else []
    )
    if result:
        prompt = safe_text(result["prompt"], 700)
        if (
            len(prompt) >= 12
            and prompt.endswith("?")
            and prompt.count("?") == 1
            and not PRIVATE_MATERIAL.search(prompt)
            and not redundant(prompt, work.previous)
        ):
            return (prompt, work.follow_up, "ai", citations), ""
        reason = "UNUSABLE_AI_QUESTION"
    prompt, follow_up = local_question(
        work.configuration, work.position, work.previous, work.follow_up
    )
    if ground and citations and not follow_up:
        instruction = prompt.split("?")[-1].strip()
        grounded = f"How would you apply {ground.focus} to a problem in this role? {instruction}"
        if not redundant(grounded, work.previous):
            return (grounded, False, "local", citations), reason
    return (prompt, follow_up, "local", []), reason


@transaction.atomic
def commit_result(session_id, work, result, reason, usage):
    session = locked_session(session_id)
    if not session or session.status in TERMINAL:
        return
    runtime, now = session.runtime, timezone.now()
    if runtime.lease_id != work.lease:
        return
    runtime.provider_usage = [*runtime.provider_usage, *usage]
    if reason and reason not in {"local_mode", "token_budget", "input_limit", "no_usable_answer"}:
        runtime.last_provider_error = reason
    if expired(session, runtime, now):
        finish(session, runtime, SessionStatus.COMPLETED, "time_limit", now)
        return
    runtime.lease_id = runtime.lease_until = runtime.dispatch_after = None
    runtime.interrupted_attempts = 0
    if work.stage == "assessment":
        if work.retry_reservation and len(usage) < 2:
            runtime.reserved_tokens -= work.retry_reservation
        save_evaluation(work, result, reason, usage)
        work.answer.save(update_fields=["assessment", "updated_at"])
        if work.question.position == work.configuration.question_count:
            finish(session, runtime, SessionStatus.COMPLETED, "question_limit", now)
            return
    else:
        prompt, follow_up, source, citations = result
        InterviewQuestion.objects.create(
            session=session,
            position=work.position,
            prompt=prompt,
            digest=question_digest(prompt),
            follow_up_to=work.question if follow_up else None,
            source=source,
            citations=citations,
        )
        runtime.needs_work = False
    runtime.save()


def save_evaluation(work, outcome: Outcome, reason, usage):
    configuration = work.configuration
    result = outcome.result
    AnswerEvaluation.objects.create(
        answer=work.answer,
        rubric=work.rubric,
        prompt_version=evaluator.PROMPT_VERSION,
        provider=configuration.provider,
        model_identifier=configuration.provider_model or "local-coaching-v1",
        status=outcome.status,
        aggregate_score=outcome.score,
        retrieved_sources=outcome.retrieved_sources,
        result=result,
        attempts=usage,
    )
    technical = configuration.interview_type in TECHNICAL_TYPES
    score = round(outcome.score) if outcome.score is not None else None
    fallback = local_assessment(work.answer.text, reason)
    feedback = result["suggestions"][0] if result["suggestions"] else fallback["feedback"]
    if technical and score is None:
        feedback = "Insufficient verified evidence to score technical accuracy. " + feedback
    work.answer.assessment = {
        **fallback,
        "score": score,
        "source": "ai" if score is not None else "local",
        "feedback": feedback,
        "needs_detail": result["needs_detail"],
        "evidence_status": (
            ("grounded" if score is not None else "insufficient_evidence")
            if technical
            else "not_applicable"
        ),
        "citations": result["citations"],
        "learning_resources": result["learning_resources"],
    }


@shared_task(ignore_result=True, acks_late=True, soft_time_limit=30, time_limit=45)
def process_interview(session_id):
    work = claim_work(session_id)
    if not work:
        return
    usage = []
    try:
        result, reason = decide(work, usage)
    except Exception:
        # A repeated interruption is handled by the lease. Never log prompts or answers.
        logger.error("interview_processing_failed")
        return
    commit_result(session_id, work, result, reason, usage)
