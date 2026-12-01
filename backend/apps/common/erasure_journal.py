"""Write-ahead erasure records for backups that precede a candidate's deletion."""

import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Literal

from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings
from django.utils import timezone
from pydantic import BaseModel, ValidationError

from apps.accounts.errors import AccountError

from .private_storage import storage

PREFIX = "erasure/v1/"
STAMP = "%Y%m%dT%H%M%S%fZ"
KEY = re.compile(rf"{PREFIX}(\d{{8}}T\d{{12}}Z)-[0-9a-f]{{32}}\.json\Z")
MAX_EVENT_BYTES = 512
MAX_EVENTS = 20_000
logger = logging.getLogger(__name__)


class ErasureEvent(BaseModel, extra="forbid", frozen=True):
    operation: Literal[
        "account", "personal_data", "resume", "job", "skill_gap", "interview", "recording"
    ]
    owner: uuid.UUID
    target: uuid.UUID
    cutoff: datetime


class JournalUnavailable(Exception):
    """Keep erasure and database promotion pending if the journal cannot be verified."""


def record_erasure(operation, owner, target):
    cutoff = timezone.now()
    if not settings.ERASURE_JOURNAL_BUCKET:
        return cutoff
    event = ErasureEvent(operation=operation, owner=owner, target=target, cutoff=cutoff)
    key = f"{PREFIX}{cutoff.strftime(STAMP)}-{uuid.uuid4().hex}.json"
    try:
        storage().put_object(
            Bucket=settings.ERASURE_JOURNAL_BUCKET,
            Key=key,
            Body=event.model_dump_json().encode("ascii"),
            ContentType="application/json",
            IfNoneMatch="*",
        )
    except (BotoCoreError, ClientError) as exc:
        logger.error("erasure_journal_write_unavailable")
        raise AccountError(
            "Deletion is temporarily unavailable. Retry later.", "ERASURE_UNAVAILABLE", 503
        ) from exc
    return cutoff


def read_events():
    """Validate the retained journal before applying any erasures to an isolated restore."""
    bucket = settings.ERASURE_JOURNAL_BUCKET
    if not bucket:
        raise JournalUnavailable
    events = []
    now = timezone.now()
    try:
        s3 = storage()
        pages = s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=PREFIX)
        for page in pages:
            for item in page.get("Contents", []):
                key = item["Key"]
                match = KEY.fullmatch(key)
                if (
                    not match
                    or len(events) >= MAX_EVENTS
                    or not 0 < item["Size"] <= MAX_EVENT_BYTES
                ):
                    raise JournalUnavailable
                response = s3.get_object(Bucket=bucket, Key=key)
                with response["Body"] as stream:
                    raw = stream.read(MAX_EVENT_BYTES + 1)
                if len(raw) != item["Size"]:
                    raise JournalUnavailable
                event = ErasureEvent.model_validate_json(raw)
                if (
                    event.cutoff.utcoffset() != UTC.utcoffset(None)
                    or event.cutoff > now
                    or event.cutoff.strftime(STAMP) != match[1]
                    or (
                        event.operation in {"account", "personal_data"}
                        and event.owner != event.target
                    )
                ):
                    raise JournalUnavailable
                events.append(event)
    except (BotoCoreError, ClientError, OSError, ValidationError) as exc:
        raise JournalUnavailable from exc
    return sorted(events, key=lambda event: event.cutoff)
