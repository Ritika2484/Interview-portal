from datetime import UTC, datetime, timedelta

from celery import shared_task
from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from .models import HostedUsageWindow
from .private_storage import drain_deletions, schedule_deletion


@shared_task(name="common.infrastructure_probe", ignore_result=False)
def infrastructure_probe():
    """Ops-only round-trip probe, with no user payload and no public dispatch API."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        cursor.fetchone()
    return {"status": "ok"}


@transaction.atomic
def expire_resume_bytes():
    from apps.resumes.models import Resume

    if not settings.RESUME_RAW_RETENTION_DAYS:
        return
    rows = list(
        Resume.objects.select_for_update(skip_locked=True)
        .filter(
            created_at__lte=timezone.now() - timedelta(days=settings.RESUME_RAW_RETENTION_DAYS),
            status__in=("completed", "failed"),
        )
        .filter(~Q(document_key="") | ~Q(document=b""))
        .order_by("created_at")
        .values_list("pk", "document_key")[:100]
    )
    for _, key in rows:
        schedule_deletion(key)
    Resume.objects.filter(pk__in=[pk for pk, _ in rows]).update(document=b"", document_key="")


@shared_task(ignore_result=True, expires=120, soft_time_limit=105, time_limit=115)
def maintain_private_data():
    expire_resume_bytes()
    drain_deletions()
    cutoff = datetime.now(UTC).date() - timedelta(days=62)
    HostedUsageWindow.objects.filter(starts_on__lt=cutoff).delete()
