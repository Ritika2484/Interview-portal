from django.db import models

from apps.common.models import TimestampedUUIDModel


class EvaluationStatus(models.TextChoices):
    SCORED = "scored", "Scored"
    PARTIAL = "partial", "Partially assessed"
    UNSCORED = "unscored", "Unscored"
    UNAVAILABLE = "unavailable", "Evaluation unavailable"


class AnswerEvaluation(TimestampedUUIDModel):
    answer = models.OneToOneField(
        "interviews.InterviewAnswer", on_delete=models.CASCADE, related_name="evaluation"
    )
    rubric = models.JSONField()
    prompt_version = models.CharField(max_length=40)
    provider = models.CharField(max_length=12)
    model_identifier = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=12, choices=EvaluationStatus.choices)
    aggregate_score = models.DecimalField(max_digits=5, decimal_places=2, null=True)
    retrieved_sources = models.JSONField(default=list)
    result = models.JSONField()
    attempts = models.JSONField(default=list)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(aggregate_score__isnull=True)
                | models.Q(aggregate_score__range=(0, 100)),
                name="feedback_score_bounds",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(status=EvaluationStatus.SCORED, aggregate_score__isnull=False)
                    | models.Q(
                        status__in=[
                            EvaluationStatus.PARTIAL,
                            EvaluationStatus.UNSCORED,
                            EvaluationStatus.UNAVAILABLE,
                        ],
                        aggregate_score__isnull=True,
                    )
                ),
                name="feedback_status_score_consistent",
            ),
        ]

    def __str__(self):
        return str(self.pk)
