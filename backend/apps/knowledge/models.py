from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVector
from django.db import models
from pgvector.django import VectorField

from apps.common.models import TimestampedUUIDModel

DIMENSIONS = 384


class Topic(models.TextChoices):
    PYTHON = "python", "Python"
    DJANGO = "django", "Django"
    SQL = "sql", "SQL"
    DATA_STRUCTURES = "data_structures", "Data structures"
    ALGORITHMS = "algorithms", "Algorithms"
    REST = "rest_apis", "REST APIs"
    OS = "operating_systems", "Operating systems"
    NETWORKING = "networking", "Networking"
    SYSTEM_DESIGN = "system_design", "System design"


class SourceKind(models.TextChoices):
    DOCUMENTATION = "documentation", "Technical documentation"
    QUESTION = "question", "Interview question"
    ANSWER = "reference_answer", "Reference answer"
    EDUCATION = "education", "Educational material"


class IndexStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    PROCESSING = "processing", "Processing"
    READY = "ready", "Ready"
    FAILED = "failed", "Failed"


class KnowledgeDocument(TimestampedUUIDModel):
    key = models.SlugField(max_length=100)
    version = models.CharField(max_length=60)
    revision = models.PositiveIntegerField()
    title = models.CharField(max_length=200)
    topic = models.CharField(max_length=24, choices=Topic.choices)
    difficulty = models.CharField(max_length=12, blank=True)
    kind = models.CharField(max_length=20, choices=SourceKind.choices)
    source_url = models.URLField(max_length=500, blank=True)
    related_url = models.URLField(max_length=500, blank=True)
    license = models.CharField(max_length=100)
    content = models.TextField()
    content_hash = models.CharField(max_length=64, unique=True)
    status = models.CharField(
        max_length=12, choices=IndexStatus.choices, default=IndexStatus.PENDING
    )
    is_current = models.BooleanField(default=False)
    retired_at = models.DateTimeField(null=True)
    index_profile = models.CharField(max_length=200, blank=True)
    error_code = models.CharField(max_length=40, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    run_after = models.DateTimeField(null=True)
    lease_id = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["key", "version"], name="knowledge_unique_version"),
            models.UniqueConstraint(fields=["key", "revision"], name="knowledge_unique_revision"),
            models.UniqueConstraint(
                fields=["key"], condition=models.Q(is_current=True), name="knowledge_one_current"
            ),
            models.CheckConstraint(
                condition=models.Q(is_current=False) | models.Q(retired_at__isnull=True),
                name="knowledge_current_not_retired",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "run_after", "lease_until"]),
            models.Index(fields=["is_current", "topic", "difficulty"]),
        ]

    def __str__(self):
        return f"{self.key}@{self.version}"


class KnowledgeChunk(TimestampedUUIDModel):
    document = models.ForeignKey(KnowledgeDocument, on_delete=models.CASCADE, related_name="chunks")
    position = models.PositiveIntegerField()
    section = models.CharField(max_length=160)
    text = models.TextField()
    token_count = models.PositiveIntegerField()
    embedding = VectorField(dimensions=DIMENSIONS)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["document", "position"], name="knowledge_unique_chunk_position"
            )
        ]
        indexes = [GinIndex(SearchVector("text", config="english"), name="knowledge_chunk_fts")]

    def __str__(self):
        return f"{self.document_id}:{self.position}"
