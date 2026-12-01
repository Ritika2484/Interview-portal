from django.db import models

from apps.common.models import TimestampedUUIDModel


class VoiceStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    TRANSCRIBING = "transcribing", "Transcribing"
    REVIEW = "review", "Ready for review"
    FAILED = "failed", "Failed"
    CONFIRMED = "confirmed", "Confirmed"
    DISCARDED = "discarded", "Discarded"


class VoiceTurn(TimestampedUUIDModel):
    question = models.ForeignKey(
        "interviews.InterviewQuestion", on_delete=models.CASCADE, related_name="recordings"
    )
    answer = models.OneToOneField(
        "interviews.InterviewAnswer", null=True, on_delete=models.CASCADE, related_name="voice_turn"
    )
    upload_id = models.UUIDField()
    digest = models.CharField(max_length=64)
    mime_type = models.CharField(max_length=32)
    audio = models.BinaryField(null=True, editable=False)
    audio_key = models.CharField(max_length=80, blank=True, db_index=True, editable=False)
    audio_expires_at = models.DateTimeField(db_index=True)
    draft_expires_at = models.DateTimeField(db_index=True)
    policy_version = models.CharField(max_length=64)
    transcription_provider = models.CharField(max_length=24)
    transcription_model = models.CharField(max_length=100)
    language = models.CharField(max_length=3, blank=True)
    status = models.CharField(
        max_length=16, choices=VoiceStatus.choices, default=VoiceStatus.QUEUED
    )
    duration_ms = models.PositiveIntegerField(null=True)
    original_transcript = models.TextField(blank=True)
    transcript = models.TextField(blank=True)
    revision = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=40, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    dispatch_after = models.DateTimeField(null=True)
    run_after = models.DateTimeField(null=True)
    lease_id = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["question", "upload_id"], name="voice_upload_id_unique"
            ),
            models.UniqueConstraint(fields=["question", "digest"], name="voice_recording_unique"),
            models.UniqueConstraint(
                fields=["question"],
                condition=~models.Q(status=VoiceStatus.DISCARDED),
                name="voice_one_current_recording",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(status=VoiceStatus.CONFIRMED, answer__isnull=False)
                    | (~models.Q(status=VoiceStatus.CONFIRMED) & models.Q(answer__isnull=True))
                ),
                name="voice_confirmed_has_answer",
            ),
        ]
        indexes = [models.Index(fields=["status", "run_after", "dispatch_after"])]

    def __str__(self):
        return str(self.pk)
