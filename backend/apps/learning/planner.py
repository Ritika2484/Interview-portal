import hashlib
import json
from collections import Counter
from dataclasses import dataclass

from apps.knowledge.models import SourceKind
from apps.knowledge.retrieval import LEARNING_KINDS, retrieve

from .evidence import ROLE_TOKENS, alias_match, best_skill, words
from .models import AssessmentState, TaskKind

MAX_FOCUS = 6
REVIEW_OFFSETS = (1, 3, 7, 14)
STATUS_POINTS = {
    AssessmentState.INSUFFICIENT: 6,
    AssessmentState.DEVELOPING: 14,
    AssessmentState.MIXED: 18,
    AssessmentState.WEAK: 36,
    AssessmentState.STRONG: 0,
}
ACTIVITIES = {
    TaskKind.ASSESS: (
        "Attempt the practice question unaided. Note what you can explain and what needs checking."
    ),
    TaskKind.STUDY: "Review the concept, build a small example, and explain why it works.",
    TaskKind.PREREQUISITE: (
        "Practice this prerequisite with a small example before tackling the dependent skill."
    ),
    TaskKind.REVIEW: (
        "Recall the idea without notes, retry the question, and check your reasoning."
    ),
}


@dataclass(frozen=True)
class Priority:
    skill: object
    score: int
    evidence: dict


def matching_skills(items, categories, skills, *, verified=False):
    return {
        match.key
        for item in items
        if item.get("category") in categories
        and (not verified or (item.get("evidence") or {}).get("quote"))
        and (match := best_skill(item.get("value"), skills))
    }


def prioritize(plan, skills, summaries):
    job = plan.job_description
    resume = plan.resume
    findings = job.extracted if job and job.status == "completed" else []
    approved = resume.corrections or [] if resume and resume.status == "completed" else []
    required_skills = matching_skills(findings, {"required_skills"}, skills)
    preferred_skills = matching_skills(findings, {"preferred_skills"}, skills)
    reviewed_skills = matching_skills(
        approved,
        {"technical_skills", "tools_and_technologies", "soft_skills"},
        skills,
        verified=True,
    )
    role_tokens = words(plan.target_role).split()
    role_topics = {topic for token in role_tokens for topic in ROLE_TOKENS.get(token, ())}
    rows = []
    for skill in skills:
        required = skill.key in required_skills
        preferred = skill.key in preferred_skills
        supported = skill.key in reviewed_skills
        role = bool(alias_match(plan.target_role, skill.aliases) or skill.topic_id in role_topics)
        progress = summaries[skill.key]
        status = progress["assessment_state"]
        points = {
            "required_skill": 60 if required else 0,
            "preferred_skill": 30 if preferred and not required else 0,
            "target_role": 24 if role else 0,
            "reviewed_resume_evidence": 6 if supported else 0,
            "assessment_history": STATUS_POINTS[status],
        }
        rows.append(
            Priority(
                skill,
                sum(points.values()),
                {
                    "priority_factors": points,
                    "job_description_id": str(job.pk) if required or preferred else None,
                    "resume_id": str(resume.pk) if supported else None,
                    "resume_revision": resume.revision if supported else None,
                    "progress": progress,
                },
            )
        )
    return sorted(rows, key=lambda row: (-row.score, row.skill.order, row.skill.key))


def include_prerequisites(rank, by_key):
    seen = {}

    def add(item, path):
        key = item.skill.key
        if key in path:
            raise ValueError("The learning taxonomy contains a prerequisite cycle.")
        if key not in seen:
            for prerequisite in item.skill.prerequisites.all():
                add(by_key[prerequisite.key], {*path, key})
            seen[key] = item

    for entry in rank:
        add(entry, set())
    return seen


def sources(skill):
    topic = skill.topic.knowledge_topic
    if not topic:
        return None, None
    query = f"{skill.label} {' '.join(skill.aliases[:3])}"
    resource = retrieve(query, topic=topic, kinds=LEARNING_KINDS, k=2)
    practice = retrieve(query, topic=topic, kinds=(SourceKind.QUESTION,), k=2)
    return (
        resource[0].chunk.pk if resource else None,
        practice[0].chunk.pk if practice else None,
    )


def fingerprint(rows, references):
    values = [
        [key, row.score, row.evidence, [str(item) if item else None for item in references[key]]]
        for key, row in rows.items()
    ]
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class Slot:
    day: int
    skill: str
    kind: str


def schedule(duration, first_day, roots, choices, kept):
    occupied = {task.day: task for task in kept}
    first_practice = {}
    reviewed = Counter()
    covered = set()
    cursor = 0
    result = []

    def status(key):
        return choices[key].evidence["progress"]["assessment_state"]

    def next_skill(key):
        for parent in choices[key].skill.prerequisites.all():
            if parent.key not in covered and status(parent.key) != AssessmentState.STRONG:
                return next_skill(parent.key)
        return key

    def track(slot):
        if slot.skill not in choices:
            return
        covered.add(slot.skill)
        if slot.kind == TaskKind.REVIEW:
            reviewed[slot.skill] += 1
        else:
            first_practice.setdefault(slot.skill, slot.day)

    for day in range(1, duration + 1):
        if day in occupied:
            item = occupied[day]
            if item.completed_at:
                track(Slot(day, item.recommendation.skill_id, item.kind))
            continue
        if day < first_day:
            continue
        due = [
            key
            for key, earlier in first_practice.items()
            if status(key) == AssessmentState.WEAK
            and reviewed[key] < len(REVIEW_OFFSETS)
            and day >= earlier + REVIEW_OFFSETS[reviewed[key]]
        ]
        if due:
            key = max(due, key=lambda value: choices[value].score)
            slot = Slot(day, key, TaskKind.REVIEW)
        else:
            target = roots[cursor % len(roots)].skill.key
            key = next_skill(target)
            if key == target:
                cursor += 1
            kind = (
                TaskKind.PREREQUISITE
                if key != target
                else TaskKind.ASSESS
                if status(key) == AssessmentState.INSUFFICIENT
                else TaskKind.STUDY
            )
            slot = Slot(day, key, kind)
        track(slot)
        result.append(slot)
    return result
