"""Private operational measurements with no request bodies, identifiers or tenant labels."""

import hmac
from datetime import UTC, datetime
from pathlib import Path

from django.conf import settings
from django.http import HttpResponse, HttpResponseNotFound
from django.views.decorators.http import require_safe
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    CollectorRegistry,
    Histogram,
    generate_latest,
    multiprocess,
)
from prometheus_client.core import GaugeMetricFamily

from .models import HostedUsageWindow

REQUEST_DURATION = Histogram(
    "interview_http_request_duration_seconds",
    "Django request latency by route and status.",
    ("route", "status"),
)


class OperationsCollector:
    def collect(self):
        month = datetime.now(UTC).date().replace(day=1)
        usage = HostedUsageWindow.objects.filter(key=f"platform:{month}").first()
        for name, help_text, value in (
            (
                "monthly_budget_usd",
                "Configured monthly hosted budget",
                settings.AI_MONTHLY_LIMIT_MICROS / 1e6,
            ),
            (
                "monthly_reserved_usd",
                "Conservative hosted reservations this UTC month",
                (usage.reserved_micros if usage else 0) / 1e6,
            ),
            (
                "monthly_hosted_requests",
                "Hosted request attempts this UTC month",
                usage.calls if usage else 0,
            ),
            (
                "monthly_hosted_failures",
                "Failed hosted transports this UTC month",
                usage.failures if usage else 0,
            ),
            (
                "monthly_input_tokens",
                "Reported input tokens this UTC month",
                usage.input_tokens if usage else 0,
            ),
            (
                "monthly_output_tokens",
                "Reported output tokens this UTC month",
                usage.output_tokens if usage else 0,
            ),
        ):
            yield GaugeMetricFamily(f"interview_{name}", help_text, value=value)
        if settings.BACKUP_STATUS_FILE:
            try:
                value = int(Path(settings.BACKUP_STATUS_FILE).read_text().strip())
            except (OSError, ValueError):
                value = 0
            yield GaugeMetricFamily(
                "interview_backup_timestamp_seconds",
                "Last successful offsite database backup",
                value=value,
            )


@require_safe
def metrics(request):
    expected = settings.OPS_METRICS_TOKEN
    received = request.headers.get("Authorization", "")
    if not expected or not hmac.compare_digest(received.encode(), f"Bearer {expected}".encode()):
        return HttpResponseNotFound()
    registry = CollectorRegistry()
    if settings.OPS_MULTIPROCESS_METRICS:
        multiprocess.MultiProcessCollector(registry)
    else:
        registry.register(REGISTRY)
    registry.register(OperationsCollector())
    return HttpResponse(
        generate_latest(registry),
        content_type=CONTENT_TYPE_LATEST,
        headers={"Cache-Control": "no-store"},
    )
