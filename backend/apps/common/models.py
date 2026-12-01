import uuid

from django.db import models


class TimestampedUUIDModel(models.Model):
    """Optional shared base for future domain aggregates; no table is created."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class PrivateBlobDeletion(models.Model):
    key = models.CharField(max_length=80, primary_key=True)
    due_at = models.DateTimeField(db_index=True)

    def __str__(self):
        return f"Private upload cleanup due {self.due_at}"


class HostedUsageWindow(models.Model):
    key = models.CharField(max_length=80, primary_key=True)
    starts_on = models.DateField(db_index=True)
    owner = models.ForeignKey("accounts.User", null=True, on_delete=models.CASCADE)
    calls = models.PositiveIntegerField(default=0)
    reserved_micros = models.PositiveBigIntegerField(default=0)
    input_tokens = models.PositiveBigIntegerField(default=0)
    output_tokens = models.PositiveBigIntegerField(default=0)
    failures = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"Hosted usage starting {self.starts_on}"
