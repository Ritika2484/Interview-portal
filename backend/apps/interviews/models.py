from django.db import models

from apps.common.models import TimestampedUUIDModel
from apps.knowledge.models import Topic


class SessionStatus(models.TextChoices):
    CREATED = "created", "Created"
    IN_PROGRESS = "in_progress", "In progress"
    PAUSED = "paused", "Paused"
    COMPLETED = "completed", "Completed"
    CANCELLED = "cancelled", "Cancelled"
    FAILED = "failed", "Failed"


class InterviewType(models.TextChoices):
    TECHNICAL = "technical", "Technical"
    BEHAVIORAL = "behavioral", "Behavioral"
    HR = "hr", "HR"
    RESUME = "resume_based", "Resume-based"
    PROJECT = "project_based", "Project-based"
    SYSTEM_DESIGN = "system_design", "System design"


class Difficulty(models.TextChoices):
    BEGINNER = "beginner", "Beginner"
    INTERMEDIATE = "intermediate", "Intermediate"
    ADVANCED = "advanced", "Advanced"


class OrchestrationMode(models.TextChoices):
    DETERMINISTIC = "deterministic", "Deterministic"
    LANGGRAPH = "langgraph", "Adaptive LangGraph"


class InterviewSession(TimestampedUUIDModel):
    owner = models.ForeignKey("accounts.User", on_delete=models.CASCADE)
    resume = models.ForeignKey("resumes.Resume", null=True, on_delete=models.CASCADE)
    job_description = models.ForeignKey("jobs.JobDescription", null=True, on_delete=models.CASCADE)
    status = models.CharField(
        max_length=12, choices=SessionStatus.choices, default=SessionStatus.CREATED
    )
    started_at = models.DateTimeField(null=True)
    ended_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=SessionStatus.values), name="interview_valid_status"
            )
        ]
        indexes = [models.Index(fields=["owner", "-created_at"])]

    def __str__(self):
        return str(self.pk)


class InterviewConfiguration(TimestampedUUIDModel):
    session = models.OneToOneField(
        InterviewSession, on_delete=models.CASCADE, related_name="configuration"
    )
    job_role = models.CharField(max_length=120)
    interview_type = models.CharField(max_length=16, choices=InterviewType.choices)
    difficulty = models.CharField(max_length=12, choices=Difficulty.choices)
    duration_minutes = models.PositiveSmallIntegerField()
    question_count = models.PositiveSmallIntegerField()
    token_budget = models.PositiveIntegerField()
    provider = models.CharField(max_length=12)
    provider_model = models.CharField(max_length=120, blank=True)
    knowledge_topic = models.CharField(max_length=24, choices=Topic.choices, blank=True)
    resume_revision = models.PositiveIntegerField(null=True)
    context = models.JSONField(default=dict)
    evaluation_rubric = models.JSONField(default=dict)
    orchestration = models.CharField(
        max_length=16, choices=OrchestrationMode.choices, default=OrchestrationMode.DETERMINISTIC
    )
    orchestration_policy = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(question_count__range=(1, 20)), name="interview_question_budget"
            ),
            models.CheckConstraint(
                condition=models.Q(duration_minutes__range=(1, 60)),
                name="interview_duration_budget",
            ),
            models.CheckConstraint(
                condition=models.Q(token_budget__lte=48000), name="interview_token_budget"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    interview_type__in=InterviewType.values, difficulty__in=Difficulty.values
                ),
                name="interview_valid_configuration",
            ),
        ]

    def __str__(self):
        return str(self.pk)


class InterviewState(TimestampedUUIDModel):
    session = models.OneToOneField(
        InterviewSession, on_delete=models.CASCADE, related_name="runtime"
    )
    remaining = models.DurationField()
    deadline = models.DateTimeField(null=True, db_index=True)
    needs_work = models.BooleanField(default=False)
    dispatch_after = models.DateTimeField(null=True)
    lease_id = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    interrupted_attempts = models.PositiveSmallIntegerField(default=0)
    reserved_tokens = models.PositiveIntegerField(default=0)
    provider_usage = models.JSONField(default=list)
    reserved_cost_micros = models.PositiveBigIntegerField(default=0)
    graph_report_pending = models.BooleanField(default=False)
    last_provider_error = models.CharField(max_length=40, blank=True)

    class Meta:
        indexes = [models.Index(fields=["needs_work", "dispatch_after", "lease_until"])]

    def __str__(self):
        return str(self.pk)


class InterviewQuestion(TimestampedUUIDModel):
    session = models.ForeignKey(
        InterviewSession, on_delete=models.CASCADE, related_name="questions"
    )
    position = models.PositiveSmallIntegerField()
    prompt = models.TextField()
    digest = models.CharField(max_length=64)
    source = models.CharField(max_length=8)
    citations = models.JSONField(default=list)
    planned_topic = models.CharField(max_length=24, choices=Topic.choices, blank=True)
    planned_difficulty = models.CharField(max_length=12, choices=Difficulty.choices, blank=True)
    follow_up_to = models.ForeignKey(
        "self", null=True, on_delete=models.CASCADE, related_name="follow_ups"
    )

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(
                fields=["session", "position"], name="interview_unique_position"
            ),
            models.UniqueConstraint(fields=["session", "digest"], name="interview_unique_question"),
            models.UniqueConstraint(fields=["follow_up_to"], name="interview_one_follow_up"),
            models.CheckConstraint(
                condition=models.Q(position__range=(1, 20)), name="interview_valid_position"
            ),
        ]

    def __str__(self):
        return str(self.pk)


class InterviewAnswer(TimestampedUUIDModel):
    question = models.OneToOneField(
        InterviewQuestion, on_delete=models.CASCADE, related_name="answer"
    )
    text = models.TextField()
    assessment = models.JSONField(null=True)

    def __str__(self):
        return str(self.pk)


class InterviewSummary(TimestampedUUIDModel):
    session = models.OneToOneField(
        InterviewSession, on_delete=models.CASCADE, related_name="summary"
    )
    reason = models.CharField(max_length=32)
    questions_asked = models.PositiveSmallIntegerField()
    answers_submitted = models.PositiveSmallIntegerField()
    answers_assessed = models.PositiveSmallIntegerField()
    ai_scored_count = models.PositiveSmallIntegerField()
    average_ai_score = models.FloatField(null=True)

    def __str__(self):
        return str(self.pk)


class InterviewCheckpoint(TimestampedUUIDModel):
    session = models.ForeignKey(
        InterviewSession, on_delete=models.CASCADE, related_name="checkpoints"
    )
    operation = models.CharField(max_length=56)
    state = models.JSONField(default=dict)
    trace = models.JSONField(default=list)
    effect_started = models.BooleanField(default=False)
    output = models.JSONField(null=True)
    usage = models.JSONField(default=list)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["session", "operation"], name="interview_unique_checkpoint_operation"
            ),
        ]

    def __str__(self):
        return f"{self.session_id}:{self.operation}"
