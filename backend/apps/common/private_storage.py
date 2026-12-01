"""Private upload storage. Content is served only through authorized application views."""

import logging
import re
import uuid
from datetime import timedelta
from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import PrivateBlobDeletion

KEY_PATTERN = re.compile(r"(?:resume|voice)/[a-f0-9]{32}\Z")
MAX_BYTES = 10 * 1024 * 1024
logger = logging.getLogger(__name__)


class StorageUnavailable(Exception):
    pass


@lru_cache(maxsize=4)
def client(endpoint, region):
    return boto3.session.Session().client(
        "s3",
        endpoint_url=endpoint or None,
        region_name=region,
        config=Config(
            connect_timeout=3,
            read_timeout=6,
            retries={"total_max_attempts": 1},
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            s3={"addressing_style": "path"},
        ),
    )


def storage():
    return client(settings.PRIVATE_S3_ENDPOINT, settings.PRIVATE_S3_REGION)


def write_blob(kind, data):
    """Choose storage only on write. Keep reading legacy inline bytes after enabling S3."""
    if not settings.PRIVATE_S3_BUCKET:
        return data, ""
    key = f"{kind}/{uuid.uuid4().hex}"
    try:
        storage().put_object(
            Bucket=settings.PRIVATE_S3_BUCKET,
            Key=key,
            Body=data,
            ContentType="application/octet-stream",
        )
    except (BotoCoreError, ClientError) as exc:
        raise StorageUnavailable from exc
    return None, key


def fetch_blob(key, inline):
    if not key:
        return bytes(inline or b"")
    if not settings.PRIVATE_S3_BUCKET or not KEY_PATTERN.fullmatch(key):
        raise StorageUnavailable
    try:
        response = storage().get_object(Bucket=settings.PRIVATE_S3_BUCKET, Key=key)
        with response["Body"] as stream:
            data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise StorageUnavailable
        return data
    except (BotoCoreError, ClientError, OSError) as exc:
        raise StorageUnavailable from exc


def remove_blob(key):
    if not settings.PRIVATE_S3_BUCKET or not KEY_PATTERN.fullmatch(key):
        raise StorageUnavailable
    try:
        storage().delete_object(Bucket=settings.PRIVATE_S3_BUCKET, Key=key)
    except (BotoCoreError, ClientError) as exc:
        raise StorageUnavailable from exc


def schedule_deletion(key):
    if key:
        PrivateBlobDeletion.objects.get_or_create(key=key, defaults={"due_at": timezone.now()})


def drain_deletions(limit=16):
    """Claim a small batch so S3 latency never holds a database row lock."""
    now = timezone.now()
    while limit:
        limit -= 1
        with transaction.atomic():
            item = (
                PrivateBlobDeletion.objects.select_for_update(skip_locked=True)
                .filter(due_at__lte=now)
                .order_by("due_at")
                .first()
            )
            if not item:
                return
            item.due_at = now + timedelta(minutes=15)
            item.save(update_fields=["due_at"])
        try:
            remove_blob(item.key)
        except StorageUnavailable:
            logger.error("private_blob_deletion_delayed")
        else:
            item.delete()
