from datetime import timedelta
from io import BytesIO

import pytest
from botocore.exceptions import EndpointConnectionError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.ai_services.providers import AnalysisError, post_json
from apps.ai_services.tasks import process_analysis
from apps.common.budget import budget_owner
from apps.common.models import HostedUsageWindow, PrivateBlobDeletion
from apps.common.private_storage import drain_deletions
from apps.common.tasks import expire_resume_bytes
from apps.resumes.models import Resume
from apps.voice import tasks as voice_tasks
from apps.voice.models import VoiceTurn
from tests.test_interviews import begin, create, make_user, signed_in
from tests.test_phase3 import make_pdf, send
from tests.test_voice import FixtureWhisper, fake_decoder, route, upload


@pytest.fixture
def bucket(settings, monkeypatch):
    class Storage:
        objects = {}
        available = True
        readable = True

        def put_object(self, *, Bucket, Key, Body, ContentType):
            assert Bucket == "private-test" and ContentType == "application/octet-stream"
            self.objects[Key] = bytes(Body)

        def get_object(self, *, Bucket, Key):
            assert Bucket == "private-test"
            if not self.readable:
                raise EndpointConnectionError(endpoint_url="https://storage.example.test")
            return {"Body": BytesIO(self.objects[Key])}

        def delete_object(self, *, Bucket, Key):
            assert Bucket == "private-test"
            if not self.available:
                raise EndpointConnectionError(endpoint_url="https://storage.example.test")
            self.objects.pop(Key, None)

    service = Storage()
    settings.PRIVATE_S3_BUCKET = "private-test"
    monkeypatch.setattr("apps.common.private_storage.storage", lambda: service)
    return service


@pytest.mark.django_db
def test_private_resume_dedup_processing_and_retention(django_user_model, settings, bucket):
    user = make_user(django_user_model)
    client = signed_in(user)
    raw = make_pdf("Technical skills: Python and PostgreSQL")

    def submit():
        return send(
            client,
            "post",
            "resumes",
            {"file": SimpleUploadedFile("resume.pdf", raw, "application/pdf")},
            format="multipart",
        )

    first = submit()
    second = submit()
    assert (first.status_code, second.status_code) == (202, 200)
    resume = Resume.objects.get()
    key = resume.document_key
    assert key not in first.content.decode()
    assert bytes(resume.document) == b"" and bucket.objects == {key: raw}
    bucket.readable = False
    process_analysis.run("resume", str(resume.pk))
    resume.refresh_from_db()
    assert (resume.status, resume.error_code) == ("pending", "STORAGE_UNAVAILABLE")
    bucket.readable = True
    process_analysis.run("resume", str(resume.pk))
    resume.refresh_from_db()
    assert resume.status == "completed" and "Python" in resume.source_text
    with pytest.raises(RuntimeError), transaction.atomic():
        resume.delete()
        assert PrivateBlobDeletion.objects.filter(pk=key).exists()
        raise RuntimeError
    assert not PrivateBlobDeletion.objects.exists() and bucket.objects
    settings.RESUME_RAW_RETENTION_DAYS = 30
    Resume.objects.update(created_at=timezone.now() - timedelta(days=31))
    expire_resume_bytes()
    restored = Resume.objects.get()
    assert restored.document_key == "" and "Python" in restored.source_text
    bucket.available = False
    drain_deletions()
    assert PrivateBlobDeletion.objects.filter(pk=key).exists()
    PrivateBlobDeletion.objects.update(due_at=timezone.now())
    bucket.available = True
    drain_deletions()
    assert not bucket.objects and not PrivateBlobDeletion.objects.exists()


@pytest.mark.django_db
def test_private_recording_playback_is_owner_scoped_and_expires(
    django_user_model, settings, monkeypatch, bucket
):
    settings.VOICE_STT_PROVIDER = "whisper"
    settings.VOICE_STT_ENDPOINT = "https://whisper.example.test/v1/audio/transcriptions"
    candidate = signed_in(make_user(django_user_model))
    stranger = signed_in(make_user(django_user_model, identifier="another"))
    session = create(candidate, question_count=1)
    question = begin(candidate, session)["id"]
    options = candidate.get("/api/v1/voice/options/").json()
    result = upload((candidate, session, question, options))
    assert result.status_code == 202
    recording = VoiceTurn.objects.get()
    assert recording.audio is None and recording.audio_key in bucket.objects
    fake_decoder(monkeypatch)
    monkeypatch.setattr(voice_tasks, "transcription_provider", lambda _: FixtureWhisper())
    voice_tasks.transcribe_recording.run(str(recording.pk))
    url = candidate.get(f"/api/v1/{route(session, question)}/").json()["audio_url"]
    assert stranger.get(url).status_code == 404
    playback = candidate.get(url, HTTP_RANGE="bytes=0-3")
    assert playback.status_code == 206 and playback.content == b"RIFF"
    VoiceTurn.objects.update(audio_expires_at=timezone.now() - timedelta(seconds=1))
    assert candidate.get(url).status_code == 404
    voice_tasks.purge_recordings.run()
    drain_deletions()
    assert not bucket.objects


@pytest.mark.django_db
def test_transport_budget_counts_all_attempts_and_blocks_before_network(
    settings, django_user_model, monkeypatch
):
    settings.AI_ENFORCE_BUDGET = True
    settings.AI_MONTHLY_LIMIT_MICROS = 40
    settings.AI_USER_DAILY_LIMIT_MICROS = 30
    settings.AI_USER_DAILY_CALLS = 1
    settings.AI_RESERVATION_MICROS = {"generation": 20}
    user = make_user(django_user_model)
    calls = []

    def reply(*args, **kwargs):
        calls.append(True)
        return {"usage": {"prompt_tokens": 3, "completion_tokens": 6}}

    monkeypatch.setattr("apps.ai_services.providers.request_json", reply)
    with budget_owner(user.pk):
        post_json("https://provider.example.test/generate", {}, {})
        with pytest.raises(AnalysisError, match="AI_DAILY_LIMIT"):
            post_json("https://provider.example.test/generate", {}, {})
    post_json("https://provider.example.test/generate", {}, {})
    with pytest.raises(AnalysisError, match="AI_PLATFORM_LIMIT"):
        post_json("https://provider.example.test/generate", {}, {})
    assert len(calls) == 2
    aggregate = HostedUsageWindow.objects.get(owner=None)
    assert (aggregate.calls, aggregate.reserved_micros, aggregate.input_tokens) == (2, 40, 6)
    assert aggregate.output_tokens == 12
    assert HostedUsageWindow.objects.get(owner=user).calls == 1


@pytest.mark.django_db
def test_operational_metrics_are_authenticated_and_redact_tenant_identity(settings):
    settings.OPS_METRICS_TOKEN = "test-metrics-token-not-for-production"
    client = APIClient()
    assert client.get("/ops/metrics/").status_code == 404
    response = client.get(
        "/ops/metrics/", HTTP_AUTHORIZATION=f"Bearer {settings.OPS_METRICS_TOKEN}"
    )
    assert response.status_code == 200
    assert response["Cache-Control"] == "no-store"
    assert b"interview_monthly_reserved_usd" in response.content
    assert settings.OPS_METRICS_TOKEN.encode() not in response.content
