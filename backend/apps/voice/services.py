import hashlib
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.accounts.errors import AccountError
from apps.accounts.services import locked_session_user
from apps.common.erasure_journal import record_erasure
from apps.common.private_storage import StorageUnavailable, schedule_deletion, write_blob
from apps.interviews.models import InterviewQuestion
from apps.interviews.services import (
    answer_for,
    ensure_accepting_answer,
    locked_session,
    submit_answer_locked,
)

from .audio import AudioError, identify
from .models import VoiceStatus, VoiceTurn
from .policy import options

MAX_TAKES = 6


def visible_question(request, session_id, question_id):
    return get_object_or_404(
        InterviewQuestion.objects.select_related("session", "answer"),
        pk=question_id,
        session_id=session_id,
        session__owner=request.user,
    )


def lock_question(request, session_id, question_id):
    owner = locked_session_user(request)
    session = locked_session(session_id, owner=owner)
    if not session:
        raise AccountError("Resource not found.", "NOT_FOUND", 404)
    question = get_object_or_404(session.questions.select_related("answer"), pk=question_id)
    return session, question


def recordings(question):
    return question.recordings.defer("audio").exclude(status=VoiceStatus.DISCARDED)


@transaction.atomic
def ingest_recording(request, session_id, question_id, uploaded, metadata):
    session, question = lock_question(request, session_id, question_id)
    if uploaded.size > settings.VOICE_MAX_BYTES:
        raise AccountError("Recording exceeds the upload limit.", "AUDIO_TOO_LARGE", 413)
    data = uploaded.read(settings.VOICE_MAX_BYTES + 1)
    if len(data) > settings.VOICE_MAX_BYTES:
        raise AccountError("Recording exceeds the upload limit.", "AUDIO_TOO_LARGE", 413)
    try:
        mime = identify(data, uploaded.content_type)
    except AudioError as exc:
        raise AccountError("Submit supported, nonempty audio.", str(exc)) from None
    digest = hashlib.sha256(data).hexdigest()
    prior = question.recordings.defer("audio")
    existing = prior.filter(upload_id=metadata["upload_id"]).first()
    if existing and existing.digest != digest:
        raise AccountError(
            "Use a new upload ID for a different recording.", "UPLOAD_ID_REUSED", 409
        )
    existing = existing or prior.filter(digest=digest).first()
    if existing:
        if existing.status == VoiceStatus.DISCARDED:
            raise AccountError("That recording was discarded.", "AUDIO_DISCARDED", 410)
        return existing, False
    policy = options()
    if not policy["transcription_enabled"]:
        raise AccountError("Transcription is unavailable.", "VOICE_PROVIDER_DISABLED", 503)
    if not metadata["consent"] or metadata["policy_version"] != policy["policy_version"]:
        raise AccountError(
            "Review and accept the current audio policy.", "VOICE_CONSENT_REQUIRED", 409
        )
    if answer_for(question):
        raise AccountError("An answer is already submitted.", "ANSWER_EXISTS", 409)
    ensure_accepting_answer(session, question)
    if recordings(question).exists():
        raise AccountError(
            "Discard the current recording before replacing it.", "VOICE_EXISTS", 409
        )
    if prior.count() >= MAX_TAKES:
        raise AccountError("Recording limit reached for this turn.", "VOICE_TAKE_LIMIT", 409)
    now = timezone.now()
    try:
        inline, key = write_blob("voice", data)
    except StorageUnavailable:
        raise AccountError("Upload storage is unavailable.", "STORAGE_UNAVAILABLE", 503) from None
    return VoiceTurn.objects.create(
        question=question,
        upload_id=metadata["upload_id"],
        mime_type=mime,
        digest=digest,
        audio=inline,
        audio_key=key,
        policy_version=policy["policy_version"],
        transcription_provider=policy["transcription_provider"],
        transcription_model=settings.VOICE_STT_MODEL,
        language=metadata.get("language", settings.VOICE_STT_LANGUAGE),
        audio_expires_at=now + timedelta(hours=policy["audio_retention_hours"]),
        draft_expires_at=now + timedelta(hours=policy["draft_retention_hours"]),
    ), True


def locked_recording(question, recording_id):
    return get_object_or_404(recordings(question).select_for_update(), pk=recording_id)


def require_review(turn):
    if turn.status != VoiceStatus.REVIEW or turn.draft_expires_at <= timezone.now():
        raise AccountError("A reviewable transcript is unavailable.", "TRANSCRIPT_NOT_READY", 409)


@transaction.atomic
def edit_transcript(request, session_id, question_id, recording_id, text, revision):
    _, question = lock_question(request, session_id, question_id)
    turn = locked_recording(question, recording_id)
    require_review(turn)
    if turn.transcript == text and revision in {turn.revision, turn.revision - 1}:
        return turn
    if turn.revision != revision:
        raise AccountError("Reload the latest transcript before editing.", "STALE_TRANSCRIPT", 409)
    turn.transcript = text
    turn.revision += 1
    turn.save(update_fields=["transcript", "revision", "updated_at"])
    return turn


@transaction.atomic
def confirm_transcript(request, session_id, question_id, recording_id, revision):
    session, question = lock_question(request, session_id, question_id)
    turn = locked_recording(question, recording_id)
    if turn.revision != revision:
        raise AccountError(
            "Review the latest transcript before confirming.", "STALE_TRANSCRIPT", 409
        )
    if turn.status == VoiceStatus.CONFIRMED:
        return turn.answer, False
    require_review(turn)
    if answer_for(question):
        raise AccountError("An answer is already submitted.", "ANSWER_EXISTS", 409)
    answer, created = submit_answer_locked(session, question, turn.transcript)
    turn.status = VoiceStatus.CONFIRMED
    turn.answer = answer
    turn.save(update_fields=["status", "answer", "updated_at"])
    return answer, created


@transaction.atomic
def discard_recording(request, session_id, question_id, recording_id):
    session, question = lock_question(request, session_id, question_id)
    turn = get_object_or_404(
        question.recordings.defer("audio").select_for_update(), pk=recording_id
    )
    record_erasure("recording", session.owner_id, turn.pk)
    clear_recording(turn)


def clear_recording(turn):
    if turn.status != VoiceStatus.CONFIRMED:
        turn.status = VoiceStatus.DISCARDED
    schedule_deletion(turn.audio_key)
    turn.audio = None
    turn.audio_key = ""
    turn.original_transcript = turn.transcript = turn.error_code = ""
    turn.lease_id = turn.lease_until = turn.run_after = turn.dispatch_after = None
    turn.save(
        update_fields=[
            "status",
            "audio",
            "audio_key",
            "original_transcript",
            "transcript",
            "error_code",
            "lease_id",
            "lease_until",
            "run_after",
            "dispatch_after",
            "updated_at",
        ]
    )
