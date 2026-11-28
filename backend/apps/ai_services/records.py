from django.db import models

from apps.common.models import TimestampedUUIDModel


class AnalysisRecord(TimestampedUUIDModel):
    class Status(models.TextChoices):
        PENDING = "pending"
        PROCESSING = "processing"
        COMPLETED = "completed"
        FAILED = "failed"

    owner = models.ForeignKey("accounts.User", on_delete=models.CASCADE)
    digest = models.CharField(max_length=64, editable=False)
    provider = models.CharField(max_length=12, default="local", editable=False)
    model_name = models.CharField(max_length=120, blank=True, editable=False)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    lease_until = models.DateTimeField(null=True, editable=False)
    lease_id = models.UUIDField(null=True, editable=False)
    error_code = models.CharField(max_length=40, blank=True)
    extracted = models.JSONField(default=list)
    usage = models.JSONField(default=list)

    class Meta:
        abstract = True
        constraints = [
            models.UniqueConstraint(fields=["owner", "digest"], name="%(app_label)s_owner_digest"),
            models.CheckConstraint(
                condition=models.Q(status__in=["pending", "processing", "completed", "failed"]),
                name="%(app_label)s_analysis_status",
            ),
        ]
        indexes = [models.Index(fields=["status", "lease_until", "created_at"])]

    def __str__(self):
        return str(self.pk)
