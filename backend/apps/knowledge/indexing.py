import hashlib
import uuid
from datetime import timedelta
from urllib.parse import urlsplit

from django.core.validators import RegexValidator, URLValidator
from django.db import connection, transaction
from django.utils import timezone

from apps.ai_services.providers import AnalysisError
from apps.interviews.models import Difficulty

from .content import normalize, split_source, token_bound
from .embeddings import embedder, index_profile, validate_vector
from .models import IndexStatus, KnowledgeChunk, KnowledgeDocument, SourceKind, Topic

MAX_ATTEMPTS = 3
MAX_CHUNKS = 240
META_FIELDS = ("title", "topic", "difficulty", "kind", "license", "source_url", "related_url")


class KnowledgeConflict(ValueError):
    pass


def lock_key(key):
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 427149))", [key])


@transaction.atomic
def ingest(
    *,
    key,
    version,
    content,
    title,
    topic,
    kind,
    license,
    source_url="",
    related_url="",
    difficulty="",
):
    RegexValidator(r"\A[a-z0-9][a-z0-9_-]{0,99}\Z")(key)
    for url in (source_url, related_url):
        if url:
            URLValidator(schemes=["https"])(url)
            if len(url) > 500 or urlsplit(url).username is not None:
                raise ValueError("Source URLs must be at most 500 characters and credential-free.")
    if (
        topic not in Topic.values
        or kind not in SourceKind.values
        or difficulty not in {"", *Difficulty.values}
        or not 1 <= len(version.strip()) <= 60
        or not 1 <= len(title.strip()) <= 200
        or not 1 <= len(license.strip()) <= 100
    ):
        raise ValueError("Invalid knowledge metadata.")
    content = normalize(content)
    digest = hashlib.sha256(content.encode()).hexdigest()
    metadata = {
        "title": title.strip(),
        "topic": topic,
        "difficulty": difficulty,
        "kind": kind,
        "license": license.strip(),
        "source_url": source_url,
        "related_url": related_url,
    }
    # Always acquire locks in this order, including when the same bytes use another key.
    lock_key(f"content:{digest}")
    lock_key(key)
    revisions = KnowledgeDocument.objects.filter(key=key)
    existing = revisions.filter(version=version).first()
    if existing:
        if existing.content_hash == digest and all(
            getattr(existing, name) == metadata[name] for name in META_FIELDS
        ):
            return existing, False
        raise KnowledgeConflict("This version already exists with different content or metadata.")
    if KnowledgeDocument.objects.filter(content_hash=digest).exists():
        raise KnowledgeConflict("These normalized source bytes are already indexed.")
    last = revisions.order_by("-revision").values_list("revision", flat=True).first()
    return KnowledgeDocument.objects.create(
        key=key,
        version=version,
        revision=(last or 0) + 1,
        content=content,
        content_hash=digest,
        **metadata,
    ), True


@transaction.atomic
def reindex(document_id):
    doc = KnowledgeDocument.objects.select_for_update().filter(pk=document_id).first()
    if doc and doc.status in {IndexStatus.READY, IndexStatus.FAILED}:
        doc.status = IndexStatus.PENDING
        doc.attempts = 0
        doc.error_code = ""
        doc.run_after = None
        doc.save(update_fields=["status", "attempts", "error_code", "run_after", "updated_at"])
    return doc


@transaction.atomic
def delete_document(document_id):
    key = KnowledgeDocument.objects.filter(pk=document_id).values_list("key", flat=True).first()
    if key is None:
        return False
    lock_key(key)
    return bool(KnowledgeDocument.objects.filter(pk=document_id).delete()[0])


@transaction.atomic
def claim_document(document_id):
    doc = KnowledgeDocument.objects.select_for_update().filter(pk=document_id).first()
    now = timezone.now()
    if (
        not doc
        or doc.status not in {IndexStatus.PENDING, IndexStatus.PROCESSING}
        or (doc.run_after and doc.run_after > now)
        or (doc.lease_until and doc.lease_until > now)
    ):
        return None
    if doc.attempts >= MAX_ATTEMPTS:
        doc.status = IndexStatus.FAILED
        doc.error_code = "INDEX_INTERRUPTED"
        doc.lease_id = doc.lease_until = doc.run_after = None
        doc.save()
        return None
    doc.status = IndexStatus.PROCESSING
    doc.attempts += 1
    doc.lease_id = uuid.uuid4()
    doc.lease_until = now + timedelta(seconds=150)
    doc.save()
    return doc


def build_chunks(doc):
    profile = index_profile()
    parts = list(split_source(doc.content))
    if not 1 <= len(parts) <= MAX_CHUNKS:
        raise AnalysisError("KNOWLEDGE_CHUNK_LIMIT")
    vectors = embedder().embed_documents([f"{section}\n{text}" for section, text in parts])
    if len(vectors) != len(parts):
        raise AnalysisError("INVALID_EMBEDDING_RESPONSE")
    chunks = []
    for position, ((section, text), vector) in enumerate(zip(parts, vectors, strict=True)):
        fingerprint = hashlib.sha256(f"{position}\n{section}\n{text}".encode()).hexdigest()
        chunks.append(
            KnowledgeChunk(
                id=uuid.uuid5(doc.id, fingerprint),
                document_id=doc.id,
                position=position,
                section=section,
                text=text,
                token_count=token_bound(text),
                embedding=validate_vector(vector),
            )
        )
    return profile, chunks


@transaction.atomic
def publish(doc, profile, chunks):
    lock_key(doc.key)
    current = (
        KnowledgeDocument.objects.select_for_update()
        .filter(pk=doc.pk, lease_id=doc.lease_id)
        .first()
    )
    if not current:
        return
    current.chunks.all().delete()
    KnowledgeChunk.objects.bulk_create(chunks, batch_size=48)
    now = timezone.now()
    if current.retired_at is None:
        KnowledgeDocument.objects.filter(
            key=doc.key, revision__lt=doc.revision, retired_at__isnull=True
        ).update(is_current=False, retired_at=now, updated_at=now)
        current.is_current = True
    current.status = IndexStatus.READY
    current.index_profile = profile
    current.error_code = ""
    current.lease_id = current.lease_until = current.run_after = None
    current.save()


def fail_document(doc, code, *, retryable=False):
    retry = retryable and doc.attempts < MAX_ATTEMPTS
    now = timezone.now()
    KnowledgeDocument.objects.filter(pk=doc.pk, lease_id=doc.lease_id).update(
        status=IndexStatus.PENDING if retry else IndexStatus.FAILED,
        error_code=code,
        updated_at=now,
        run_after=now + timedelta(seconds=15 * (2 ** (doc.attempts - 1))) if retry else None,
        lease_id=None,
        lease_until=None,
    )
