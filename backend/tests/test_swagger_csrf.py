import pytest
from django.conf import settings
from django.test import Client


@pytest.mark.parametrize(
    ("credentials", "expected_status"),
    [("matching", 202), ("missing", 403), ("invalid", 403), ("mismatched", 403)],
)
def test_registration_csrf_credentials_from_swagger(credentials, expected_status, monkeypatch):
    # Isolate the actual middleware/cookie flow from Redis and account persistence.
    monkeypatch.setattr("apps.accounts.throttling.AuthRateThrottle.allow_request", lambda *_: True)
    registered = []
    monkeypatch.setattr("apps.accounts.services.register", lambda **data: registered.append(data))
    client = Client(enforce_csrf_checks=True)
    origin = "http://127.0.0.1:8001"
    client.get("/api/v1/docs/", HTTP_HOST="127.0.0.1:8001")
    token = client.cookies[settings.CSRF_COOKIE_NAME].value
    if credentials == "mismatched":
        other = Client(enforce_csrf_checks=True)
        token = other.get("/api/v1/auth/csrf/").json()["csrf_token"]
    elif credentials == "invalid":
        token = "invalid-token"
    headers = {settings.CSRF_HEADER_NAME: token} if credentials != "missing" else {}
    response = client.post(
        "/api/v1/auth/register/",
        {
            "email": "swagger-candidate@example.com",
            "password": "A-long-password-for-the-API-test-84!",
            "display_name": "Swagger candidate",
            "accepted_policy_version": settings.AUTH_POLICY_VERSION,
        },
        content_type="application/json",
        HTTP_HOST="127.0.0.1:8001",
        HTTP_ORIGIN=origin,
        **headers,
    )
    assert response.status_code == expected_status
    if expected_status == 403:
        assert response.json()["code"] == "CSRF_FAILED"
        assert not registered
    else:
        assert len(registered) == 1
