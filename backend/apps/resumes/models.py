from django.db import models

from apps.ai_services.records import AnalysisRecord


class Resume(AnalysisRecord):
    label = models.CharField(max_length=120, default="Resume")
    file_type = models.CharField(max_length=4)
    document = models.BinaryField(editable=False)
    document_key = models.CharField(max_length=80, blank=True, db_index=True, editable=False)
    source_text = models.TextField(blank=True, editable=False)
    corrections = models.JSONField(null=True, default=None)
    revision = models.PositiveIntegerField(default=1)
