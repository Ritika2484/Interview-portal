from datetime import timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.accounts.errors import AccountError
from apps.accounts.services import locked_session_user
from apps.jobs.models import JobDescription
from apps.resumes.models import Resume

from .evidence import catalog, collect, synchronize
from .models import (
    AssessmentState,
    CoachingStatus,
    LearningPlan,
    LearningTask,
    PracticeRecommendation,
    UserSkillProgress,
)
from .planner import (
    ACTIVITIES,
    MAX_FOCUS,
    fingerprint,
    include_prerequisites,
    prioritize,
    schedule,
    sources,
)

MAX_COACHING_ATTEMPTS = 4


def local_date(timezone_name):
    return timezone.localdate(timezone=ZoneInfo(timezone_name))


def get_input(owner, model, pk):
    eligible = model.objects.filter(owner=owner, status="completed")
    if model is Resume:
        eligible = eligible.defer("document", "source_text").exclude(corrections__isnull=True)
    else:
        eligible = eligible.defer("text")
    if pk:
        return get_object_or_404(eligible, pk=pk)
    return eligible.order_by("-updated_at", "-pk").first()


def coaching_provider(opt_in):
    provider, model = settings.ANALYSIS_PROVIDER, settings.ANALYSIS_MODEL
    has_key = {"openai": settings.OPENAI_API_KEY, "gemini": settings.GEMINI_API_KEY}.get(provider)
    return (provider, model) if opt_in and has_key and 0 < len(model) <= 120 else ("", "")


def recompute(owner_id, skills):
    summaries, topics = collect(owner_id, skills)
    synchronize(owner_id, summaries)
    return summaries, topics


def apply_schedule(plan, *, new=False):
    skills = catalog()
    summaries, _ = recompute(plan.owner_id, skills)
    today = local_date(plan.timezone)
    first_day = max(1, (today - plan.starts_on).days + 1)
    plan.needs_refresh = False
    plan.dispatch_after = None
    if first_day > plan.duration_days or not skills:
        plan.save(update_fields=["needs_refresh", "dispatch_after", "updated_at"])
        return plan
    rank = prioritize(plan, skills, summaries)
    roots = rank[:MAX_FOCUS]
    choices = include_prerequisites(roots, {row.skill.key: row for row in rank})
    references = {key: sources(row.skill) for key, row in choices.items()}
    signature = fingerprint(choices, references)
    if signature == plan.evidence_digest:
        pending = plan.coaching_until is not None and plan.coaching_until <= timezone.now()
        if pending:
            plan.coaching_status = CoachingStatus.UNAVAILABLE
            plan.coaching_lease = plan.coaching_until = None
        plan.save()
        return plan

    plan.recommendations.exclude(skill_id__in=choices).update(active=False)
    records = {}
    for key, choice in choices.items():
        resource, question = references[key]
        records[key], _ = PracticeRecommendation.objects.update_or_create(
            plan=plan,
            skill_id=key,
            defaults={
                "priority": choice.score,
                "assessment_state": choice.evidence["progress"]["assessment_state"],
                "evidence": choice.evidence,
                "resource_id": resource,
                "practice_source_id": question,
                "active": True,
            },
        )
    plan.tasks.filter(day__gte=first_day, completed_at__isnull=True).delete()
    kept = list(plan.tasks.select_related("recommendation").order_by("day"))
    slots = schedule(plan.duration_days, first_day, roots, choices, kept)
    LearningTask.objects.bulk_create(
        [
            LearningTask(
                plan=plan,
                recommendation=records[slot.skill],
                day=slot.day,
                scheduled_for=plan.starts_on + timedelta(days=slot.day - 1),
                kind=slot.kind,
                activity=ACTIVITIES[slot.kind],
            )
            for slot in slots
        ]
    )
    plan.evidence_digest = signature
    if not new:
        plan.revision += 1
    plan.coaching = {}
    plan.coaching_lease = plan.coaching_until = None
    if plan.provider and plan.coaching_attempts < MAX_COACHING_ATTEMPTS:
        plan.coaching_status = CoachingStatus.QUEUED
    elif plan.allow_external_ai:
        plan.coaching_status = CoachingStatus.UNAVAILABLE
    plan.save()
    return plan


@transaction.atomic
def create_plan(request, values):
    owner = locked_session_user(request)
    resume = (
        None
        if "resume_id" in values and values["resume_id"] is None
        else get_input(owner, Resume, values.get("resume_id"))
    )
    job = (
        None
        if "job_description_id" in values and values["job_description_id"] is None
        else get_input(owner, JobDescription, values.get("job_description_id"))
    )
    profile = getattr(owner, "profile", None)
    role = values.get("target_role") or (profile.target_job_role if profile else "")
    if not role and job:
        role = next(
            (item["value"][:200] for item in job.extracted if item["category"] == "title"), ""
        )
    role = role or "General software interviews"
    zone = profile.timezone if profile else "UTC"
    today = local_date(zone)
    duration = values["duration_days"]
    opt_in = values.get("allow_external_ai", False)
    prior = LearningPlan.objects.filter(owner=owner, active=True).select_for_update().first()
    if prior:
        same = (
            prior.starts_on == today
            and prior.duration_days == duration
            and prior.target_role == role
            and prior.resume_id == (resume.pk if resume else None)
            and prior.job_description_id == (job.pk if job else None)
            and prior.allow_external_ai == opt_in
        )
        if same:
            return prior, False
        prior.active = False
        prior.needs_refresh = False
        prior.coaching_lease = prior.coaching_until = None
        if prior.coaching_status in (CoachingStatus.QUEUED, CoachingStatus.PROCESSING):
            prior.coaching_status = CoachingStatus.UNAVAILABLE
        prior.save()
    provider, model = coaching_provider(opt_in)
    plan = LearningPlan.objects.create(
        owner=owner,
        target_role=role,
        duration_days=duration,
        timezone=zone,
        resume=resume,
        job_description=job,
        starts_on=today,
        ends_on=today + timedelta(days=duration - 1),
        allow_external_ai=opt_in,
        provider=provider,
        provider_model=model,
    )
    return apply_schedule(plan, new=True), True


def mark_refresh(owner_id, *, erased=False):
    if erased:
        UserSkillProgress.objects.filter(owner_id=owner_id).delete()
        PracticeRecommendation.objects.filter(plan__owner_id=owner_id).update(
            evidence={},
            assessment_state=AssessmentState.INSUFFICIENT,
        )
        plans = LearningPlan.objects.filter(owner_id=owner_id)
        plans.update(coaching={}, evidence_digest="", coaching_lease=None, coaching_until=None)
        plans.filter(allow_external_ai=True).update(coaching_status=CoachingStatus.UNAVAILABLE)
    LearningPlan.objects.filter(owner_id=owner_id, active=True).update(
        needs_refresh=True,
        dispatch_after=None,
    )


@transaction.atomic
def refresh_plan(plan_id, owner_id, *, requested=False):
    owner = get_user_model().objects.select_for_update().filter(pk=owner_id).first()
    if not owner:
        return None
    plan = (
        LearningPlan.objects.select_for_update(of=("self",))
        .select_related("resume", "job_description")
        .defer("resume__document", "resume__source_text", "job_description__text")
        .filter(
            pk=plan_id,
            owner=owner,
        )
        .first()
    )
    if not plan or not plan.active:
        return None
    return apply_schedule(plan) if requested or plan.needs_refresh else plan


@transaction.atomic
def complete_task(request, plan_id, task_id, completed):
    owner = locked_session_user(request)
    plan = get_object_or_404(LearningPlan.objects.select_for_update(), pk=plan_id, owner=owner)
    task = get_object_or_404(plan.tasks.select_related("recommendation__skill"), pk=task_id)
    if not plan.active:
        raise AccountError("This learning plan is archived.", "LEARNING_PLAN_ARCHIVED", 409)
    if completed != bool(task.completed_at):
        task.completed_at = timezone.now() if completed else None
        task.save(update_fields=["completed_at", "updated_at"])
    return task
