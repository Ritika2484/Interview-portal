import io
import math
import shutil
import struct
import subprocess
import uuid
import wave
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient

from apps.ai_services.providers import AnalysisError
from apps.feedback.models import AnswerEvaluation
from apps.interviews.models import InterviewAnswer
from apps.interviews.tasks import process_interview
from apps.voice import tasks
from apps.voice.audio import AudioError, decode_audio, identify
from apps.voice.models import VoiceTurn
from apps.voice.providers import WhisperHTTP
from tests.test_interviews import begin, create, make_user, signed_in, submit
from tests.test_phase3 import send

pytestmark = pytest.mark.django_db
EXACT_ANSWER = "The generator preserves its frame. I would test it until exhaustion."


def wav_bytes(seconds=1, *, silent=False, frequency=440):
    sample_rate = 8000
    tone = (
        [0] * sample_rate
        if silent
        else [
            int(1000 * math.sin(x * 2 * math.pi * frequency / sample_rate))
            for x in range(sample_rate)
        ]
    )
    output = io.BytesIO()
    with wave.open(output, "wb") as file:
        file.setparams((1, 2, sample_rate, 0, "NONE", "not compressed"))
        file.writeframes(struct.pack(f"<{sample_rate}h", *tone) * seconds)
    return output.getvalue()


@pytest.fixture
def voice(django_user_model, settings):
    settings.VOICE_STT_PROVIDER = "whisper"
    settings.VOICE_STT_ENDPOINT = "http://whisper.test/v1/audio/transcriptions"
    settings.VOICE_STT_LANGUAGE = "en"
    user = make_user(django_user_model)
    client = signed_in(user)
    session = create(client, question_count=1)
    question = begin(client, session)
    policy = client.get("/api/v1/voice/options/").json()
    return client, session, question["id"], policy


def route(session, question):
    return f"interviews/{session}/questions/{question}/voice"


def upload(voice, *, content=None, mime="audio/wav", **patch):
    client, session, question, policy = voice
    data = {
        "audio": SimpleUploadedFile("take.wav", wav_bytes() if content is None else content, mime),
        "upload_id": str(uuid.uuid4()),
        "policy_version": policy["policy_version"],
        "consent": "true",
        **patch,
    }
    return send(client, "post", route(session, question), data, format="multipart")


def fake_decoder(monkeypatch):
    monkeypatch.setattr(tasks, "decode_audio", lambda data, mime, limit: (data, 12_000))


class FixtureWhisper:
    def transcribe(self, wav, *, model, language):
        assert wav.startswith(b"RIFF") and model == "whisper-1"
        assert language in {"en", "es", ""}
        return "Um I tested a generator."


def test_upload_edit_confirm_and_evaluate_exact_text(voice, monkeypatch):
    fake_decoder(monkeypatch)
    monkeypatch.setattr(tasks, "transcription_provider", lambda provider: FixtureWhisper())
    client, session, question, _ = voice
    initial = upload(voice, language="en")
    assert initial.status_code == 202 and initial.json()["status"] == "queued", initial.data
    recording = initial.json()["id"]
    endpoint = f"{route(session, question)}/{recording}"
    assert not InterviewAnswer.objects.exists()
    assert send(client, "post", f"{endpoint}/confirm", {"revision": 1}).status_code == 409
    tasks.dispatch_recordings.run()
    review = client.get(f"/api/v1/{route(session, question)}/").json()
    assert review["status"] == "review" and review["language"] == "en"
    assert review["transcript"] == "Um I tested a generator."
    assert review["speech_metrics"] == {
        "duration_seconds": 12.0,
        "approximate_words_per_minute": 25,
        "filler_words_per_100": 20.0,
    }
    assert AnswerEvaluation.objects.count() == InterviewAnswer.objects.count() == 0
    audio = client.get(review["audio_url"], HTTP_RANGE="bytes=0-3")
    assert audio.status_code == 206 and audio.content == b"RIFF"
    assert audio.headers["Cache-Control"] == "no-store"
    assert client.get(review["audio_url"], HTTP_RANGE="bytes=2000000-").status_code == 416
    edited = send(client, "patch", endpoint, {"revision": 1, "text": EXACT_ANSWER})
    assert edited.status_code == 200 and edited.json()["revision"] == 2
    repeat = send(client, "patch", endpoint, {"revision": 1, "text": EXACT_ANSWER})
    assert repeat.status_code == 200 and repeat.json()["revision"] == 2
    assert send(client, "patch", endpoint, {"revision": 1, "text": "Else"}).status_code == 409
    assert send(client, "post", f"{endpoint}/confirm", {"revision": 1}).status_code == 409
    accepted = send(client, "post", f"{endpoint}/confirm", {"revision": 2})
    again = send(client, "post", f"{endpoint}/confirm", {"revision": 2})
    assert accepted.status_code == 202 and again.status_code == 200
    assert accepted.json()["id"] == again.json()["id"]
    assert InterviewAnswer.objects.get().text == EXACT_ANSWER
    process_interview.run(session)
    assert AnswerEvaluation.objects.get().answer.text == EXACT_ANSWER
    assert send(client, "delete", endpoint).status_code == 204
    erased = VoiceTurn.objects.get()
    assert erased.audio is None and erased.original_transcript == erased.transcript == ""
    assert erased.status == "confirmed" and InterviewAnswer.objects.get().text == EXACT_ANSWER
    assert client.get(review["audio_url"]).status_code == 404


def test_consent_idempotent_retry_conflicts_and_csrf(voice):
    client, session, question, policy = voice
    assert upload(voice, consent="false").status_code == 409
    assert upload(voice, policy_version="f" * 64).status_code == 409
    assert (
        client.post(f"/api/v1/{route(session, question)}/", {}, format="multipart").status_code
        == 403
    )
    upload_id = str(uuid.uuid4())
    created = upload(voice, upload_id=upload_id)
    repeat = upload(voice, upload_id=upload_id)
    duplicate_bytes = upload(voice)
    assert created.status_code == 202 and repeat.status_code == duplicate_bytes.status_code == 200
    assert created.json()["id"] == repeat.json()["id"] == duplicate_bytes.json()["id"]
    assert upload(voice, upload_id=upload_id, content=wav_bytes(frequency=660)).status_code == 409
    assert upload(voice, content=wav_bytes(frequency=660)).status_code == 409
    endpoint = f"{route(session, question)}/{created.json()['id']}"
    assert send(client, "delete", endpoint).status_code == 204
    assert upload(voice, upload_id=upload_id).status_code == 410
    assert (
        upload(
            voice, content=wav_bytes(frequency=660), policy_version=policy["policy_version"]
        ).status_code
        == 202
    )
    assert VoiceTurn.objects.count() == 2 and InterviewAnswer.objects.count() == 0


@pytest.mark.parametrize(
    ("data", "mime", "code"),
    [
        (b"", "audio/wav", "AUDIO_EMPTY"),
        (b"plain text", "audio/wav", "AUDIO_FORMAT_UNSUPPORTED"),
        (b"OggSfake", "audio/webm", "AUDIO_FORMAT_UNSUPPORTED"),
    ],
)
def test_reject_empty_unsupported_and_mismatched_formats(voice, data, mime, code):
    response = upload(voice, content=data, mime=mime)
    assert response.status_code == 400 and response.json()["code"] == code
    assert not VoiceTurn.objects.exists()


def test_audio_size_limit_and_pending_expiration(voice, settings):
    settings.VOICE_MAX_BYTES = 12
    client, session, question, _ = voice
    assert upload(voice, content=wav_bytes(seconds=5)).status_code == 413
    settings.VOICE_MAX_BYTES = 8 * 1024 * 1024
    created = upload(voice).json()
    VoiceTurn.objects.filter(pk=created["id"]).update(
        audio_expires_at=timezone.now() - timedelta(seconds=1)
    )
    view = client.get(f"/api/v1/{route(session, question)}/").json()
    assert view["status"] == "failed" and view["error_code"] == "AUDIO_EXPIRED"
    tasks.purge_recordings.run()
    turn = VoiceTurn.objects.get()
    assert turn.audio is None and turn.status == "failed"


def test_private_ownership_and_text_fallback(voice, django_user_model, monkeypatch):
    fake_decoder(monkeypatch)
    monkeypatch.setattr(tasks, "transcription_provider", lambda provider: FixtureWhisper())
    client, session, question, policy = voice
    voice_id = upload(voice).json()["id"]
    tasks.transcribe_recording.run(voice_id)
    path = route(session, question)
    endpoint = f"{path}/{voice_id}"
    other = signed_in(make_user(django_user_model, "other"))
    assert APIClient().get(f"/api/v1/{path}/").status_code == 401
    assert other.get(f"/api/v1/{path}/").status_code == 404
    assert other.get(f"/api/v1/{endpoint}/audio/").status_code == 404
    assert send(other, "patch", endpoint, {"revision": 1, "text": "Stolen"}).status_code == 404
    assert send(other, "post", f"{endpoint}/confirm", {"revision": 1}).status_code == 404
    assert send(other, "delete", endpoint).status_code == 404
    assert upload((other, session, question, policy)).status_code == 404
    assert submit(client, session, question, "Typed answer instead.").status_code == 202
    assert send(client, "post", f"{endpoint}/confirm", {"revision": 1}).status_code == 409
    assert not InterviewAnswer.objects.get().text.startswith("Um")
    assert send(client, "delete", f"interviews/{session}").status_code == 204
    assert not VoiceTurn.objects.exists()


def test_provider_failure_retries_then_recovers_without_answer(voice, monkeypatch):
    fake_decoder(monkeypatch)
    calls = []

    class Flaky(FixtureWhisper):
        def transcribe(self, *args, **kwargs):
            calls.append(1)
            if len(calls) < 3:
                raise AnalysisError("VOICE_PROVIDER_TIMEOUT", retryable=True)
            return super().transcribe(*args, **kwargs)

    monkeypatch.setattr(tasks, "transcription_provider", lambda provider: Flaky())
    recording_id = upload(voice).json()["id"]
    for _ in range(2):
        tasks.transcribe_recording.run(recording_id)
        expired = VoiceTurn.objects.get()
        assert expired.status == "queued" and expired.error_code == "VOICE_PROVIDER_TIMEOUT"
        tasks.transcribe_recording.run(recording_id)
        VoiceTurn.objects.filter(pk=recording_id).update(run_after=timezone.now())
    tasks.transcribe_recording.run(recording_id)
    tasks.transcribe_recording.run(recording_id)
    assert len(calls) == 3 and VoiceTurn.objects.get().status == "review"
    assert not InterviewAnswer.objects.exists()


def test_failed_recording_retains_private_audio_and_no_answer(voice, monkeypatch):
    fake_decoder(monkeypatch)

    def always_fails(*args):
        raise AnalysisError("VOICE_PROVIDER_UNAVAILABLE", retryable=True)

    monkeypatch.setattr(tasks, "transcription_provider", always_fails)
    client, session, question, _ = voice
    recording_id = upload(voice).json()["id"]
    for _ in range(3):
        tasks.transcribe_recording.run(recording_id)
        VoiceTurn.objects.filter(pk=recording_id).update(run_after=timezone.now())
    turn = VoiceTurn.objects.get()
    assert turn.status == "failed" and turn.attempts == 3 and turn.audio
    assert (
        client.get(f"/api/v1/{route(session, question)}/{recording_id}/audio/").status_code == 200
    )
    assert not InterviewAnswer.objects.exists()


def test_policy_change_and_discard_fence_inflight_transcription(voice, settings, monkeypatch):
    fake_decoder(monkeypatch)
    client, session, question, _ = voice
    first = upload(voice).json()["id"]
    settings.VOICE_STT_LABEL = "Provider changed"
    tasks.transcribe_recording.run(first)
    assert VoiceTurn.objects.get().error_code == "VOICE_CONSENT_CHANGED"
    assert send(client, "delete", f"{route(session, question)}/{first}").status_code == 204
    policy = client.get("/api/v1/voice/options/").json()
    second = upload((client, session, question, policy), content=wav_bytes(frequency=550)).json()[
        "id"
    ]

    class DiscardOnCall(FixtureWhisper):
        def transcribe(self, *args, **kwargs):
            assert send(client, "delete", f"{route(session, question)}/{second}").status_code == 204
            return "This result arrived after discard."

    monkeypatch.setattr(tasks, "transcription_provider", lambda provider: DiscardOnCall())
    tasks.transcribe_recording.run(second)
    discarded = VoiceTurn.objects.get(pk=second)
    assert (
        discarded.status == "discarded" and discarded.audio is None and discarded.transcript == ""
    )


def test_expired_draft_inaccessible_before_cleanup(voice, monkeypatch):
    fake_decoder(monkeypatch)
    monkeypatch.setattr(tasks, "transcription_provider", lambda provider: FixtureWhisper())
    client, session, question, _ = voice
    recording = upload(voice).json()["id"]
    tasks.transcribe_recording.run(recording)
    VoiceTurn.objects.update(
        audio_expires_at=timezone.now() - timedelta(seconds=1),
        draft_expires_at=timezone.now() - timedelta(seconds=1),
    )
    path = route(session, question)
    output = client.get(f"/api/v1/{path}/").json()
    assert output["transcript"] == "" and output["audio_url"] is None
    assert output["error_code"] == "TRANSCRIPT_EXPIRED"
    assert send(client, "post", f"{path}/{recording}/confirm", {"revision": 1}).status_code == 409
    tasks.purge_recordings.run()
    turn = VoiceTurn.objects.get()
    assert turn.audio is None and not turn.transcript and not turn.original_transcript


def test_provider_protocol_and_silent_response(monkeypatch, settings):
    def respond(url, token, media_type, body, *, timeout, max_bytes):
        assert url == "http://whisper.test/v1/audio/transcriptions"
        assert token == "fixture" and media_type.startswith("multipart/form-data; boundary=")
        assert b'filename="turn.wav"' in body and b"\r\nes\r\n" in body
        assert timeout == settings.VOICE_PROVIDER_TIMEOUT and max_bytes == 128_000
        return b'{"text": "  "}'

    monkeypatch.setattr("apps.voice.providers.read_response", respond)
    adapter = WhisperHTTP("http://whisper.test/v1/audio/transcriptions", "fixture")
    with pytest.raises(AnalysisError, match="TRANSCRIPT_EMPTY"):
        adapter.transcribe(wav_bytes(), model="whisper-1", language="es")


def test_hosted_tts_guard_and_stored_question_only(voice, settings, monkeypatch):
    settings.VOICE_TTS_PROVIDER = "openai"
    settings.OPENAI_API_KEY = "fake-key"
    client, session, question, _ = voice
    policy = client.get("/api/v1/voice/options/").json()
    spoken = []

    class FixtureSpeech:
        def synthesize(self, text):
            spoken.append(text)
            return b"ID3fake"

    monkeypatch.setattr("apps.voice.api.speech_provider", FixtureSpeech)
    path = f"interviews/{session}/questions/{question}/speech"
    body = {"policy_version": policy["policy_version"], "consent": False}
    assert send(client, "post", path, body).status_code == 409
    body["consent"] = True
    assert send(client, "post", path, {**body, "text": "Unexpected"}).status_code == 400
    response = send(client, "post", path, body)
    assert response.status_code == 200 and response["Content-Type"] == "audio/mpeg"
    assert (
        len(spoken) == 1
        and spoken[0]
        == client.get(f"/api/v1/interviews/{session}/").json()["current_question"]["prompt"]
    )


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg unavailable"
)
@pytest.mark.parametrize(
    ("ext", "mime", "codec"),
    [
        ("webm", "audio/webm", "libopus"),
        ("ogg", "audio/ogg", "libopus"),
        ("m4a", "audio/mp4", "aac"),
        ("wav", "audio/wav", "pcm_s16le"),
    ],
)
def test_real_audio_decoder_and_duration(tmp_path, ext, mime, codec):
    source = tmp_path / "source.wav"
    source.write_bytes(wav_bytes(seconds=2))
    output = tmp_path / f"fixture.{ext}"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(source), "-c:a", codec, str(output)],
        check=True,
        timeout=10,
    )
    contents = output.read_bytes()
    assert identify(contents, mime) == mime
    normalized, duration = decode_audio(contents, mime, 3)
    assert normalized.startswith(b"RIFF") and 1900 <= duration <= 2200
    with pytest.raises(AudioError, match="AUDIO_TOO_LONG"):
        decode_audio(contents, mime, 1)
    with pytest.raises(AudioError, match="AUDIO_EMPTY"):
        decode_audio(wav_bytes(silent=True), "audio/wav", 3)


def test_practice_page_uses_same_origin_scripts_and_no_store(client):
    response = client.get("/voice/")
    assert (
        response.status_code == 200 and "script-src 'self'" in response["Content-Security-Policy"]
    )
    assert "no-store" in response["Cache-Control"]
    assert b"voice/practice.mjs" in response.content and b'id="login-form"' in response.content
