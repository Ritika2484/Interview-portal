from datetime import timedelta

from django.conf import settings
from django.contrib.auth import logout
from django.utils import timezone

from .models import UserSession

SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


class AccountSessionMiddleware:
    """Idle/absolute expiry and revocation checks for API sessions, including read requests."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path.startswith("/api/v1/") or not request.user.is_authenticated:
            return self.get_response(request)

        now = timezone.now()
        tracked = UserSession.objects.filter(
            session_id=request.session.session_key, user=request.user
        ).first()
        if (
            not tracked
            or not request.user.is_active
            or not request.user.email_verified_at
            or request.user.deletion_requested_at
            or tracked.auth_version != request.user.auth_version
            or tracked.absolute_expires_at <= now
            or tracked.last_seen_at + timedelta(seconds=settings.AUTH_SESSION_IDLE_SECONDS) <= now
        ):
            logout(request)
            return self.get_response(request)

        response = self.get_response(request)
        # Polling, CSRF bootstraps and rejected writes cannot keep a session alive.
        if (
            request.method not in SAFE_METHODS
            and 200 <= response.status_code < 300
            and request.session.session_key == tracked.session_id
        ):
            UserSession.objects.filter(pk=tracked.pk, last_seen_at__lt=now).update(last_seen_at=now)
            request.session.set_expiry(
                min(
                    settings.AUTH_SESSION_IDLE_SECONDS,
                    max(1, int((tracked.absolute_expires_at - now).total_seconds())),
                )
            )
        return response
