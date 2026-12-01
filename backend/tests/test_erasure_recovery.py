from datetime import timedelta
from io import BytesIO, StringIO
from types import SimpleNamespace

import pytest
from botocore.exceptions import EndpointConnectionError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from apps.common.erasure_journal import record_erasure
from apps.resumes.models import Resume
from tests.test_interviews import make_user, signed_in
from tests.test_phase3 import send


@pytest.fixture
def journal(monkeypatch, settings):
    class Journal:
        objects = {}
        writable = True

        def put_object(self, *, Bucket, Key, Body, ContentType, IfNoneMatch):
            assert Bucket == "test-erasure" and ContentType == "application/json"
            assert IfNoneMatch == "*" and Key not in self.objects
            if not self.writable:
                raise EndpointConnectionError(endpoint_url="https://storage.example.test")
            self.objects[Key] = Body

        def get_paginator(self, name):
            assert name == "list_objects_v2"
            return self

        def paginate(self, *, Bucket, Prefix):
            assert Bucket == "test-erasure"
            return [
                {
                    "Contents": [
                        {"Key": key, "Size": len(data)}
                        for key, data in self.objects.items()
                        if key.startswith(Prefix)
                    ]
                }
            ]

        def get_object(self, *, Bucket, Key):
            assert Bucket == "test-erasure"
            return {"Body": BytesIO(self.objects[Key])}

    service = Journal()
    monkeypatch.setattr("apps.common.erasure_journal.storage", lambda: service)
    settings.ERASURE_JOURNAL_BUCKET = "test-erasure"
    return service


@pytest.fixture
def replay(monkeypatch, settings):
    database = "interview_restore"
    settings.ERASURE_RESTORE_DATABASE = database
    # Pytest uses a disposable connection. Only the command's name check is replaced.
    monkeypatch.setattr(
        "apps.common.management.commands.replay_erasures.connection",
        SimpleNamespace(settings_dict={"NAME": database}),
    )
    now = timezone.now()
    options = {
        "backup_stamp": (now - timedelta(minutes=10)).strftime("%Y%m%dT%H%M%SZ"),
        "journal_since": (now - timedelta(days=1)).strftime("%Y%m%dT%H%M%SZ"),
        "confirm_database": database,
    }

    def invoke(**overrides):
        call_command("replay_erasures", stdout=StringIO(), **{**options, **overrides})

    return invoke


@pytest.mark.django_db
def test_resume_erase_requires_durable_intent(django_user_model, journal):
    owner = make_user(django_user_model)
    resume = Resume.objects.create(owner=owner, document=b"synthetic", file_type="pdf")
    url = f"resumes/{resume.pk}"
    outsider = signed_in(make_user(django_user_model, identifier="outsider"))
    assert send(outsider, "delete", url).status_code == 404
    assert not journal.objects

    candidate = signed_in(owner)
    journal.writable = False
    failed = send(candidate, "delete", url)
    assert failed.status_code == 503 and failed.json()["code"] == "ERASURE_UNAVAILABLE"
    assert Resume.objects.filter(pk=resume.pk).exists()
    journal.writable = True
    assert send(candidate, "delete", url).status_code == 204
    assert not Resume.objects.filter(pk=resume.pk).exists()
    assert len(journal.objects) == 1
    event = next(iter(journal.objects.values()))
    assert str(resume.pk).encode() in event and owner.email.encode() not in event


@pytest.mark.django_db
def test_restore_replays_idempotently_and_preserves_newer_data(django_user_model, journal, replay):
    owner = make_user(django_user_model)
    another = make_user(django_user_model, identifier="another")
    removed = make_user(django_user_model, identifier="removed")
    signed_in(another)
    old = Resume.objects.create(owner=owner, document=b"older", file_type="pdf")
    private = Resume.objects.create(owner=another, document=b"private", file_type="pdf")
    record_erasure("personal_data", owner.pk, owner.pk)
    record_erasure("resume", owner.pk, private.pk)
    record_erasure("account", removed.pk, removed.pk)
    new = Resume.objects.create(
        owner=owner, document=b"newer", digest="new-resume", file_type="pdf"
    )
    replay()
    assert Resume.objects.filter(pk=old.pk).exists()
    for _ in range(2):
        replay(apply=True)
        assert set(Resume.objects.values_list("pk", flat=True)) == {new.pk, private.pk}
        assert not django_user_model.objects.filter(pk=removed.pk).exists()
        assert not another.tracked_sessions.exists()


@pytest.mark.django_db
def test_restore_fails_closed_on_old_backup_wrong_database_or_invalid_records(
    django_user_model, journal, replay
):
    candidate = make_user(django_user_model)
    record_erasure("account", candidate.pk, candidate.pk)
    with pytest.raises(CommandError, match="isolated"):
        replay(apply=True, confirm_database="interview")
    with pytest.raises(CommandError, match="coverage"):
        replay(apply=True, backup_stamp="20200101T000000Z")
    journal.objects["erasure/v1/invalid.json"] = b"{}"
    with pytest.raises(CommandError, match="could not be verified"):
        replay(apply=True)
    assert django_user_model.objects.filter(pk=candidate.pk).exists()
