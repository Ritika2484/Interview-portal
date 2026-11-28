from django.db import models

from apps.ai_services.records import AnalysisRecord
from apps.common.models import TimestampedUUIDModel


class JobDescription(AnalysisRecord):
    text = models.TextField()


class SkillGap(TimestampedUUIDModel):
    resume = models.ForeignKey("resumes.Resume", on_delete=models.CASCADE)
    job_description = models.ForeignKey(JobDescription, on_delete=models.CASCADE)
    resume_revision = models.PositiveIntegerField()
    summary = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["resume", "job_description", "resume_revision"],
                name="jobs_unique_comparison",
            )
        ]

    def __str__(self):
        return str(self.pk)
