from collections import Counter

from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.response import Response

from apps.feedback.api import SessionFeedbackOutput, current_citation
from apps.interviews.api import CitationOutput, SessionView, owner_session
from apps.interviews.models import OrchestrationMode
from apps.interviews.services import TERMINAL
from apps.knowledge.retrieval import published_chunks

from .policy import MAX_FOLLOW_UPS, MAX_TRANSITIONS, TURN_TIMEOUT_SECONDS
from .workflow import saved_plan


class TopicAllocationOutput(serializers.Serializer):
    topic = serializers.CharField()
    planned = serializers.IntegerField()


class TopicCoverageOutput(TopicAllocationOutput):
    asked = serializers.IntegerField()


class LearningTaskOutput(serializers.Serializer):
    focus = serializers.CharField()
    practice = serializers.CharField()
    resource = CitationOutput(allow_null=True)
    observations = serializers.IntegerField()


class AdaptiveReportOutput(serializers.Serializer):
    completion_reason = serializers.CharField()
    questions_asked = serializers.IntegerField()
    follow_ups = serializers.IntegerField()
    topic_coverage = TopicCoverageOutput(many=True)
    feedback = SessionFeedbackOutput()
    learning_plan = LearningTaskOutput(many=True)


class OrchestrationOutput(serializers.Serializer):
    mode = serializers.ChoiceField(choices=OrchestrationMode.choices)
    reserved_tokens = serializers.IntegerField()
    reserved_cost_micros = serializers.IntegerField()
    cost_limit_micros = serializers.IntegerField(allow_null=True)
    transitions_per_operation_limit = serializers.IntegerField(allow_null=True)
    execution_seconds_per_operation = serializers.IntegerField(allow_null=True)
    follow_up_limit = serializers.IntegerField(allow_null=True)
    topic_distribution = TopicAllocationOutput(many=True)
    report_status = serializers.ChoiceField(
        choices=["not_applicable", "active", "pending", "ready", "unavailable"]
    )
    report = AdaptiveReportOutput(allow_null=True)


def current_report(report):
    tasks = report["learning_plan"]
    ids = {item["resource"]["chunk_id"] for item in tasks if item["resource"]}
    active = {str(pk) for pk in published_chunks().filter(pk__in=ids).values_list("pk", flat=True)}
    for item in tasks:
        source = item["resource"]
        if source:
            item["resource"] = (
                current_citation(source, active) if source["chunk_id"] in active else None
            )
    return report


class InterviewOrchestration(SessionView):
    @extend_schema(responses=OrchestrationOutput)
    @transaction.atomic
    def get(self, request, pk):
        session = owner_session(request, pk)
        runtime, config = session.runtime, session.configuration
        adaptive = config.orchestration == OrchestrationMode.LANGGRAPH
        distribution, report = [], None
        report_status = "not_applicable"
        if adaptive:
            counts = Counter(item.topic for item in saved_plan(session.pk) if item.topic)
            distribution = [
                {"topic": key, "planned": count} for key, count in sorted(counts.items())
            ]
            if session.status not in TERMINAL:
                report_status = "active"
            elif runtime.graph_report_pending:
                report_status = "pending"
            else:
                output = (
                    session.checkpoints.filter(operation="report", state__cursor="done")
                    .values_list("output", flat=True)
                    .first()
                )
                report = current_report(output) if output else None
                report_status = "ready" if report else "unavailable"
        return Response(
            OrchestrationOutput(
                {
                    "mode": config.orchestration,
                    "reserved_tokens": runtime.reserved_tokens,
                    "reserved_cost_micros": runtime.reserved_cost_micros,
                    "cost_limit_micros": config.orchestration_policy.get("cost_limit_micros"),
                    "transitions_per_operation_limit": MAX_TRANSITIONS if adaptive else None,
                    "execution_seconds_per_operation": TURN_TIMEOUT_SECONDS if adaptive else None,
                    "follow_up_limit": min(MAX_FOLLOW_UPS, config.question_count // 3)
                    if adaptive
                    else None,
                    "topic_distribution": distribution,
                    "report_status": report_status,
                    "report": report,
                }
            ).data
        )
