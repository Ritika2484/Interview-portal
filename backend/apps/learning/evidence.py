import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from apps.ai_services.extraction import INSTRUCTION
from apps.feedback.models import AnswerEvaluation, EvaluationStatus
from apps.interviews.models import InterviewType, SessionStatus
from apps.knowledge.retrieval import UNTRUSTED, published_chunks

from .models import AssessmentState, Skill, Topic, UserSkillProgress

ASSESSMENT_WINDOW = 5
ROLE_TOKENS = {
    "backend": ("rest_apis", "sql"),
    "web": ("rest_apis",),
    "database": ("sql",),
    "data": ("sql", "python"),
    "distributed": ("system_design", "networking"),
    "frontend": ("rest_apis",),
}
NONTECHNICAL = {
    InterviewType.BEHAVIORAL: ("behavioral", "behavioral-star"),
    InterviewType.HR: ("hr", "hr-alignment"),
    InterviewType.PROJECT: ("projects", "project-contribution"),
    InterviewType.RESUME: ("projects", "project-contribution"),
}


def words(text):
    if not isinstance(text, str) or INSTRUCTION.search(text) or UNTRUSTED.search(text):
        return ""
    return " ".join(re.findall(r"[a-z0-9]+", text.casefold()))


def alias_match(value, aliases):
    text = f" {words(value)} "
    return max(
        (
            len(alias)
            for term in aliases
            if (alias := words(term))
            and any(f" {alias}{suffix} " in text for suffix in ("", "s", "es"))
        ),
        default=0,
    )


def catalog():
    return list(Skill.objects.select_related("topic").prefetch_related("prerequisites"))


def best_skill(prompt, skills, scope=None):
    scoped = [skill for skill in skills if not scope or skill.topic_id == scope]
    if not scoped:
        return None
    ranked = [(alias_match(prompt, skill.aliases), skill) for skill in scoped]
    rank, skill = max(ranked, key=lambda item: item[0])
    return skill if rank else None


@dataclass(frozen=True)
class Observation:
    session_id: str
    evaluation_id: str
    score: int
    ended_at: str
    rubric_key: str
    rubric_version: str
    difficulty: str
    source_ids: tuple[str, ...]


def citation_id(citation):
    try:
        return str(UUID(citation["chunk_id"]))
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def factual_dimensions(review, source_topics):
    result = defaultdict(lambda: defaultdict(set))
    for field in ("correct_concepts", "missing_or_incorrect_concepts"):
        for finding in review.result.get(field, ()):
            key = citation_id(finding.get("citation", {}))
            topic = source_topics.get(key)
            if topic:
                result[finding["dimension"]][topic].add(key)
    return result


def assessment_target(review, skills, by_key, source_topics):
    question = review.answer.question
    config = question.session.configuration
    dimensions = {item["key"]: item["score"] for item in review.result.get("dimensions", ())}
    sources = {}
    if config.interview_type in NONTECHNICAL:
        scope, fallback = NONTECHNICAL[config.interview_type]
        skill = best_skill(question.prompt, skills, scope) or by_key.get(fallback)
        dimension = {
            "behavioral-star": "star",
            "behavioral-outcomes": "outcomes",
            "hr-alignment": "role_alignment",
            "project-contribution": "contribution",
        }.get(skill.key if skill else "")
    else:
        dimension = (
            "feasibility" if config.interview_type == InterviewType.SYSTEM_DESIGN else "correctness"
        )
        sources = factual_dimensions(review, source_topics).get(dimension, {})
        topics = set(sources)
        declared = question.planned_topic or config.knowledge_topic
        if declared:
            topics &= {declared}
        # A scoped question needs a recognizable skill and a current citation for its topic.
        skill = best_skill(question.prompt, [item for item in skills if item.topic_id in topics])
    value = dimensions.get(dimension)
    if skill and type(value) is int and 0 <= value <= 4:
        return skill, value * 25, tuple(sorted(sources.get(skill.topic_id, ())))
    return None


def collect(owner_id, skills):
    reviews = list(
        AnswerEvaluation.objects.filter(
            answer__question__session__owner_id=owner_id,
            answer__question__session__status=SessionStatus.COMPLETED,
            answer__question__session__ended_at__isnull=False,
            answer__question__follow_up_to__isnull=True,
            status=EvaluationStatus.SCORED,
            aggregate_score__isnull=False,
        )
        .select_related("answer__question__session__configuration")
        .defer("answer__text", "retrieved_sources", "attempts")
        .order_by("-answer__question__session__ended_at", "-created_at", "id")
    )
    ids = {
        key
        for review in reviews
        for field in ("correct_concepts", "missing_or_incorrect_concepts")
        for finding in review.result.get(field, ())
        if (key := citation_id(finding.get("citation", {})))
    }
    source_topics = {
        str(pk): topic
        for pk, topic in published_chunks().filter(pk__in=ids).values_list("id", "document__topic")
    }
    by_key = {skill.key: skill for skill in skills}
    skill_rows, topic_rows = defaultdict(list), defaultdict(list)
    for review in reviews:
        target = assessment_target(review, skills, by_key, source_topics)
        if not target:
            continue
        skill, score, source_ids = target
        question = review.answer.question
        session = question.session
        observation = Observation(
            str(session.pk),
            str(review.pk),
            score,
            session.ended_at.isoformat(),
            review.rubric["key"],
            review.rubric["version"],
            question.planned_difficulty or session.configuration.difficulty,
            source_ids,
        )
        skill_rows[skill.key].append(observation)
        topic_rows[skill.topic_id].append(observation)
    return (
        {skill.key: summarize(skill_rows[skill.key]) for skill in skills},
        {topic.key: summarize(topic_rows[topic.key]) for topic in Topic.objects.order_by("key")},
    )


def summarize(rows):
    cohort = {}
    sessions = defaultdict(list)
    different = set()
    if rows:
        latest = rows[0]
        cohort = {
            "rubric_key": latest.rubric_key,
            "rubric_version": latest.rubric_version,
            "difficulty": latest.difficulty,
        }
        for row in rows:
            if any(getattr(row, key) != value for key, value in cohort.items()):
                different.add(row.session_id)
            elif row.session_id in sessions or len(sessions) < ASSESSMENT_WINDOW:
                sessions[row.session_id].append(row)
    observations = [
        {
            "session_id": key,
            "ended_at": items[0].ended_at,
            "evaluation_ids": [item.evaluation_id for item in items],
            "evidence_chunk_ids": sorted({key for item in items for key in item.source_ids}),
            "score": round(sum(item.score for item in items) / len(items), 2),
        }
        for key, items in sessions.items()
    ]
    scores = [item["score"] for item in observations]
    weak, strong = sum(score < 50 for score in scores), sum(score >= 75 for score in scores)
    state = AssessmentState.INSUFFICIENT
    if len(scores) >= 2:
        if weak and strong:
            state = AssessmentState.MIXED
        elif weak >= 2:
            state = AssessmentState.WEAK
        elif strong >= 2:
            state = AssessmentState.STRONG
        else:
            state = AssessmentState.DEVELOPING
    return {
        "assessment_state": state,
        "samples": len(scores),
        "average": round(sum(scores) / len(scores), 2) if scores else None,
        "weak_sessions": weak,
        "strong_sessions": strong,
        "cohort": cohort or None,
        "other_cohort_sessions": len(different),
        "observations": observations,
    }


def synchronize(owner_id, summaries):
    skilled = [
        UserSkillProgress(
            owner_id=owner_id,
            skill_id=key,
            assessment_state=item["assessment_state"],
            samples=item["samples"],
            average=Decimal(str(item["average"])) if item["average"] is not None else None,
            evidence=item,
        )
        for key, item in summaries.items()
        if item["samples"]
    ]
    if skilled:
        UserSkillProgress.objects.bulk_create(
            skilled,
            update_conflicts=True,
            update_fields=["assessment_state", "samples", "average", "evidence", "updated_at"],
            unique_fields=["owner", "skill"],
        )
    UserSkillProgress.objects.filter(owner_id=owner_id).exclude(
        skill_id__in=[row.skill_id for row in skilled]
    ).delete()
