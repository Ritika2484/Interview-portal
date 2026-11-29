from django.db import models

from apps.common.models import TimestampedUUIDModel


class Topic(models.Model):
    key = models.SlugField(primary_key=True, max_length=32)
    label = models.CharField(max_length=80)
    knowledge_topic = models.CharField(max_length=24, blank=True)

    def __str__(self):
        return self.label


class Skill(models.Model):
    key = models.SlugField(primary_key=True, max_length=40)
    topic = models.ForeignKey(Topic, on_delete=models.PROTECT, related_name="skills")
    label = models.CharField(max_length=80)
    aliases = models.JSONField(default=list)
    practice_prompt = models.CharField(max_length=360)
    order = models.PositiveSmallIntegerField()
    prerequisites = models.ManyToManyField("self", symmetrical=False, related_name="unlocks")

    class Meta:
        ordering = ["order", "key"]

    def __str__(self):
        return self.label


class AssessmentState(models.TextChoices):
    INSUFFICIENT = "insufficient_data", "Insufficient assessment data"
    DEVELOPING = "developing", "Developing"
    WEAK = "demonstrated_weakness", "Demonstrated weakness"
    MIXED = "mixed", "Mixed results"
    STRONG = "strength", "Strength"


class UserSkillProgress(TimestampedUUIDModel):
    owner = models.ForeignKey("accounts.User", on_delete=models.CASCADE)
    skill = models.ForeignKey(Skill, on_delete=models.PROTECT)
    assessment_state = models.CharField(max_length=24, choices=AssessmentState.choices)
    samples = models.PositiveSmallIntegerField()
    average = models.DecimalField(max_digits=5, decimal_places=2, null=True)
    evidence = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "skill"], name="learning_owner_skill_unique"),
        ]

    def __str__(self):
        return str(self.pk)


class CoachingStatus(models.TextChoices):
    DISABLED = "disabled", "Local explanations"
    QUEUED = "queued", "Queued"
    PROCESSING = "processing", "Processing"
    READY = "ready", "Ready"
    UNAVAILABLE = "unavailable", "Local fallback"


class LearningPlan(TimestampedUUIDModel):
    owner = models.ForeignKey("accounts.User", on_delete=models.CASCADE)
    resume = models.ForeignKey("resumes.Resume", null=True, on_delete=models.CASCADE)
    job_description = models.ForeignKey("jobs.JobDescription", null=True, on_delete=models.CASCADE)
    target_role = models.CharField(max_length=200)
    duration_days = models.PositiveSmallIntegerField()
    starts_on = models.DateField()
    ends_on = models.DateField()
    timezone = models.CharField(max_length=64)
    active = models.BooleanField(default=True)
    revision = models.PositiveIntegerField(default=1)
    evidence_digest = models.CharField(max_length=64, blank=True)
    needs_refresh = models.BooleanField(default=False)
    dispatch_after = models.DateTimeField(null=True)
    allow_external_ai = models.BooleanField(default=False)
    provider = models.CharField(max_length=12, blank=True)
    provider_model = models.CharField(max_length=120, blank=True)
    coaching_status = models.CharField(
        max_length=12, choices=CoachingStatus.choices, default=CoachingStatus.DISABLED
    )
    coaching_attempts = models.PositiveSmallIntegerField(default=0)
    coaching_lease = models.UUIDField(null=True)
    coaching_until = models.DateTimeField(null=True)
    coaching = models.JSONField(default=dict)
    coaching_usage = models.JSONField(default=list)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner"], condition=models.Q(active=True), name="learning_one_active_plan"
            ),
            models.CheckConstraint(
                condition=models.Q(duration_days__in=[7, 14, 30]), name="learning_plan_duration"
            ),
            models.CheckConstraint(
                condition=models.Q(ends_on__gte=models.F("starts_on")), name="learning_plan_dates"
            ),
        ]
        indexes = [models.Index(fields=["active", "needs_refresh", "dispatch_after"])]

    def __str__(self):
        return str(self.pk)


class PracticeRecommendation(TimestampedUUIDModel):
    plan = models.ForeignKey(LearningPlan, on_delete=models.CASCADE, related_name="recommendations")
    skill = models.ForeignKey(Skill, on_delete=models.PROTECT)
    priority = models.PositiveSmallIntegerField()
    assessment_state = models.CharField(max_length=24, choices=AssessmentState.choices)
    evidence = models.JSONField(default=dict)
    resource = models.ForeignKey(
        "knowledge.KnowledgeChunk", null=True, on_delete=models.SET_NULL, related_name="+"
    )
    practice_source = models.ForeignKey(
        "knowledge.KnowledgeChunk", null=True, on_delete=models.SET_NULL, related_name="+"
    )
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["plan", "skill"], name="learning_plan_skill_unique"),
        ]
        ordering = ["-priority", "skill_id"]

    def __str__(self):
        return str(self.pk)


class TaskKind(models.TextChoices):
    ASSESS = "assessment", "Gather assessment evidence"
    STUDY = "study", "Study and apply"
    PREREQUISITE = "prerequisite", "Practice a prerequisite"
    REVIEW = "review", "Spaced review"


class LearningTask(TimestampedUUIDModel):
    plan = models.ForeignKey(LearningPlan, on_delete=models.CASCADE, related_name="tasks")
    recommendation = models.ForeignKey(
        PracticeRecommendation, on_delete=models.CASCADE, related_name="tasks"
    )
    day = models.PositiveSmallIntegerField()
    scheduled_for = models.DateField()
    kind = models.CharField(max_length=14, choices=TaskKind.choices)
    activity = models.CharField(max_length=320)
    completed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["plan", "day"], name="learning_one_task_per_day"),
            models.CheckConstraint(
                condition=models.Q(day__range=(1, 30)), name="learning_task_day_bounds"
            ),
        ]
        ordering = ["day"]

    def __str__(self):
        return str(self.pk)
