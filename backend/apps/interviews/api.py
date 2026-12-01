from django.db import transaction
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from drf_spectacular.utils import extend_schema, extend_schema_field
from rest_framework import serializers
from rest_framework.generics import ListCreateAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.errors import AccountError
from apps.accounts.serializers import StrictSerializer
from apps.accounts.services import locked_session_user
from apps.accounts.throttling import AuthRateThrottle
from apps.common.erasure_journal import record_erasure
from apps.knowledge.models import Topic
from apps.knowledge.retrieval import published_chunks

from . import services
from .models import (
    Difficulty,
    InterviewAnswer,
    InterviewConfiguration,
    InterviewQuestion,
    InterviewSession,
    InterviewSummary,
    InterviewType,
    OrchestrationMode,
    SessionStatus,
)


class SessionInput(StrictSerializer):
    job_role = serializers.CharField(max_length=120)
    interview_type = serializers.ChoiceField(choices=InterviewType.choices)
    difficulty = serializers.ChoiceField(choices=Difficulty.choices)
    knowledge_topic = serializers.ChoiceField(choices=Topic.choices, required=False)
    duration_minutes = serializers.IntegerField(min_value=1, max_value=60)
    question_count = serializers.IntegerField(min_value=1, max_value=20)
    resume_id = serializers.UUIDField(required=False, allow_null=True)
    job_description_id = serializers.UUIDField(required=False, allow_null=True)
    allow_external_ai = serializers.BooleanField(
        required=False,
        default=False,
        help_text=("Allow the configured provider to receive selected context and answer text."),
    )
    token_budget = serializers.IntegerField(min_value=0, max_value=48000, default=24000)
    orchestration = serializers.ChoiceField(
        choices=OrchestrationMode.choices, required=False, default=OrchestrationMode.DETERMINISTIC
    )


class ConfigurationOutput(serializers.ModelSerializer):
    class Meta:
        model = InterviewConfiguration
        fields = [
            "job_role",
            "interview_type",
            "difficulty",
            "knowledge_topic",
            "duration_minutes",
            "question_count",
            "token_budget",
            "provider",
            "resume_revision",
            "orchestration",
        ]


class QuestionOutput(serializers.ModelSerializer):
    planned_topic = serializers.ChoiceField(choices=Topic.choices, read_only=True, required=False)
    planned_difficulty = serializers.ChoiceField(
        choices=Difficulty.choices, read_only=True, required=False
    )

    class Meta:
        model = InterviewQuestion
        fields = [
            "id",
            "position",
            "prompt",
            "source",
            "follow_up_to",
            "created_at",
            "planned_topic",
            "planned_difficulty",
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        for field in ("planned_topic", "planned_difficulty"):
            if not data.get(field):
                data.pop(field, None)
        return data


class AnswerInput(StrictSerializer):
    text = serializers.CharField(max_length=8000)


class AnswerOutput(serializers.ModelSerializer):
    class Meta:
        model = InterviewAnswer
        fields = ["id", "question_id", "text", "created_at"]


class CitationOutput(serializers.Serializer):
    chunk_id = serializers.UUIDField()
    document_id = serializers.UUIDField()
    key = serializers.CharField()
    version = serializers.CharField()
    title = serializers.CharField()
    section = serializers.CharField()
    source_url = serializers.URLField(allow_blank=True)
    related_url = serializers.URLField(allow_blank=True, default="")
    license = serializers.CharField()
    current = serializers.BooleanField()
    quote = serializers.CharField(required=False)


class AssessmentOutput(serializers.Serializer):
    source = serializers.ChoiceField(choices=["local", "ai"])
    score = serializers.IntegerField(allow_null=True)
    feedback = serializers.CharField()
    evidence_status = serializers.ChoiceField(
        choices=["grounded", "insufficient_evidence", "not_applicable", "legacy"],
        default="legacy",
    )
    citations = CitationOutput(many=True, default=list)
    learning_resources = CitationOutput(many=True, default=list)


class HistoryItem(serializers.Serializer):
    question = QuestionOutput()
    answer = AnswerOutput(allow_null=True)
    assessment = AssessmentOutput(allow_null=True)
    question_sources = CitationOutput(many=True)


class SummaryOutput(serializers.ModelSerializer):
    class Meta:
        model = InterviewSummary
        fields = [
            "reason",
            "questions_asked",
            "answers_submitted",
            "answers_assessed",
            "ai_scored_count",
            "average_ai_score",
            "created_at",
        ]


class SessionListOutput(serializers.ModelSerializer):
    configuration = ConfigurationOutput()

    class Meta:
        model = InterviewSession
        fields = [
            "id",
            "status",
            "configuration",
            "resume_id",
            "job_description_id",
            "started_at",
            "ended_at",
            "created_at",
            "updated_at",
        ]


class SessionOutput(SessionListOutput):
    remaining_seconds = serializers.SerializerMethodField()
    processing = serializers.SerializerMethodField()
    current_question = serializers.SerializerMethodField()
    reserved_tokens = serializers.IntegerField(source="runtime.reserved_tokens")
    last_provider_error = serializers.CharField(source="runtime.last_provider_error")

    class Meta(SessionListOutput.Meta):
        fields = [
            *SessionListOutput.Meta.fields,
            "remaining_seconds",
            "processing",
            "current_question",
            "reserved_tokens",
            "last_provider_error",
        ]

    def get_remaining_seconds(self, session) -> int:
        return services.remaining_seconds(session.runtime, timezone.now())

    def get_processing(self, session) -> bool:
        return session.status == SessionStatus.IN_PROGRESS and session.runtime.needs_work

    @extend_schema_field(QuestionOutput(allow_null=True))
    def get_current_question(self, session):
        if session.status != SessionStatus.IN_PROGRESS or session.runtime.needs_work:
            return None
        question = services.latest_question(session)
        return (
            QuestionOutput(question).data
            if question and not services.answer_for(question)
            else None
        )


def owner_session(request, pk):
    session = get_object_or_404(
        InterviewSession.objects.select_for_update(), pk=pk, owner=request.user
    )
    if services.expired(session, session.runtime, now := timezone.now()):
        services.finish(session, session.runtime, SessionStatus.COMPLETED, "time_limit", now)
    return session


class SessionList(ListCreateAPIView):
    serializer_class = SessionListOutput
    throttle_classes = [AuthRateThrottle]

    def get_queryset(self):
        return InterviewSession.objects.filter(owner=self.request.user).select_related(
            "configuration"
        )

    @extend_schema(request=SessionInput, responses={201: SessionOutput})
    def post(self, request):
        serializer = SessionInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        session = services.create_session(request, serializer.validated_data)
        return Response(
            SessionOutput(session).data,
            status=201,
            headers={
                "Location": reverse("interview-detail", args=[session.pk]),
            },
        )


class SessionView(APIView):
    throttle_classes = [AuthRateThrottle]


class SessionDetail(SessionView):
    @extend_schema(responses=SessionOutput)
    @transaction.atomic
    def get(self, request, pk):
        return Response(SessionOutput(owner_session(request, pk)).data)

    @extend_schema(responses={204: None})
    @transaction.atomic
    def delete(self, request, pk):
        from apps.learning.services import mark_refresh

        owner = locked_session_user(request)
        session = get_object_or_404(
            InterviewSession.objects.select_for_update(), pk=pk, owner=owner
        )
        record_erasure("interview", owner.pk, session.pk)
        session.delete()
        mark_refresh(owner.pk, erased=True)
        return Response(status=204)


class SessionAction(SessionView):
    action = None

    @extend_schema(request=StrictSerializer, responses={200: SessionOutput, 202: SessionOutput})
    def post(self, request, pk):
        serializer = StrictSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        session = services.change_status(request, pk, self.action)
        status = 202 if self.action in {"start", "resume"} and session.runtime.needs_work else 200
        return Response(SessionOutput(session).data, status=status)


class SubmitAnswer(SessionView):
    @extend_schema(request=AnswerInput, responses={200: AnswerOutput, 202: AnswerOutput})
    def post(self, request, pk, question_id):
        serializer = AnswerInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        answer, created = services.submit_answer(
            request, pk, question_id, serializer.validated_data["text"]
        )
        return Response(AnswerOutput(answer).data, status=202 if created else 200)


class SessionHistory(SessionView):
    @extend_schema(responses=HistoryItem(many=True))
    @transaction.atomic
    def get(self, request, pk):
        session = owner_session(request, pk)
        terminal = session.status in services.TERMINAL
        history = []
        cited_ids = set()
        for question in session.questions.select_related("answer"):
            answer = services.answer_for(question)
            assessment = answer.assessment if answer and terminal else None
            sources = question.citations if terminal else []
            citations = assessment.get("citations", []) if assessment else []
            resources = assessment.get("learning_resources", []) if assessment else []
            cited_ids.update(item["chunk_id"] for item in [*sources, *citations, *resources])
            history.append(
                {
                    "question": question,
                    "answer": answer,
                    "assessment": assessment,
                    "question_sources": sources,
                }
            )
        active = {
            str(chunk_id)
            for chunk_id in published_chunks().filter(pk__in=cited_ids).values_list("pk", flat=True)
        }
        for item in history:
            for source in item["question_sources"]:
                source["current"] = source["chunk_id"] in active
            if assessment := item["assessment"]:
                for citation in assessment.get("citations", []):
                    citation["current"] = citation["chunk_id"] in active
                    if not citation["current"]:
                        citation.pop("quote", None)
                assessment["learning_resources"] = [
                    {**resource, "current": True}
                    for resource in assessment.get("learning_resources", [])
                    if resource["chunk_id"] in active
                ]
        return Response(HistoryItem(history, many=True).data)


class SessionSummary(SessionView):
    @extend_schema(responses=SummaryOutput)
    @transaction.atomic
    def get(self, request, pk):
        session = owner_session(request, pk)
        if session.status not in services.TERMINAL:
            raise AccountError(
                "Summary is available once the interview ends.", "INTERVIEW_NOT_ENDED", 409
            )
        return Response(SummaryOutput(session.summary).data)
