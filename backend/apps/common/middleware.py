import logging
import time
import uuid

from django.conf import settings
from django.http import JsonResponse

from apps.accounts.errors import problem_body

from .logging import request_id_context
from .operations import REQUEST_DURATION

logger = logging.getLogger(__name__)


class RequestLogMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            request_id = str(uuid.UUID(request.headers.get("X-Request-ID", "")))
        except ValueError:
            request_id = str(uuid.uuid4())
        request.request_id = request_id
        token = request_id_context.set(request_id)
        started = time.monotonic()
        try:
            # Check before Django's CSRF machinery parses the multipart body.
            length = request.META.get("CONTENT_LENGTH", "")
            if (
                request.path == "/api/v1/resumes/"
                and request.method == "POST"
                and isinstance(length, str)
                and length.isdecimal()
                and int(length) > 10 * 1024 * 1024 + 64 * 1024
            ):
                response = JsonResponse(
                    problem_body(request, 413, "FILE_TOO_LARGE", "Resume exceeds 10 MiB."),
                    status=413,
                    content_type="application/problem+json",
                )
            elif (
                request.method == "POST"
                and request.path.startswith("/api/v1/interviews/")
                and request.path.endswith("/voice/")
                and isinstance(length, str)
                and length.isdecimal()
                and int(length) > settings.VOICE_MAX_BYTES + 64 * 1024
            ):
                response = JsonResponse(
                    problem_body(
                        request, 413, "AUDIO_TOO_LARGE", "Recording exceeds the upload limit."
                    ),
                    status=413,
                    content_type="application/problem+json",
                )
            else:
                response = self.get_response(request)
            response["X-Request-ID"] = request_id
            if request.path.startswith(
                (
                    "/api/v1/resumes/",
                    "/api/v1/job-descriptions/",
                    "/api/v1/gap-analyses/",
                    "/api/v1/interviews/",
                    "/api/v1/learning/",
                )
            ):
                response["Cache-Control"] = "no-store"
            response["Permissions-Policy"] = "camera=(), microphone=(self), geolocation=()"
            if not settings.DEBUG and not settings.ENABLE_API_DOCS:
                response.headers.setdefault(
                    "Content-Security-Policy",
                    "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
                )
            route = getattr(request.resolver_match, "url_name", None) or "unmatched"
            duration = time.monotonic() - started
            if settings.OPS_METRICS_TOKEN and route not in {
                "operations-metrics",
                "health-live",
                "health-ready",
            }:
                REQUEST_DURATION.labels(route, str(response.status_code)).observe(duration)
            logger.info(
                "http_response",
                extra={
                    "status_code": response.status_code,
                    "duration_ms": round(duration * 1000, 2),
                    "method": request.method,
                    "route": route,
                },
            )
            return response
        finally:
            request_id_context.reset(token)
