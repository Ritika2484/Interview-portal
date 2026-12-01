import logging
import uuid
from datetime import timedelta

from billiard.exceptions import SoftTimeLimitExceeded
from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.common.budget import budget_owner
from apps.common.private_storage import StorageUnavailable, fetch_blob
from apps.jobs.models import JobDescription
from apps.resumes.documents import DocumentError, extract_text
from apps.resumes.models import Resume
from config.private_parser import ParserUnavailable, parse_at

from .extraction import ground, local_extract, minimized_source
from .providers import AnalysisError, extract

logger = logging.getLogger(__name__)
MODELS = {"resume": Resume, "job": JobDescription}


def ready(now):
    return Q(status="pending") | Q(status="processing", lease_until__lte=now)


@shared_task(ignore_result=True)
def dispatch_analyses():
    for kind, model in MODELS.items():
        now = timezone.now()
        with transaction.atomic():
            ids = list(
                model.objects.select_for_update(skip_locked=True)
                .filter(ready(now), status__in=["pending", "processing"])
                .filter(Q(lease_until__isnull=True) | Q(lease_until__lte=now))
                .order_by("created_at")
                .values_list("pk", flat=True)[:20]
            )
            # A failed publish is retried after the cooldown. Expired workers lose their fence.
            model.objects.filter(pk__in=ids).update(
                status="pending", lease_id=None, lease_until=now + timedelta(minutes=2)
            )
        for record_id in ids:
            process_analysis.delay(kind, str(record_id))


def claim(model, record_id):
    with transaction.atomic():
        record = (
            model.objects.defer("document" if model is Resume else "text")
            .select_for_update()
            .filter(pk=record_id)
            .filter(ready(timezone.now()))
            .first()
        )
        if not record:
            return None
        if record.attempts >= 2:
            record.status = "failed"
            record.error_code = "PROCESSING_INTERRUPTED"
            record.lease_until = record.lease_id = None
            record.save(
                update_fields=["status", "error_code", "lease_until", "lease_id", "updated_at"]
            )
            return None
        record.status = "processing"
        record.attempts += 1
        record.lease_id = uuid.uuid4()
        record.lease_until = timezone.now() + timedelta(minutes=3)
        record.save(update_fields=["status", "attempts", "lease_id", "lease_until", "updated_at"])
        return record


def resume_text(record):
    data = fetch_blob(record.document_key, record.document)
    if settings.PRIVATE_PARSER_SOCKET:
        return parse_at(
            settings.PRIVATE_PARSER_SOCKET, data, kind="resume", format_name=record.file_type
        )
    return extract_text(data, record.file_type)


@shared_task(ignore_result=True, acks_late=True, soft_time_limit=70, time_limit=85)
def process_analysis(kind, record_id):
    model = MODELS[kind]
    record = claim(model, record_id)
    if record is None:
        return
    active = model.objects.filter(pk=record_id, status="processing", lease_id=record.lease_id)
    usage = list(record.usage)

    def record_usage(event):
        usage.append(event)
        active.update(usage=usage)

    fields = {}
    try:
        source = resume_text(record) if kind == "resume" else record.text
        if kind == "resume":
            fields["source_text"] = source
        items = local_extract(source, kind)
        findings = ground(items, source, origin="local", resume=kind == "resume")
        if record.provider != "local":
            minimized = minimized_source(source, kind)
            if minimized and active.exists():
                with budget_owner(record.owner_id):
                    ai_items = extract(
                        record.provider, record.model_name, kind, minimized, record_usage
                    )
                # Require quotes from the provider input and resolve their original offsets.
                permitted = [item for item in ai_items if item["quote"] in minimized]
                hosted = ground(permitted, source, origin="ai", resume=kind == "resume")
                if ai_items and not hosted:
                    raise AnalysisError("UNGROUNDED_AI_RESPONSE")
                findings = hosted + [
                    item
                    for item in findings
                    if (item["category"], item["value"].casefold())
                    not in {(fact["category"], fact["value"].casefold()) for fact in hosted}
                ]
        if not active.exists():
            return
        fields.update(status="completed", extracted=findings[:100], error_code="")
    except model.DoesNotExist:
        return  # Erased while processing.
    except (StorageUnavailable, ParserUnavailable) as exc:
        code = "PARSER_UNAVAILABLE" if isinstance(exc, ParserUnavailable) else "STORAGE_UNAVAILABLE"
        if record.attempts < 2:
            active.update(
                status="pending",
                error_code=code,
                lease_id=None,
                lease_until=timezone.now() + timedelta(seconds=30),
                updated_at=timezone.now(),
            )
            return
        fields.update(status="failed", error_code=code)
    except (AnalysisError, DocumentError) as exc:
        fields.update(status="failed", error_code=str(exc))
    except SoftTimeLimitExceeded:
        fields.update(status="failed", error_code="PROCESSING_TIMEOUT")
    except Exception:
        # Do not forward parser/provider exceptions or document content to Celery logs.
        logger.error("analysis_processing_failed")
        fields.update(status="failed", error_code="PROCESSING_FAILED")
    active.update(**fields, lease_id=None, lease_until=None, updated_at=timezone.now())
