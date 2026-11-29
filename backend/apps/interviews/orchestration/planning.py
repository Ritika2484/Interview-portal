import re

from apps.interviews.grounding import TECHNICAL_TYPES
from apps.interviews.intelligence import ANGLES, safe_text
from apps.interviews.models import Difficulty, InterviewType
from apps.knowledge.models import Topic
from apps.knowledge.retrieval import TERMS, infer_topic, topic_terms

from .policy import MAX_FOLLOW_UPS
from .state import ProfileSignals, Slot

SKILL_CATEGORIES = {
    "technical_skills",
    "tools_and_technologies",
    "required_skills",
    "preferred_skills",
}


def preferences(profile):
    if not profile:
        return {}
    from_profile = profile.interview_preferences or {}
    raw_skills = [*(profile.technical_skills or [])[:20], profile.target_job_role]
    return {
        "topics": list(
            dict.fromkeys(
                topic for value in raw_skills if (topic := infer_topic(safe_text(value, 120)))
            )
        ),
        "behavioral_first": "behavioral" in from_profile.get("categories", []),
    }


def profile_analysis(configuration):
    context = configuration.context
    saved = context.get("preferences", {})
    scopes = []
    for section in ("job", "resume"):
        for item in context.get(section, []):
            if item["category"] not in SKILL_CATEGORIES:
                continue
            value = safe_text(item["value"], 120)
            if topic := infer_topic(value):
                generic = Topic(topic).label.lower()
                matching = [term for term in topic_terms(value, topic) if term != generic]
                slot = Slot(topic=topic, focus=max(matching, key=len, default=generic))
                if slot not in scopes:
                    scopes.append(slot)
    role_topic = infer_topic(safe_text(configuration.job_role, 120))
    topics = list(
        dict.fromkeys(
            [
                *(slot.topic for slot in scopes),
                *([role_topic] if role_topic else []),
                *saved.get("topics", []),
            ]
        )
    )
    return ProfileSignals(
        topics=topics[:9],
        scopes=scopes[:20],
        has_resume=bool(context.get("resume")),
        has_job=bool(context.get("job")),
        behavioral_first=saved.get("behavioral_first", False),
    )


def build_plan(configuration, profile):
    interview_type = configuration.interview_type
    focus = [Slot(focus=angle) for angle in ANGLES[interview_type]]
    if interview_type in TECHNICAL_TYPES:
        scope = configuration.knowledge_topic
        if interview_type == InterviewType.SYSTEM_DESIGN and not scope:
            scope = Topic.SYSTEM_DESIGN
        topics = [Topic(scope)] if scope else profile.topics
        if topics:
            choices = []
            for topic in topics:
                specific = [item for item in profile.scopes if item.topic == topic]
                terms = [Slot(topic=topic, focus=term) for term in TERMS[topic][1:]]
                specific = [item for item in specific if item.focus != Topic(topic).label.lower()]
                choices.append(list(dict.fromkeys([*specific, *terms])))
            focus = list(
                dict.fromkeys(
                    row[index]
                    for index in range(max(map(len, choices)))
                    for row in choices
                    if index < len(row)
                )
            )
    elif profile.behavioral_first and interview_type == InterviewType.BEHAVIORAL:
        focus = [*focus[2:3], *focus[:2], *focus[3:]]
    return [focus[index % len(focus)] for index in range(configuration.question_count)]


def next_difficulty(prior, scores):
    levels = list(Difficulty)
    level = levels.index(prior)
    if len(scores) == 2:
        if all(score >= 80 for score in scores):
            level += 1
        elif all(score < 40 for score in scores):
            level -= 1
    return levels[max(0, min(level, len(levels) - 1))]


def choose_follow_up(work, *, followups, primary_count, minimum_coverage):
    limit = min(MAX_FOLLOW_UPS, work.configuration.question_count // 3)
    uncovered = max(0, minimum_coverage - primary_count)
    return (
        work.follow_up
        and followups < limit
        and work.position + uncovered <= work.configuration.question_count
    )


def follow_up_target(work):
    review = getattr(work.answer, "evaluation", None)
    key = "explanation"
    concept = ""
    if review:
        dimensions = {item["key"]: item for item in review.rubric["dimensions"]}
        weak = sorted(
            (
                item
                for item in review.result["dimensions"]
                if item["score"] is not None and item["score"] < 3 and item["key"] in dimensions
            ),
            key=lambda item: item["score"],
        )
        if weak:
            key = weak[0]["key"]
        for finding in review.result.get("missing_or_incorrect_concepts", []):
            if finding["dimension"] == key:
                label = safe_text(finding["concept"], 75)
                topic = infer_topic(label)
                if topic:
                    concept = max(topic_terms(label, topic), key=len)
                    break
    return key, concept


def follow_up_prompt(work, key):
    review = getattr(work.answer, "evaluation", None)
    for item in review.rubric["dimensions"] if review else []:
        if item["key"] == key and re.fullmatch(r"[a-z_]{1,40}", key):
            return item["follow_up"]
    return ""
