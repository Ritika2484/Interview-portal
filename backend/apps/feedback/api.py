from collections import Counter

from django.db import transaction
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.response import Response

from apps.accounts.errors import AccountError
from apps.interviews.api import CitationOutput, SessionView, owner_session
from apps.interviews.models import InterviewAnswer
from apps.interviews.services import TERMINAL
from apps.knowledge.retrieval import published_chunks

from .models import AnswerEvaluation, EvaluationStatus


class AnswerEvidenceOutput(serializers.Serializer):
    text = serializers.CharField()
    start = serializers.IntegerField()
    end = serializers.IntegerField()


class RubricRatingOutput(serializers.Serializer):
    key = serializers.CharField()
    label = serializers.CharField()
    weight = serializers.IntegerField()
    score = serializers.IntegerField(allow_null=True)
    answer_evidence = AnswerEvidenceOutput(allow_null=True)


class ConceptFindingOutput(serializers.Serializer):
    dimension = serializers.CharField()
    concept = serializers.CharField()
    status = serializers.ChoiceField(choices=["correct", "missing", "incorrect"])
    answer_evidence = AnswerEvidenceOutput(allow_null=True)
    citation = CitationOutput()


class AnswerExampleOutput(serializers.Serializer):
    template = serializers.CharField()
    citation = CitationOutput(allow_null=True)


class RetrievedSourceOutput(CitationOutput):
    in_context = serializers.BooleanField()


class FeedbackResultOutput(serializers.Serializer):
    dimensions = RubricRatingOutput(many=True)
    correct_concepts = ConceptFindingOutput(many=True)
    missing_or_incorrect_concepts = ConceptFindingOutput(many=True)
    suggestions = serializers.ListField(child=serializers.CharField())
    example_answer = AnswerExampleOutput()
    follow_up_questions = serializers.ListField(child=serializers.CharField())
    citations = CitationOutput(many=True)
    learning_resources = CitationOutput(many=True)
    limitations = serializers.ListField(child=serializers.CharField())


class FeedbackOutput(serializers.Serializer):
    id = serializers.UUIDField()
    answer_id = serializers.UUIDField()
    question_id = serializers.UUIDField(source="answer.question_id")
    rubric_key = serializers.CharField(source="rubric.key")
    rubric_version = serializers.CharField(source="rubric.version")
    rubric_anchors = serializers.ListField(source="rubric.anchors", child=serializers.CharField())
    prompt_version = serializers.CharField()
    provider = serializers.CharField()
    model_identifier = serializers.CharField()
    status = serializers.ChoiceField(choices=EvaluationStatus.choices)
    aggregate_score = serializers.FloatField(allow_null=True)
    retrieved_sources = RetrievedSourceOutput(many=True)
    result = FeedbackResultOutput()
    created_at = serializers.DateTimeField()


class RecurringItem(serializers.Serializer):
    label = serializers.CharField()
    kind = serializers.ChoiceField(choices=["rubric", "concept"])
    answer_count = serializers.IntegerField()


class SessionFeedbackOutput(serializers.Serializer):
    total_answers = serializers.IntegerField()
    evaluated_answers = serializers.IntegerField()
    scored_answers = serializers.IntegerField()
    average_score = serializers.FloatField(allow_null=True)
    rubric_version = serializers.CharField(allow_null=True)
    repeated_knowledge_gaps = RecurringItem(many=True)
    repeated_strengths = RecurringItem(many=True)
    limitations = serializers.ListField(child=serializers.CharField())


def active_sources(evaluations):
    ids = {
        source["chunk_id"] for evaluation in evaluations for source in evaluation.retrieved_sources
    }
    return {str(pk) for pk in published_chunks().filter(pk__in=ids).values_list("pk", flat=True)}


def current_citation(citation, active):
    result = {**citation, "current": citation["chunk_id"] in active}
    if not result["current"]:
        result.pop("quote", None)
    return result


def with_current_sources(evaluation, active):
    result = evaluation.result
    current = [
        result["example_answer"].get("citation"),
        *result["citations"],
        *(
            finding["citation"]
            for finding in (*result["correct_concepts"], *result["missing_or_incorrect_concepts"])
        ),
    ]
    if any(item and item["chunk_id"] not in active for item in current):
        result["limitations"] = [*result["limitations"], "historical_source_unavailable"]
    for field in ("correct_concepts", "missing_or_incorrect_concepts"):
        result[field] = [
            {**finding, "citation": current_citation(finding["citation"], active)}
            for finding in result[field]
        ]
    for field in ("citations", "learning_resources"):
        result[field] = [
            current_citation(item, active)
            for item in result[field]
            if field != "learning_resources" or item["chunk_id"] in active
        ]
    example = result["example_answer"]
    if example["citation"]:
        example["citation"] = current_citation(example["citation"], active)
    evaluation.retrieved_sources = [
        current_citation(item, active) for item in evaluation.retrieved_sources
    ]
    return evaluation


def recurrence(evaluations, active):
    gaps, strengths = Counter(), Counter()
    for evaluation in evaluations:
        result = evaluation.result
        for counts, findings, ranks in (
            (gaps, result["missing_or_incorrect_concepts"], {0, 1, 2}),
            (strengths, result["correct_concepts"], {3, 4}),
        ):
            counts.update(
                {
                    ("rubric", rating["label"])
                    for rating in result["dimensions"]
                    if rating["score"] in ranks
                }
                | {
                    ("concept", finding["concept"].casefold())
                    for finding in findings
                    if finding["citation"]["chunk_id"] in active
                }
            )

    def summarize(counter):
        return [
            {"kind": kind, "label": label, "answer_count": count}
            for (kind, label), count in sorted(
                counter.items(), key=lambda item: (-item[1], item[0])
            )
            if count >= 2
        ][:10]

    return summarize(gaps), summarize(strengths)


def require_terminal(session):
    if session.status not in TERMINAL:
        raise AccountError(
            "Feedback is available once the interview ends.", "INTERVIEW_NOT_ENDED", 409
        )


def summarize_feedback(session, evaluations, active):
    total = InterviewAnswer.objects.filter(question__session=session).count()
    gaps, strengths = recurrence(evaluations, active)
    versions = {item.rubric["version"] for item in evaluations}
    scores = [item.aggregate_score for item in evaluations if item.aggregate_score is not None]
    limitations = ["practice_feedback_only"]
    if len(evaluations) < total:
        limitations.append("some_answers_have_no_rubric_feedback")
    if len(scores) < total:
        limitations.append("some_answers_are_unscored")
    if len(versions) > 1:
        limitations.append("rubric_versions_differ")
    return {
        "total_answers": total,
        "evaluated_answers": len(evaluations),
        "scored_answers": len(scores),
        "rubric_version": next(iter(versions), None) if len(versions) == 1 else None,
        "average_score": float(round(sum(scores) / len(scores), 2))
        if scores and len(versions) == 1
        else None,
        "repeated_knowledge_gaps": gaps,
        "repeated_strengths": strengths,
        "limitations": limitations,
    }


class QuestionFeedback(SessionView):
    @extend_schema(responses={200: FeedbackOutput, 404: None, 409: None})
    @transaction.atomic
    def get(self, request, pk, question_id):
        session = owner_session(request, pk)
        get_object_or_404(session.questions, pk=question_id)
        require_terminal(session)
        review = (
            AnswerEvaluation.objects.select_related("answer")
            .filter(answer__question_id=question_id)
            .first()
        )
        if not review:
            raise AccountError(
                "Rubric feedback is unavailable for this answer.", "NO_FEEDBACK", 404
            )
        data = FeedbackOutput(with_current_sources(review, active_sources([review]))).data
        return Response(data)


class SessionFeedback(SessionView):
    @extend_schema(responses={200: SessionFeedbackOutput, 409: None})
    @transaction.atomic
    def get(self, request, pk):
        session = owner_session(request, pk)
        require_terminal(session)
        evaluations = list(AnswerEvaluation.objects.filter(answer__question__session=session))
        return Response(
            SessionFeedbackOutput(
                summarize_feedback(session, evaluations, active_sources(evaluations))
            ).data
        )
