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
from apps.knowledge.retrieval import verified_citations

from .grounding import (
    ASSESSMENT_RULE,
    EVIDENCE_RULE,
    RAG_BYTES,
    TECHNICAL_TYPES,
    GroundedAssessment,
    evidence_for,
)
from .intelligence import (
    ASSESSMENT_SYSTEM,
    OUTPUT_LIMIT,
    PRIVATE_MATERIAL,
    QUESTION_SYSTEM,
    AssessmentOutput,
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
    schema, system = (
        (AssessmentOutput, ASSESSMENT_SYSTEM) if assessment else (QuestionOutput, QUESTION_SYSTEM)
    )
    if technical:
        if assessment:
            schema, system = GroundedAssessment, system + ASSESSMENT_RULE
        else:
            system += EVIDENCE_RULE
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
    reservation = token_reservation(
        schema, system, payload, extra_bytes=RAG_BYTES if technical else 0
    )
    call_provider = False
    reason = "local_mode"
    if configuration.provider != "local":
        if reservation is None:
            reason = "input_limit"
        elif runtime.reserved_tokens + reservation > configuration.token_budget:
            reason = "token_budget"
        else:
            call_provider = True
            reason = ""
            runtime.reserved_tokens += reservation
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
                max_output_tokens=OUTPUT_LIMIT,
            )
        except AnalysisError as exc:
            reason = str(exc)
        except SoftTimeLimitExceeded:
            reason = "AI_PROVIDER_TIMEOUT"
    if assessment:
        citation_fields = {
            "evidence_status": "insufficient_evidence" if technical else "not_applicable",
            "citations": [],
            "learning_resources": ground.resources() if ground else [],
        }
        if result:
            citations = (
                verified_citations(result["citations"], context, ground.hits)
                if ground and not result["insufficient_evidence"] and result["score"] is not None
                else []
            )
            feedback = (
                "Compare your reasoning with the cited evidence and explain one concrete step."
                if technical
                else safe_text(result["feedback"])
            )
            if feedback and not PRIVATE_MATERIAL.search(feedback) and (not technical or citations):
                if citations:
                    citation_fields.update(evidence_status="grounded", citations=citations)
                return {
                    **citation_fields,
                    "score": result["score"],
                    "feedback": feedback,
                    "needs_detail": result["needs_detail"],
                    "source": "ai",
                    "reason": "",
                }, ""
            if not technical:
                reason = "UNSAFE_AI_RESPONSE"
        fallback = local_assessment(work.answer.text, reason)
        if technical:
            fallback["feedback"] = (
                "Insufficient verified evidence to score technical accuracy. "
                + (fallback["feedback"])
            )
        return {**fallback, **citation_fields}, reason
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
    if reason and reason not in {"local_mode", "token_budget", "input_limit"}:
        runtime.last_provider_error = reason
    if expired(session, runtime, now):
        finish(session, runtime, SessionStatus.COMPLETED, "time_limit", now)
        return
    runtime.lease_id = runtime.lease_until = runtime.dispatch_after = None
    runtime.interrupted_attempts = 0
    if work.stage == "assessment":
        work.answer.assessment = result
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
