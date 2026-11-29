import logging

from billiard.exceptions import SoftTimeLimitExceeded
from celery import shared_task
from django.db.models import Q
from django.utils import timezone

from apps.ai_services.providers import AnalysisError

from .indexing import build_chunks, claim_document, fail_document, publish
from .models import IndexStatus, KnowledgeDocument

logger = logging.getLogger(__name__)


@shared_task(ignore_result=True)
def dispatch_knowledge():
    now = timezone.now()
    ids = list(
        KnowledgeDocument.objects.filter(status__in=[IndexStatus.PENDING, IndexStatus.PROCESSING])
        .filter(Q(run_after__isnull=True) | Q(run_after__lte=now))
        .filter(Q(lease_until__isnull=True) | Q(lease_until__lte=now))
        .order_by("created_at")
        .values_list("id", flat=True)[:20]
    )
    for document_id in ids:
        index_document.delay(str(document_id))


@shared_task(ignore_result=True, acks_late=True, soft_time_limit=100, time_limit=120)
def index_document(document_id):
    doc = claim_document(document_id)
    if not doc:
        return
    try:
        profile, chunks = build_chunks(doc)
        publish(doc, profile, chunks)
    except AnalysisError as exc:
        fail_document(doc, str(exc), retryable=exc.retryable)
    except SoftTimeLimitExceeded:
        fail_document(doc, "INDEX_TIMEOUT", retryable=True)
    except Exception:
        logger.error("knowledge_index_failed")
        fail_document(doc, "INDEX_FAILED", retryable=True)
