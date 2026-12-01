"""Reserve a conservative amount before a hosted request leaves the application."""

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime

from django.conf import settings
from django.db import DatabaseError, transaction
from django.db.models import F

from .models import HostedUsageWindow

owner_context = ContextVar("hosted_budget_owner", default=None)
logger = logging.getLogger(__name__)


class BudgetDenied(Exception):
    pass


@contextmanager
def budget_owner(owner_id):
    token = owner_context.set(owner_id)
    try:
        yield
    finally:
        owner_context.reset(token)


@transaction.atomic
def reserve(operation):
    today = datetime.now(UTC).date()
    month = today.replace(day=1)
    rate = settings.AI_RESERVATION_MICROS.get(operation, 0)
    if not rate or not settings.AI_MONTHLY_LIMIT_MICROS:
        raise BudgetDenied("HOSTED_AI_DISABLED")
    owner = owner_context.get()
    platform, _ = HostedUsageWindow.objects.select_for_update().get_or_create(
        key=f"platform:{month}", defaults={"starts_on": month}
    )
    if platform.reserved_micros + rate > settings.AI_MONTHLY_LIMIT_MICROS:
        raise BudgetDenied("AI_PLATFORM_LIMIT")
    windows = [platform]
    if owner:
        user, _ = HostedUsageWindow.objects.select_for_update().get_or_create(
            key=f"user:{today}:{owner}", defaults={"starts_on": today, "owner_id": owner}
        )
        if (
            user.calls >= settings.AI_USER_DAILY_CALLS
            or user.reserved_micros + rate > settings.AI_USER_DAILY_LIMIT_MICROS
        ):
            raise BudgetDenied("AI_DAILY_LIMIT")
        windows.append(user)
    keys = [window.pk for window in windows]
    HostedUsageWindow.objects.filter(pk__in=keys).update(
        calls=F("calls") + 1, reserved_micros=F("reserved_micros") + rate
    )
    return keys


def token_counts(response):
    if not isinstance(response, dict):
        return 0, 0
    usage = response.get("usage") or response.get("usageMetadata") or {}
    if not isinstance(usage, dict):
        return 0, 0

    def count(value):
        return value if type(value) is int and 0 <= value <= 10_000_000 else 0

    return (
        count(usage.get("prompt_tokens", usage.get("promptTokenCount"))),
        count(usage.get("completion_tokens", usage.get("candidatesTokenCount")))
        + count(usage.get("thoughtsTokenCount")),
    )


@contextmanager
def meter(operation):
    if not settings.AI_ENFORCE_BUDGET:
        yield None
        return
    try:
        windows = reserve(operation)
    except DatabaseError:
        raise BudgetDenied("AI_BUDGET_UNAVAILABLE") from None
    result = {}
    failed = 1
    try:
        yield result
        failed = 0
    finally:
        input_tokens, output_tokens = token_counts(result.get("response"))
        try:
            HostedUsageWindow.objects.filter(pk__in=windows).update(
                failures=F("failures") + failed,
                input_tokens=F("input_tokens") + input_tokens,
                output_tokens=F("output_tokens") + output_tokens,
            )
        except DatabaseError:
            logger.error("hosted_usage_telemetry_delayed")
