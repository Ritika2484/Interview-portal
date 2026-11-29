from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.urls import path, reverse
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.errors import AccountError
from apps.accounts.serializers import StrictSerializer
from apps.accounts.services import locked_session_user
from apps.accounts.throttling import AuthRateThrottle
from apps.interviews.api import CitationOutput
from apps.interviews.intelligence import PRIVATE_MATERIAL, safe_text
from apps.knowledge.models import SourceKind
from apps.knowledge.retrieval import LEARNING_KINDS, Hit, published_chunks

from .evidence import catalog, summarize
from .models import AssessmentState, CoachingStatus, LearningPlan, Skill, TaskKind, Topic
from .planner import STATUS_POINTS
from .services import complete_task, create_plan, recompute, refresh_plan

EXPLANATIONS = {
    AssessmentState.INSUFFICIENT: "Gather more comparable assessment evidence for this skill.",
    AssessmentState.WEAK: "Multiple comparable interviews showed a gap here.",
    AssessmentState.MIXED: "Recent comparable interviews showed conflicting results here.",
    AssessmentState.DEVELOPING: "Practice again and check the result against the rubric.",
    AssessmentState.STRONG: "Recent results support this skill. Revisit it for reinforcement.",
}


class SkillOutput(serializers.ModelSerializer):
    key = serializers.CharField()
    topic = serializers.CharField(source="topic_id")
    label = serializers.CharField()
    prerequisites = serializers.SlugRelatedField(slug_field="key", read_only=True, many=True)

    class Meta:
        model = Skill
        fields = ["key", "topic", "label", "prerequisites"]


class TopicOutput(serializers.Serializer):
    key = serializers.CharField()
    label = serializers.CharField()
    knowledge_topic = serializers.CharField()


class TaxonomyOutput(serializers.Serializer):
    topics = TopicOutput(many=True)
    skills = SkillOutput(many=True)


class CohortOutput(serializers.Serializer):
    rubric_key = serializers.CharField()
    rubric_version = serializers.CharField()
    difficulty = serializers.CharField()


class ObservationOutput(serializers.Serializer):
    session_id = serializers.UUIDField()
    evaluation_ids = serializers.ListField(child=serializers.UUIDField())
    evidence_chunk_ids = serializers.ListField(child=serializers.UUIDField())
    ended_at = serializers.DateTimeField()
    score = serializers.FloatField()


class LearningAssessmentOutput(serializers.Serializer):
    assessment_state = serializers.ChoiceField(choices=AssessmentState.choices)
    samples = serializers.IntegerField()
    average = serializers.FloatField(allow_null=True)
    weak_sessions = serializers.IntegerField()
    strong_sessions = serializers.IntegerField()
    cohort = CohortOutput(allow_null=True)
    other_cohort_sessions = serializers.IntegerField()
    observations = ObservationOutput(many=True)


class ProgressItemOutput(LearningAssessmentOutput):
    key = serializers.CharField()
    label = serializers.CharField()


class ProgressOutput(serializers.Serializer):
    topics = ProgressItemOutput(many=True)
    skills = ProgressItemOutput(many=True)


class PlanInput(StrictSerializer):
    duration_days = serializers.ChoiceField(choices=[7, 14, 30])
    target_role = serializers.CharField(max_length=200, required=False)
    resume_id = serializers.UUIDField(required=False, allow_null=True)
    job_description_id = serializers.UUIDField(required=False, allow_null=True)
    allow_external_ai = serializers.BooleanField(
        default=False,
        help_text="Send selected catalog labels and evidence categories to the AI provider.",
    )


class PlanOutput(serializers.ModelSerializer):
    completed_tasks = serializers.SerializerMethodField()

    class Meta:
        model = LearningPlan
        fields = [
            "id",
            "target_role",
            "duration_days",
            "starts_on",
            "ends_on",
            "timezone",
            "resume_id",
            "job_description_id",
            "active",
            "revision",
            "needs_refresh",
            "completed_tasks",
            "allow_external_ai",
            "coaching_status",
            "created_at",
        ]

    def get_completed_tasks(self, plan) -> int:
        if hasattr(plan, "completion_count"):
            return plan.completion_count
        return plan.tasks.filter(completed_at__isnull=False).count()


class LearningEvidenceOutput(serializers.Serializer):
    priority_factors = serializers.DictField(child=serializers.IntegerField())
    job_description_id = serializers.UUIDField(allow_null=True)
    resume_id = serializers.UUIDField(allow_null=True)
    resume_revision = serializers.IntegerField(allow_null=True)
    progress = LearningAssessmentOutput()


class CoachingOutput(serializers.Serializer):
    explanation = serializers.CharField()
    activity = serializers.CharField()


class RecommendationOutput(serializers.Serializer):
    id = serializers.UUIDField()
    skill = SkillOutput()
    priority = serializers.IntegerField()
    assessment_state = serializers.ChoiceField(choices=AssessmentState.choices)
    evidence = LearningEvidenceOutput(allow_null=True)
    explanation = serializers.CharField()
    practice_question = serializers.CharField()
    practice_source = CitationOutput(allow_null=True)
    resource = CitationOutput(allow_null=True)
    coaching = CoachingOutput(allow_null=True)


class TasksQuery(serializers.Serializer):
    day = serializers.IntegerField(required=False, min_value=1, max_value=30)


class CompletionInput(StrictSerializer):
    completed = serializers.BooleanField()


class TaskOutput(serializers.Serializer):
    id = serializers.UUIDField()
    recommendation_id = serializers.UUIDField()
    skill = serializers.CharField(source="recommendation.skill.label")
    day = serializers.IntegerField()
    scheduled_for = serializers.DateField()
    kind = serializers.ChoiceField(choices=TaskKind.choices)
    activity = serializers.CharField()
    completed_at = serializers.DateTimeField(allow_null=True)


def current_citation(chunk, kinds):
    if chunk and chunk.document.is_current and chunk.document.kind in kinds:
        return {**Hit(chunk).citation(), "current": True}
    return None


def recommendation_data(row, plan, stale):
    practice = current_citation(row.practice_source, {SourceKind.QUESTION})
    prompt = ""
    if practice:
        candidate, separator, _ = safe_text(row.practice_source.text, 360).partition("?")
        if len(candidate) >= 12 and separator and not PRIVATE_MATERIAL.search(candidate):
            prompt = candidate + "?"
    evidence = row.evidence or None
    assessment = row.assessment_state
    priority = row.priority
    if stale:
        assessment = AssessmentState.INSUFFICIENT
        factors = {
            **evidence["priority_factors"],
            "assessment_history": STATUS_POINTS[assessment],
        }
        evidence = {**evidence, "priority_factors": factors, "progress": summarize([])}
        priority = sum(factors.values())
    explanation = EXPLANATIONS[assessment]
    if evidence and evidence["priority_factors"].get("required_skill"):
        explanation = "This skill is required by the selected job. " + explanation
    return {
        "id": row.id,
        "skill": row.skill,
        "priority": priority,
        "assessment_state": assessment,
        "evidence": evidence,
        "explanation": explanation,
        "practice_question": prompt or row.skill.practice_prompt,
        "practice_source": practice if prompt else None,
        "resource": current_citation(row.resource, LEARNING_KINDS),
        "coaching": plan.coaching.get(row.skill_id)
        if plan.coaching_status == CoachingStatus.READY and not plan.needs_refresh and not stale
        else None,
    }


def owned_plan(request, plan_id):
    return get_object_or_404(LearningPlan, pk=plan_id, owner=request.user)


class LearningView(APIView):
    throttle_classes = [AuthRateThrottle]


class Taxonomy(LearningView):
    @extend_schema(responses=TaxonomyOutput)
    def get(self, request):
        return Response(
            TaxonomyOutput(
                {
                    "topics": Topic.objects.order_by("key"),
                    "skills": catalog(),
                }
            ).data
        )


class Progress(LearningView):
    @extend_schema(responses=ProgressOutput)
    @transaction.atomic
    def get(self, request):
        owner = locked_session_user(request)
        skills = catalog()
        per_skill, per_topic = recompute(owner.pk, skills)
        return Response(
            ProgressOutput(
                {
                    "skills": [
                        {"key": item.key, "label": item.label, **per_skill[item.key]}
                        for item in skills
                    ],
                    "topics": [
                        {"key": item.key, "label": item.label, **per_topic[item.key]}
                        for item in Topic.objects.order_by("key")
                    ],
                }
            ).data
        )


class Plans(ListAPIView):
    throttle_classes = [AuthRateThrottle]
    serializer_class = PlanOutput

    def get_queryset(self):
        return LearningPlan.objects.filter(owner=self.request.user).annotate(
            completion_count=Count("tasks", filter=Q(tasks__completed_at__isnull=False))
        )

    @extend_schema(request=PlanInput, responses={200: PlanOutput, 201: PlanOutput})
    def post(self, request):
        form = PlanInput(data=request.data)
        form.is_valid(raise_exception=True)
        plan, created = create_plan(request, form.validated_data)
        return Response(
            PlanOutput(plan).data,
            status=201 if created else 200,
            headers={
                "Location": reverse("learning-plan", args=[plan.pk]),
            },
        )


class PlanResource(LearningView):
    @extend_schema(responses=PlanOutput)
    def get(self, request, pk):
        return Response(PlanOutput(owned_plan(request, pk)).data)


class Refresh(LearningView):
    @extend_schema(request=StrictSerializer, responses=PlanOutput)
    @transaction.atomic
    def post(self, request, pk):
        owner = locked_session_user(request)
        plan = owned_plan(request, pk)
        form = StrictSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        refreshed = refresh_plan(plan.pk, owner.pk, requested=True)
        if not refreshed:
            raise AccountError("This learning plan is archived.", "LEARNING_PLAN_ARCHIVED", 409)
        return Response(PlanOutput(refreshed).data)


class DailyTasks(LearningView):
    @extend_schema(parameters=[TasksQuery], responses=TaskOutput(many=True))
    def get(self, request, pk):
        plan = owned_plan(request, pk)
        query = TasksQuery(data=request.query_params)
        query.is_valid(raise_exception=True)
        tasks = plan.tasks.select_related("recommendation__skill")
        if day := query.validated_data.get("day"):
            tasks = tasks.filter(day=day)
        return Response(TaskOutput(tasks, many=True).data)


class TaskResource(LearningView):
    @extend_schema(request=CompletionInput, responses=TaskOutput)
    def patch(self, request, pk, task_id):
        form = CompletionInput(data=request.data)
        form.is_valid(raise_exception=True)
        task = complete_task(request, pk, task_id, form.validated_data["completed"])
        return Response(TaskOutput(task).data)


class Recommendations(LearningView):
    @extend_schema(responses=RecommendationOutput(many=True))
    def get(self, request, pk):
        plan = owned_plan(request, pk)
        rows = (
            plan.recommendations.filter(active=True)
            .select_related(
                "skill",
                "resource__document",
                "practice_source__document",
            )
            .prefetch_related("skill__prerequisites")
            .defer(
                "resource__embedding",
                "resource__text",
                "resource__document__content",
                "practice_source__embedding",
                "practice_source__document__content",
            )
        )
        source_ids = {
            row.pk: {
                key
                for observation in row.evidence.get("progress", {}).get("observations", [])
                for key in observation.get("evidence_chunk_ids", [])
            }
            for row in rows
        }
        active = {
            str(key)
            for key in published_chunks()
            .filter(pk__in=set().union(*source_ids.values()))
            .values_list("pk", flat=True)
        }
        stale = {pk for pk, keys in source_ids.items() if keys - active}
        if stale and plan.active and not plan.needs_refresh:
            LearningPlan.objects.filter(
                pk=plan.pk,
                owner_id=request.user.pk,
                revision=plan.revision,
                active=True,
            ).update(needs_refresh=True, dispatch_after=None)
        output = [recommendation_data(row, plan, row.pk in stale) for row in rows]
        output.sort(key=lambda item: (-item["priority"], item["skill"].key))
        return Response(RecommendationOutput(output, many=True).data)


urlpatterns = [
    path("taxonomy/", Taxonomy.as_view(), name="learning-taxonomy"),
    path("progress/", Progress.as_view(), name="learning-progress"),
    path("plans/", Plans.as_view(), name="learning-plans"),
    path("plans/<uuid:pk>/", PlanResource.as_view(), name="learning-plan"),
    path("plans/<uuid:pk>/refresh/", Refresh.as_view(), name="learning-refresh"),
    path("plans/<uuid:pk>/tasks/", DailyTasks.as_view(), name="learning-tasks"),
    path("plans/<uuid:pk>/tasks/<uuid:task_id>/", TaskResource.as_view(), name="learning-task"),
    path(
        "plans/<uuid:pk>/recommendations/",
        Recommendations.as_view(),
        name="learning-recommendations",
    ),
]
