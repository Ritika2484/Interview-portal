import json
import re
import time
from copy import copy
from dataclasses import dataclass, field, replace
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context
from pydantic import TypeAdapter, ValidationError

from apps.feedback.evaluator import Outcome
from apps.feedback.models import AnswerEvaluation
from apps.interviews.grounding import RAG_BYTES, TECHNICAL_TYPES, Grounding, evidence_for
from apps.interviews.models import InterviewCheckpoint
from apps.interviews.services import TERMINAL, expired, locked_session
from apps.knowledge.retrieval import Hit, assemble, published_chunks

from .planning import (
    build_plan,
    choose_follow_up,
    follow_up_prompt,
    follow_up_target,
    next_difficulty,
    profile_analysis,
)
from .policy import GRAPH_INPUT_BYTES, MAX_TRANSITIONS, TURN_TIMEOUT_SECONDS, operation_key
from .state import GraphInput, GraphState, Slot

EVALUATION = TypeAdapter(Outcome)
QUESTION = TypeAdapter(tuple[str, bool, str, list[dict]])


class LostLease(RuntimeError):
    pass


class GraphLimit(RuntimeError):
    pass


@dataclass
class Execution:
    session_id: UUID
    lease: UUID
    operation: str
    work: object = None
    report_node: object = None
    learning_node: object = None
    deadline: float = field(default_factory=lambda: time.monotonic() + TURN_TIMEOUT_SECONDS)
    ground: Grounding | None = None
    usage: list = field(default_factory=list)
    output: dict | None = None
    effect_started: bool = False

    def validate_lease(self):
        session = locked_session(self.session_id)
        if not session:
            raise LostLease
        runtime = session.runtime
        terminal = session.status in TERMINAL
        if (
            runtime.lease_id != self.lease
            or not runtime.lease_until
            or runtime.lease_until <= timezone.now()
            or terminal != (self.operation == "report")
            or (terminal and not runtime.graph_report_pending)
        ):
            raise LostLease
        return session, runtime

    @transaction.atomic
    def load(self, initial):
        self.validate_lease()
        checkpoint, _ = InterviewCheckpoint.objects.get_or_create(
            session_id=self.session_id,
            operation=self.operation,
            defaults={"state": initial.model_dump(mode="json")},
        )
        self.output = checkpoint.output
        self.effect_started = checkpoint.effect_started
        self.usage[:] = checkpoint.usage
        state = GraphState.model_validate(checkpoint.state)
        if (state.stage, state.position) != (initial.stage, initial.position):
            raise ValueError("Checkpoint does not match the leased operation.")
        return state

    @transaction.atomic
    def start_effect(self):
        session, runtime = self.validate_lease()
        if expired(session, runtime, timezone.now()):
            return False
        checkpoint = InterviewCheckpoint.objects.get(
            session_id=self.session_id, operation=self.operation
        )
        if checkpoint.effect_started:
            return False
        checkpoint.effect_started = True
        checkpoint.save(update_fields=["effect_started", "updated_at"])
        self.effect_started = True
        return True

    @transaction.atomic
    def save(self, state, node, started, decision):
        self.validate_lease()
        checkpoint = InterviewCheckpoint.objects.get(
            session_id=self.session_id, operation=self.operation
        )
        checkpoint.state = state.model_dump(mode="json")
        checkpoint.output = self.output
        checkpoint.usage = self.usage
        event = {
            "node": node,
            "next": state.cursor,
            "step": state.transitions,
            "duration_ms": round((time.monotonic() - started) * 1000, 3),
            "decision": decision if re.fullmatch(r"[A-Za-z0-9_]{0,40}", decision) else "fallback",
        }
        checkpoint.trace = [*checkpoint.trace, event][-MAX_TRANSITIONS:]
        checkpoint.save(update_fields=["state", "output", "usage", "trace", "updated_at"])


def saved_plan(session_id):
    raw = (
        InterviewCheckpoint.objects.filter(session_id=session_id, operation="question:1")
        .values_list("state", flat=True)
        .first()
    )
    try:
        return GraphState.model_validate(raw).plan if raw else []
    except ValidationError:
        return []


def profile_node(state, ctx):
    return state.change(profile=profile_analysis(ctx.work.configuration), cursor="plan"), "snapshot"


def plan_node(state, ctx):
    plan = build_plan(ctx.work.configuration, state.profile)
    return state.change(plan=plan, cursor="supervisor"), "distributed"


def supervisor_node(state, ctx):
    work = ctx.work
    config = work.configuration
    if state.stage == "assessment":
        topic = work.question.planned_topic
        slot = Slot(topic=topic, focus="technical assessment") if topic else None
        return state.change(
            difficulty=work.question.planned_difficulty or config.difficulty,
            slot=slot,
            cursor="retrieval",
        ), "submitted_answer"
    if not state.plan or state.position > config.question_count:
        raise GraphLimit
    prior = config.session.questions.order_by("-position")
    primary = prior.filter(follow_up_to__isnull=True)
    primary_count = primary.count()
    used = prior.filter(follow_up_to__isnull=False).count()
    coverage = min(3, len(set(state.plan)))
    follow_up = choose_follow_up(
        work, followups=used, primary_count=primary_count, minimum_coverage=coverage
    )
    if follow_up:
        slot = state.plan[max(0, primary_count - 1)]
        difficulty = work.question.planned_difficulty or config.difficulty
    else:
        slot = state.plan[min(primary_count, len(state.plan) - 1)]
        previous = primary.values_list("planned_difficulty", flat=True).first()
        last_scores = list(
            AnswerEvaluation.objects.filter(
                answer__question__session_id=ctx.session_id,
                answer__question__follow_up_to__isnull=True,
            )
            .order_by("-answer__question__position")
            .values_list("aggregate_score", flat=True)[:2]
        )
        difficulty = next_difficulty(
            previous or config.difficulty, [score for score in last_scores if score is not None]
        )
    return state.change(
        slot=slot,
        difficulty=difficulty,
        follow_up=follow_up,
        cursor="followup" if follow_up else "retrieval",
    ), "followup_budget" if follow_up else "primary_coverage"


def followup_node(state, ctx):
    dimension, concept = follow_up_target(ctx.work)
    return state.change(
        target_dimension=dimension, target_concept=concept, cursor="retrieval"
    ), "rubric_focus"


def adjusted_work(state, work):
    config = copy(work.configuration)
    config.difficulty = state.difficulty or config.difficulty
    if state.slot and state.slot.topic:
        config.knowledge_topic = state.slot.topic
    payload = {**work.payload, "difficulty": config.difficulty}
    if state.stage == "question":
        payload["follow_up"] = state.follow_up
        if not state.follow_up:
            payload.pop("previous_question", None)
            payload.pop("previous_answer", None)
        plan = {
            "focus": state.slot.focus if state.slot else "",
            "target_dimension": state.target_dimension,
            "target_concept": state.target_concept,
        }
        if len(json.dumps(plan, ensure_ascii=False).encode()) < GRAPH_INPUT_BYTES - 40:
            payload["interview_plan"] = plan
    return replace(
        work,
        configuration=config,
        payload=payload,
        follow_up=state.follow_up,
    )


def retrieval_node(state, ctx):
    work = adjusted_work(state, ctx.work)
    if work.configuration.interview_type in TECHNICAL_TYPES:
        ctx.ground = evidence_for(
            work,
            planned_query=state.slot.focus if state.slot else "",
            allow_hosted_embeddings=False,
        )
    ids = [hit.chunk.id for hit in ctx.ground.hits] if ctx.ground else []
    return state.change(
        source_ids=ids,
        cursor="evaluation" if state.stage == "assessment" else "question",
    ), "references_found" if ids else "no_references"


def restored_grounding(state, ctx):
    if ctx.ground is not None or not state.source_ids:
        return ctx.ground
    rows = {
        chunk.id: Hit(chunk)
        for chunk in published_chunks().filter(pk__in=state.source_ids).select_related("document")
    }
    hits = [rows[pk] for pk in state.source_ids if pk in rows]
    return Grounding(
        hits,
        assemble(hits, min(settings.RAG_CONTEXT_TOKENS, RAG_BYTES - 50)),
        state.slot.focus if state.slot else "",
    )


def answer_or_question(state, ctx, *, fallback=""):
    from apps.interviews.tasks import decide

    work = adjusted_work(state, ctx.work)
    ground = restored_grounding(state, ctx) if not fallback else None
    assessment = state.stage == "assessment"
    reason = fallback or work.fallback_reason
    timeout = None
    if not fallback and work.call_provider and (not assessment or (ground and ground.context)):
        attempts = 2 if work.retry_reservation else 1
        timeout = min(
            8 if assessment else 15, int((ctx.deadline - time.monotonic() - 1) / attempts)
        )
        if timeout < 1:
            reason = "graph_time_budget"
        elif not ctx.start_effect():
            reason = "graph_recovery"
    if reason:
        work = replace(work, call_provider=False, fallback_reason=reason)
    focus = state.slot.focus if state.slot else ""
    clarification = ""
    if state.follow_up:
        clarification = (
            f"How would you check your explanation of {state.target_concept} with a small example?"
            if state.target_concept
            else follow_up_prompt(work, state.target_dimension)
        )
    result, reason = decide(
        work,
        ctx.usage,
        ground=ground,
        focus=focus,
        follow_up_prompt=clarification,
        provider_timeout=timeout,
        expected_topic=state.slot.topic if state.slot and not state.follow_up else None,
    )
    adapter = EVALUATION if assessment else QUESTION
    ctx.output = {"result": adapter.dump_python(result, mode="json"), "reason": reason}
    return state.change(cursor="done"), reason or "validated"


def report_node(state, ctx):
    ctx.output = ctx.report_node(ctx.session_id, state.plan)
    return state.change(cursor="learning"), "aggregated"


def learning_node(state, ctx):
    ctx.output["learning_plan"] = ctx.learning_node(ctx.session_id, ctx.output)
    return state.change(cursor="done"), "practice_tasks"


def wrap(name, node):
    def run(inputs: GraphInput, runtime: Runtime[Execution]):
        ctx = runtime.context
        start = time.monotonic()
        state = GraphState.model_validate(inputs["state"])
        if start >= ctx.deadline or state.transitions >= MAX_TRANSITIONS:
            raise GraphLimit
        updated, decision = node(state, ctx)
        updated = updated.change(transitions=state.transitions + 1)
        ctx.save(updated, name, start, decision)
        return {"state": updated.model_dump(mode="json")}

    return run


def route(inputs):
    return GraphState.model_validate(inputs["state"]).cursor


def compile_graph():
    graph = StateGraph(GraphInput, context_schema=Execution)
    nodes = {
        "profile": profile_node,
        "plan": plan_node,
        "supervisor": supervisor_node,
        "followup": followup_node,
        "retrieval": retrieval_node,
        "question": answer_or_question,
        "evaluation": answer_or_question,
        "report": report_node,
        "learning": learning_node,
    }
    routes = {name: name for name in nodes} | {"done": END}
    for name, node in nodes.items():
        graph.add_node(name, wrap(name, node))
    for source in [START, *nodes]:
        graph.add_conditional_edges(source, route, routes)
    return graph.compile()


GRAPH = compile_graph()


def invoke(ctx, initial):
    state = ctx.load(initial)
    if state.cursor == "done":
        return state
    with tracing_context(enabled=False):
        result = GRAPH.invoke(
            {"state": state.model_dump(mode="json")},
            {"recursion_limit": MAX_TRANSITIONS + 1},
            context=ctx,
        )
    return GraphState.model_validate(result["state"])


def run_turn(work, usage):
    session_id = work.configuration.session_id
    plan = saved_plan(session_id)
    ctx = Execution(
        session_id, work.lease, operation_key(work.stage, work.position, work.answer), work=work
    )
    initial = GraphState(
        stage=work.stage,
        position=work.position,
        plan=plan,
        cursor="profile" if not plan and work.stage == "question" else "supervisor",
    )
    try:
        state = invoke(ctx, initial)
    except (GraphLimit, GraphRecursionError):
        state = ctx.load(initial)
        state, reason = answer_or_question(state, ctx, fallback="graph_limit")
        ctx.save(state, "supervisor", time.monotonic(), reason)
    usage.extend(ctx.usage)
    adapter = EVALUATION if work.stage == "assessment" else QUESTION
    return adapter.validate_python(ctx.output["result"]), ctx.output["reason"], state
