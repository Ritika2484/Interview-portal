import re
import shutil
import subprocess

import pytest
from django.conf import settings
from drf_spectacular.generators import SchemaGenerator
from drf_spectacular.validation import validate_schema


def test_schema_is_valid_and_contains_foundation_and_account_endpoints():
    schema = SchemaGenerator().get_schema(request=None, public=True)
    validate_schema(schema)
    assert set(schema["paths"]) == {
        "/health/live/",
        "/health/ready/",
        "/api/v1/auth/csrf/",
        "/api/v1/auth/register/",
        "/api/v1/auth/login/",
        "/api/v1/auth/verify-email/",
        "/api/v1/auth/resend-verification/",
        "/api/v1/auth/password-reset/",
        "/api/v1/auth/password-reset/confirm/",
        "/api/v1/auth/logout/",
        "/api/v1/auth/logout-all/",
        "/api/v1/auth/reauthenticate/",
        "/api/v1/me/",
        "/api/v1/me/personal-data/",
        "/api/v1/privacy-requests/{id}/",
        "/api/v1/admin/account-stats/",
        "/api/v1/resumes/",
        "/api/v1/resumes/{id}/",
        "/api/v1/resumes/{id}/review/",
        "/api/v1/job-descriptions/",
        "/api/v1/job-descriptions/{id}/",
        "/api/v1/gap-analyses/",
        "/api/v1/gap-analyses/{id}/",
        "/api/v1/interviews/",
        "/api/v1/interviews/{id}/",
        "/api/v1/interviews/{id}/start/",
        "/api/v1/interviews/{id}/pause/",
        "/api/v1/interviews/{id}/resume/",
        "/api/v1/interviews/{id}/cancel/",
        "/api/v1/interviews/{id}/questions/{question_id}/answers/",
        "/api/v1/interviews/{id}/history/",
        "/api/v1/interviews/{id}/summary/",
        "/api/v1/interviews/{id}/orchestration/",
        "/api/v1/learning/taxonomy/",
        "/api/v1/learning/progress/",
        "/api/v1/learning/plans/",
        "/api/v1/learning/plans/{id}/",
        "/api/v1/learning/plans/{id}/refresh/",
        "/api/v1/learning/plans/{id}/tasks/",
        "/api/v1/learning/plans/{id}/tasks/{task_id}/",
        "/api/v1/learning/plans/{id}/recommendations/",
        "/api/v1/interviews/{id}/feedback/",
        "/api/v1/interviews/{id}/questions/{question_id}/feedback/",
        "/api/v1/voice/options/",
        "/api/v1/interviews/{id}/questions/{question_id}/voice/",
        "/api/v1/interviews/{id}/questions/{question_id}/speech/",
        "/api/v1/interviews/{id}/questions/{question_id}/voice/{recording_id}/",
        "/api/v1/interviews/{id}/questions/{question_id}/voice/{recording_id}/confirm/",
        "/api/v1/interviews/{id}/questions/{question_id}/voice/{recording_id}/audio/",
        "/api/v1/admin/knowledge/documents/",
        "/api/v1/admin/knowledge/documents/{id}/",
        "/api/v1/admin/knowledge/documents/{id}/reindex/",
    }
    assert "503" in schema["paths"]["/health/ready/"]["get"]["responses"]
    assert "401" in schema["paths"]["/api/v1/auth/login/"]["post"]["responses"]
    assert (
        schema["components"]["schemas"]["ProfileOutput"]["properties"]["technical_skills"]["type"]
        == "array"
    )


def test_swagger_uses_local_sidecar_assets(client):
    response = client.get("/api/v1/docs/")
    assert response.status_code == 200
    assert b"drf_spectacular_sidecar" in response.content
    assert b"cdn.jsdelivr.net" not in response.content
    assert "no-store" in response["Cache-Control"]
    assert response.cookies[settings.CSRF_COOKIE_NAME].value
    assert "sessionid" not in response.cookies


def test_schema_does_not_offer_manual_csrf_authorization():
    schema = SchemaGenerator().get_schema(request=None, public=True)
    schemes = schema["components"]["securitySchemes"]
    assert set(schemes) == {"sessionCookie"}
    assert schemes["sessionCookie"]["in"] == "cookie"
    for path in schema["paths"].values():
        for operation in path.values():
            assert all(
                parameter["name"].lower() != "x-csrftoken"
                for parameter in operation.get("parameters", [])
            )
    assert schema["paths"]["/api/v1/me/"]["patch"]["parameters"][0]["name"] == "If-Match"


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is required to execute Swagger JS")
def test_swagger_interceptor_uses_one_current_same_origin_csrf_header(client):
    response = client.get("/api/v1/docs/")
    [script] = re.findall(r"<script>(.*?)</script>", response.content.decode(), re.DOTALL)
    runner = """
const assert = require('node:assert/strict');
const origin = 'http://127.0.0.1:8001';
global.window = { location: new URL(origin + '/api/v1/docs/') };
global.document = { cookie: 'csrftoken=beforeLogin' };
global.SwaggerUIBundle = config => { global.intercept = config.requestInterceptor; };
SwaggerUIBundle.presets = { apis: {} };
let bootstraps = 0;
global.fetch = async (url, options) => {
  assert.equal(url, '/api/v1/auth/csrf/');
  assert.equal(options.credentials, 'same-origin');
  bootstraps++;
  return { ok: true, json: async () => ({csrf_token: 'freshMaskedToken'}) };
};
"""
    checks = """
const csrfValues = request => Object.entries(request.headers)
  .filter(([name]) => name.toLowerCase() === 'x-csrftoken').map(([, value]) => value);
(async () => {
  const login = await intercept({url: '/api/v1/auth/login/', method: 'POST', headers: {
    'X-CSRFToken': 'manualToken', 'X-CSRFTOKEN': 'pageLoadToken', 'Content-Type': 'application/json'
  }});
  assert.deepEqual(csrfValues(login), ['beforeLogin']);
  assert.equal(login.headers['Content-Type'], 'application/json');
  assert.equal(login.credentials, 'same-origin');
  assert.equal(login.redirect, 'error');

  document.cookie = 'csrftoken=afterLogin';
  const logout = await intercept({url: '/api/v1/auth/logout/', method: 'post', headers: {}});
  assert.deepEqual(csrfValues(logout), ['afterLogin']);
  assert.equal(bootstraps, 0);
  for (const [url, method] of [['/api/v1/me/', 'GET'], ['https://other.example/', 'POST']]) {
    const request = await intercept({url, method, headers: {'x-csrftoken': 'old'}});
    assert.deepEqual(csrfValues(request), []);
  }

  document.cookie = '';
  const writes = await Promise.all(['PATCH', 'DELETE'].map(method =>
    intercept({url: '/api/v1/me/', method, headers: {'If-Match': '"1"'}})));
  assert.equal(bootstraps, 1);
  for (const write of writes) {
    assert.deepEqual(csrfValues(write), ['freshMaskedToken']);
    assert.equal(write.headers['If-Match'], '"1"');
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
    result = subprocess.run(
        [shutil.which("node"), "-"],
        input=runner + script + checks,
        text=True,
        capture_output=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
