import re

from django.conf import settings
from django.db.models import BooleanField, Case, Q, Value, When
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import path, reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiRequest, extend_schema, extend_schema_field
from rest_framework import serializers
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from apps.accounts.errors import AccountError
from apps.accounts.serializers import StrictSerializer
from apps.ai_services.providers import AnalysisError
from apps.common.budget import budget_owner
from apps.common.private_storage import StorageUnavailable, fetch_blob
from apps.interviews.api import AnswerOutput, SessionView
from apps.interviews.intelligence import safe_text
from apps.interviews.services import ensure_accepting_answer

from .audio import speech_metrics
from .models import VoiceStatus
from .policy import LANGUAGE, options
from .providers import TRANSCRIPT_MAX, speech_provider
from .services import (
    confirm_transcript,
    discard_recording,
    edit_transcript,
    ingest_recording,
    recordings,
    visible_question,
)


class VoicePolicyOutput(serializers.Serializer):
    transcription_enabled = serializers.BooleanField()
    transcription_provider = serializers.CharField()
    provider_label = serializers.CharField()
    provider_host = serializers.CharField(allow_blank=True)
    stt_privacy_url = serializers.URLField(allow_blank=True)
    default_language = serializers.CharField(allow_blank=True)
    max_audio_bytes = serializers.IntegerField()
    max_audio_seconds = serializers.IntegerField()
    audio_retention_hours = serializers.IntegerField()
    draft_retention_hours = serializers.IntegerField()
    hosted_tts_enabled = serializers.BooleanField()
    tts_privacy_url = serializers.URLField(allow_blank=True)
    policy_version = serializers.CharField()


class ConsentInput(StrictSerializer):
    consent = serializers.BooleanField()
    policy_version = serializers.RegexField(r"[0-9a-f]{64}\Z")


@extend_schema_field(OpenApiTypes.BINARY)
class AudioUploadFile(serializers.FileField):
    pass


class UploadAudioInput(ConsentInput):
    audio = AudioUploadFile(allow_empty_file=True)
    upload_id = serializers.UUIDField()
    language = serializers.RegexField(LANGUAGE, allow_blank=True, required=False)


class RevisionInput(StrictSerializer):
    revision = serializers.IntegerField(min_value=1)


class TranscriptInput(RevisionInput):
    text = serializers.CharField(max_length=TRANSCRIPT_MAX)


class SpeechMetricsOutput(serializers.Serializer):
    duration_seconds = serializers.FloatField()
    approximate_words_per_minute = serializers.IntegerField()
    filler_words_per_100 = serializers.FloatField(allow_null=True)


class RecordingOutput(serializers.Serializer):
    id = serializers.UUIDField()
    upload_id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=VoiceStatus.choices)
    transcript = serializers.CharField()
    revision = serializers.IntegerField()
    duration_ms = serializers.IntegerField(allow_null=True)
    language = serializers.CharField(allow_blank=True)
    error_code = serializers.CharField(allow_blank=True)
    audio_expires_at = serializers.DateTimeField()
    draft_expires_at = serializers.DateTimeField()
    audio_url = serializers.CharField(allow_null=True)
    answer_id = serializers.UUIDField(allow_null=True)
    speech_metrics = SpeechMetricsOutput(allow_null=True)


def recording_output(turn):
    now = timezone.now()
    draft_available = turn.draft_expires_at > now
    can_play = (
        getattr(turn, "has_audio", False) and turn.audio_expires_at > now and turn.duration_ms
    )
    status, error = turn.status, turn.error_code
    if status in {VoiceStatus.QUEUED, VoiceStatus.TRANSCRIBING} and turn.audio_expires_at <= now:
        status, error = VoiceStatus.FAILED, "AUDIO_EXPIRED"
    elif status == VoiceStatus.REVIEW and not draft_available:
        status, error = VoiceStatus.FAILED, "TRANSCRIPT_EXPIRED"
    return RecordingOutput(
        {
            "id": turn.id,
            "upload_id": turn.upload_id,
            "status": status,
            "transcript": turn.transcript if draft_available else "",
            "revision": turn.revision,
            "duration_ms": turn.duration_ms,
            "language": turn.language,
            "error_code": error,
            "audio_expires_at": turn.audio_expires_at,
            "draft_expires_at": turn.draft_expires_at,
            "answer_id": turn.answer_id,
            "audio_url": reverse(
                "voice-audio", args=[turn.question.session_id, turn.question_id, turn.pk]
            )
            if can_play
            else None,
            "speech_metrics": speech_metrics(
                turn.original_transcript, turn.duration_ms, turn.language
            )
            if draft_available and settings.VOICE_SPEECH_METRICS
            else None,
        }
    ).data


def available_recordings(question):
    return (
        recordings(question)
        .select_related("question")
        .annotate(
            has_audio=Case(
                When(Q(audio__isnull=False) | ~Q(audio_key=""), then=Value(True)),
                default=Value(False),
                output_field=BooleanField(),
            )
        )
    )


class VoicePolicy(SessionView):
    @extend_schema(responses=VoicePolicyOutput)
    def get(self, request):
        return Response(VoicePolicyOutput(options()).data, headers={"Cache-Control": "no-store"})


class QuestionVoice(SessionView):
    parser_classes = [MultiPartParser]

    def get_throttles(self):
        self.rate_scope = "voice_upload" if self.request.method == "POST" else "authenticated"
        return super().get_throttles()

    @extend_schema(responses=RecordingOutput)
    def get(self, request, pk, question_id):
        question = visible_question(request, pk, question_id)
        turn = available_recordings(question).first()
        if not turn:
            return Response(status=404)
        return Response(recording_output(turn))

    @extend_schema(
        request=OpenApiRequest(
            request=UploadAudioInput,
            encoding={"audio": {"contentType": "audio/webm,audio/mp4,audio/ogg,audio/wav"}},
        ),
        responses={200: RecordingOutput, 202: RecordingOutput},
    )
    def post(self, request, pk, question_id):
        # Verify ownership before reading and validating multipart fields.
        visible_question(request, pk, question_id)
        serializer = UploadAudioInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        metadata = dict(serializer.validated_data)
        turn, created = ingest_recording(request, pk, question_id, metadata.pop("audio"), metadata)
        turn = available_recordings(turn.question).filter(pk=turn.pk).first()
        if not turn:
            raise AccountError("That recording was discarded.", "AUDIO_DISCARDED", 410)
        return Response(recording_output(turn), status=202 if created else 200)


class VoiceRecording(SessionView):
    @extend_schema(request=TranscriptInput, responses=RecordingOutput)
    def patch(self, request, pk, question_id, recording_id):
        form = TranscriptInput(data=request.data)
        form.is_valid(raise_exception=True)
        turn = edit_transcript(request, pk, question_id, recording_id, **form.validated_data)
        turn = get_object_or_404(available_recordings(turn.question), pk=turn.pk)
        return Response(recording_output(turn))

    @extend_schema(responses={204: None})
    def delete(self, request, pk, question_id, recording_id):
        discard_recording(request, pk, question_id, recording_id)
        return Response(status=204)


class ConfirmVoice(SessionView):
    @extend_schema(request=RevisionInput, responses={200: AnswerOutput, 202: AnswerOutput})
    def post(self, request, pk, question_id, recording_id):
        form = RevisionInput(data=request.data)
        form.is_valid(raise_exception=True)
        answer, created = confirm_transcript(
            request, pk, question_id, recording_id, form.validated_data["revision"]
        )
        return Response(AnswerOutput(answer).data, status=202 if created else 200)


def ranged_audio(data, mime, value):
    size = len(data)
    headers = {"Accept-Ranges": "bytes"}
    if not value:
        return HttpResponse(data, content_type=mime, headers=headers)
    span = re.fullmatch(r"bytes=([0-9]{0,12})-([0-9]{0,12})", value)
    if span and (span[1] or span[2]):
        if span[1]:
            start = int(span[1])
            end = min(int(span[2]), size - 1) if span[2] else size - 1
        else:
            start, end = max(0, size - int(span[2])), size - 1
        if start <= end:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
            return HttpResponse(
                data[start : end + 1], content_type=mime, status=206, headers=headers
            )
    headers["Content-Range"] = f"bytes */{size}"
    return HttpResponse(status=416, headers=headers)


class VoiceAudio(SessionView):
    @extend_schema(responses={(200, "audio/*"): OpenApiTypes.BINARY})
    def get(self, request, pk, question_id, recording_id):
        question = visible_question(request, pk, question_id)
        row = (
            recordings(question)
            .filter(
                pk=recording_id,
                audio_expires_at__gt=timezone.now(),
                duration_ms__isnull=False,
            )
            .filter(Q(audio__isnull=False) | ~Q(audio_key=""))
            .values_list("audio", "mime_type", "audio_key")
            .first()
        )
        if not row:
            raise AccountError("Recording playback is unavailable.", "AUDIO_UNAVAILABLE", 404)
        try:
            data = fetch_blob(row[2], row[0])
        except StorageUnavailable:
            raise AccountError(
                "Recording storage is unavailable.", "STORAGE_UNAVAILABLE", 503
            ) from None
        return ranged_audio(data, row[1], request.headers.get("Range", ""))


class QuestionSpeech(SessionView):
    rate_scope = "voice_speech"

    @extend_schema(request=ConsentInput, responses={(200, "audio/mpeg"): OpenApiTypes.BINARY})
    def post(self, request, pk, question_id):
        question = visible_question(request, pk, question_id)
        form = ConsentInput(data=request.data)
        form.is_valid(raise_exception=True)
        policy = options()
        if (
            not form.validated_data["consent"]
            or form.validated_data["policy_version"] != policy["policy_version"]
        ):
            raise AccountError("Accept the current playback policy.", "VOICE_CONSENT_REQUIRED", 409)
        ensure_accepting_answer(question.session, question)
        prompt = safe_text(question.prompt, 700)
        if not prompt:
            raise AccountError(
                "This question cannot be read by the provider.", "VOICE_INPUT_EMPTY", 422
            )
        try:
            with budget_owner(request.user.pk):
                audio = speech_provider().synthesize(prompt)
        except AnalysisError as exc:
            raise AccountError("Hosted playback is unavailable.", str(exc), 503) from None
        return HttpResponse(audio, content_type="audio/mpeg")


@never_cache
def practice(request):
    response = render(request, "voice/practice.html")
    response["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "media-src 'self' blob:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    )
    return response


voice_routes = [
    path("voice/", QuestionVoice.as_view(), name="question-voice"),
    path("speech/", QuestionSpeech.as_view(), name="question-speech"),
    path("voice/<uuid:recording_id>/", VoiceRecording.as_view(), name="voice-recording"),
    path("voice/<uuid:recording_id>/confirm/", ConfirmVoice.as_view(), name="voice-confirm"),
    path("voice/<uuid:recording_id>/audio/", VoiceAudio.as_view(), name="voice-audio"),
]
