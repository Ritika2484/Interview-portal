import logging
import uuid
from datetime import timedelta

from billiard.exceptions import SoftTimeLimitExceeded
from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.ai_services.providers import AnalysisError
from apps.common.budget import budget_owner
from apps.common.private_storage import StorageUnavailable, fetch_blob, schedule_deletion
from apps.interviews.models import SessionStatus
from config.private_parser import ParserUnavailable, parse_at

from .audio import AudioError, decode_audio
from .models import VoiceStatus, VoiceTurn
from .policy import options
from .providers import transcription_provider

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
PENDING = (VoiceStatus.QUEUED, VoiceStatus.TRANSCRIBING)


@shared_task(ignore_result=True)
def dispatch_recordings():
    now = timezone.now()
    with transaction.atomic():
        ids = list(
            VoiceTurn.objects.select_for_update(skip_locked=True)
            .filter(status__in=PENDING, audio_expires_at__gt=now)
            .filter(Q(run_after__isnull=True) | Q(run_after__lte=now))
            .filter(Q(dispatch_after__isnull=True) | Q(dispatch_after__lte=now))
            .filter(Q(lease_until__isnull=True) | Q(lease_until__lte=now))
            .order_by("created_at")
            .values_list("pk", flat=True)[:16]
        )
        VoiceTurn.objects.filter(pk__in=ids).update(dispatch_after=now + timedelta(seconds=30))
    for recording_id in ids:
        transcribe_recording.delay(str(recording_id))


@transaction.atomic
def claim(recording_id):
    now = timezone.now()
    turn = (
        VoiceTurn.objects.select_for_update()
        .filter(
            pk=recording_id,
            status__in=PENDING,
            audio_expires_at__gt=now,
        )
        .filter(Q(audio__isnull=False) | ~Q(audio_key=""))
        .filter(Q(lease_until__isnull=True) | Q(lease_until__lte=now))
        .filter(Q(run_after__isnull=True) | Q(run_after__lte=now))
        .first()
    )
    if not turn:
        return None
    if turn.attempts >= MAX_ATTEMPTS:
        turn.status = VoiceStatus.FAILED
        turn.error_code = "TRANSCRIPTION_INTERRUPTED"
        turn.lease_id = turn.lease_until = turn.run_after = turn.dispatch_after = None
    else:
        turn.status = VoiceStatus.TRANSCRIBING
        turn.attempts += 1
        turn.lease_id = uuid.uuid4()
        turn.lease_until = now + timedelta(seconds=100)
    turn.save(
        update_fields=[
            "status",
            "error_code",
            "attempts",
            "lease_id",
            "lease_until",
            "run_after",
            "dispatch_after",
            "updated_at",
        ]
    )
    return turn if turn.status == VoiceStatus.TRANSCRIBING else None


def active_lease(turn):
    return VoiceTurn.objects.filter(
        pk=turn.pk,
        lease_id=turn.lease_id,
        status=VoiceStatus.TRANSCRIBING,
        audio_expires_at__gt=timezone.now(),
    )


def fail(turn, code, retryable=False):
    now = timezone.now()
    retry = retryable and turn.attempts < MAX_ATTEMPTS
    active_lease(turn).update(
        status=VoiceStatus.QUEUED if retry else VoiceStatus.FAILED,
        error_code=code,
        lease_id=None,
        lease_until=None,
        dispatch_after=None,
        run_after=now + timedelta(seconds=5 * 2 ** (turn.attempts - 1)) if retry else None,
        updated_at=now,
    )


def decode_recording(turn):
    data = fetch_blob(turn.audio_key, turn.audio)
    if settings.PRIVATE_PARSER_SOCKET:
        return parse_at(
            settings.PRIVATE_PARSER_SOCKET,
            data,
            kind="audio",
            format_name=turn.mime_type,
            max_seconds=settings.VOICE_MAX_SECONDS,
        )
    return decode_audio(data, turn.mime_type, settings.VOICE_MAX_SECONDS)


@shared_task(ignore_result=True, acks_late=True, soft_time_limit=65, time_limit=80)
def transcribe_recording(recording_id):
    turn = claim(recording_id)
    if not turn:
        return
    try:
        if turn.policy_version != options()["policy_version"]:
            raise AnalysisError("VOICE_CONSENT_CHANGED")
        wav, duration_ms = decode_recording(turn)
        if not active_lease(turn).update(duration_ms=duration_ms, updated_at=timezone.now()):
            return
        if (
            not active_lease(turn)
            .filter(
                question__session__status__in=[SessionStatus.IN_PROGRESS, SessionStatus.PAUSED],
                question__answer__isnull=True,
            )
            .exists()
        ):
            raise AnalysisError("VOICE_TURN_CLOSED")
        with budget_owner(turn.question.session.owner_id):
            result = transcription_provider(turn.transcription_provider).transcribe(
                wav, model=turn.transcription_model, language=turn.language
            )
        active_lease(turn).update(
            status=VoiceStatus.REVIEW,
            original_transcript=result,
            transcript=result,
            revision=1,
            error_code="",
            lease_id=None,
            lease_until=None,
            dispatch_after=None,
            run_after=None,
            updated_at=timezone.now(),
        )
    except AudioError as exc:
        fail(turn, str(exc))
    except StorageUnavailable:
        fail(turn, "STORAGE_UNAVAILABLE", retryable=True)
    except ParserUnavailable:
        fail(turn, "PARSER_UNAVAILABLE", retryable=True)
    except AnalysisError as exc:
        fail(turn, str(exc), retryable=exc.retryable)
    except SoftTimeLimitExceeded:
        fail(turn, "VOICE_PROVIDER_TIMEOUT", retryable=True)
    except Exception:
        logger.error("voice_transcription_failed")
        fail(turn, "TRANSCRIPTION_FAILED")


@shared_task(ignore_result=True)
@transaction.atomic
def purge_recordings():
    now = timezone.now()
    expired_audio = list(
        VoiceTurn.objects.select_for_update(skip_locked=True)
        .filter(audio_expires_at__lte=now)
        .filter(Q(audio__isnull=False) | ~Q(audio_key=""))
        .order_by("audio_expires_at")
        .values_list("pk", "audio_key")[:100]
    )
    for _, key in expired_audio:
        schedule_deletion(key)
    audio = VoiceTurn.objects.filter(pk__in=[pk for pk, _ in expired_audio])
    audio.update(audio=None, audio_key="", updated_at=now)
    audio.filter(status__in=PENDING).update(
        status=VoiceStatus.FAILED,
        error_code="AUDIO_EXPIRED",
        lease_id=None,
        lease_until=None,
        run_after=None,
        dispatch_after=None,
        updated_at=now,
    )
    draft_ids = list(
        VoiceTurn.objects.select_for_update(skip_locked=True)
        .filter(draft_expires_at__lte=now)
        .exclude(original_transcript="", transcript="")
        .order_by("draft_expires_at")
        .values_list("pk", flat=True)[:100]
    )
    drafts = VoiceTurn.objects.filter(pk__in=draft_ids)
    drafts.update(original_transcript="", transcript="", updated_at=now)
    drafts.filter(status=VoiceStatus.REVIEW).update(
        status=VoiceStatus.FAILED,
        error_code="TRANSCRIPT_EXPIRED",
        updated_at=now,
    )
