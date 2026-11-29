from collections import Counter
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.feedback.api import active_sources, summarize_feedback
from apps.feedback.models import AnswerEvaluation
from apps.interviews.models import InterviewSession, InterviewState
from apps.interviews.services import TERMINAL, locked_session

from .state import GraphState
from .workflow import Execution, invoke, saved_plan


def build_report(session_id, plan):
    session = InterviewSession.objects.get(pk=session_id)
    evaluations = list(AnswerEvaluation.objects.filter(answer__question__session_id=session_id))
    summary = session.summary
    questions = session.questions.all()
    coverage = Counter(
        questions.exclude(planned_topic="")
        .filter(follow_up_to__isnull=True)
        .values_list("planned_topic", flat=True)
    )
    planned = Counter(slot.topic for slot in plan if slot.topic)
    return {
        "completion_reason": summary.reason,
        "questions_asked": summary.questions_asked,
        "follow_ups": questions.filter(follow_up_to__isnull=False).count(),
        "topic_coverage": [
            {"topic": topic, "planned": planned[topic], "asked": coverage[topic]}
            for topic in sorted(planned.keys() | coverage.keys())
        ],
        "feedback": summarize_feedback(session, evaluations, active_sources(evaluations)),
    }


def build_learning_plan(session_id, report):
    evaluations = list(
        AnswerEvaluation.objects.filter(answer__question__session_id=session_id).order_by(
            "answer__question__position"
        )
    )
    active = active_sources(evaluations)
    tasks = []
    gaps = report["feedback"]["repeated_knowledge_gaps"]
    if not gaps:
        observed = dict.fromkeys(
            ("concept", item["concept"].casefold())
            for review in evaluations
            for item in review.result["missing_or_incorrect_concepts"]
            if item["citation"]["chunk_id"] in active
        )
        observed.update(
            dict.fromkeys(
                ("rubric", item["label"])
                for review in evaluations
                for item in review.result["dimensions"]
                if item["score"] is not None and item["score"] <= 2
            )
        )
        gaps = [{"kind": kind, "label": label, "answer_count": 1} for kind, label in observed]
    for gap in gaps[:3]:
        label, kind = gap["label"], gap["kind"]
        if kind == "rubric":
            dimension = next(
                (
                    item
                    for review in evaluations
                    for item in review.rubric["dimensions"]
                    if item["label"] == label
                ),
                None,
            )
            if dimension:
                tasks.append(
                    {
                        "focus": label,
                        "practice": dimension["advice"],
                        "resource": None,
                        "observations": gap["answer_count"],
                    }
                )
            continue
        related = next(
            (
                resource
                for review in evaluations
                if any(
                    item["concept"].casefold() == label and item["citation"]["chunk_id"] in active
                    for item in review.result["missing_or_incorrect_concepts"]
                )
                for resource in review.result["learning_resources"]
                if resource["chunk_id"] in active
                and label in f"{resource['section']} {resource['title']}".casefold()
            ),
            None,
        )
        tasks.append(
            {
                "focus": label,
                "practice": "Explain the concept with an example and check its result.",
                "resource": related,
                "observations": gap["answer_count"],
            }
        )
    if not tasks:
        tasks.append(
            {
                "focus": "Collect more practice evidence",
                "practice": "Answer two more questions and give a concrete example in each.",
                "resource": None,
                "observations": 0,
            }
        )
    return tasks


def dispatch_reports():
    from apps.interviews.tasks import process_graph_report

    now = timezone.now()
    with transaction.atomic():
        ids = list(
            InterviewState.objects.select_for_update(of=("self",), skip_locked=True)
            .filter(graph_report_pending=True, session__status__in=TERMINAL)
            .filter(Q(dispatch_after__isnull=True) | Q(dispatch_after__lte=now))
            .filter(Q(lease_until__isnull=True) | Q(lease_until__lte=now))
            .order_by("session_id")
            .values_list("session_id", flat=True)[:20]
        )
        InterviewState.objects.filter(session_id__in=ids).update(
            dispatch_after=now + timedelta(seconds=30)
        )
    for session_id in ids:
        process_graph_report.delay(str(session_id))


@transaction.atomic
def claim_report(session_id):
    import uuid

    session = locked_session(session_id)
    if not session or session.status not in TERMINAL:
        return None
    runtime = session.runtime
    now = timezone.now()
    if not runtime.graph_report_pending or (runtime.lease_until and runtime.lease_until > now):
        return None
    if runtime.lease_id:
        runtime.interrupted_attempts += 1
        if runtime.interrupted_attempts >= 2:
            runtime.graph_report_pending = False
            runtime.lease_id = runtime.lease_until = runtime.dispatch_after = None
            runtime.save()
            return None
    runtime.lease_id = uuid.uuid4()
    runtime.lease_until = now + timedelta(seconds=60)
    runtime.save()
    return session.pk, runtime.lease_id


@transaction.atomic
def finish_report(context):
    _, runtime = context.validate_lease()
    runtime.graph_report_pending = False
    runtime.lease_id = runtime.lease_until = runtime.dispatch_after = None
    runtime.save()


def process_report(session_id):
    lease = claim_report(session_id)
    if not lease:
        return
    context = Execution(
        *lease, operation="report", report_node=build_report, learning_node=build_learning_plan
    )
    plan = saved_plan(session_id)
    invoke(context, GraphState(stage="report", cursor="report", plan=plan))
    finish_report(context)
