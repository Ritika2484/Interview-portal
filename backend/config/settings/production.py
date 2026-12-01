"""Fail-closed production defaults. Supply environment from a secret manager."""

import ssl
from ipaddress import ip_address
from urllib.parse import parse_qs, urlsplit

from django.core.exceptions import ImproperlyConfigured

from .base import *

if (
    len(SECRET_KEY) < 50
    or len(set(SECRET_KEY)) < 5
    or SECRET_KEY.startswith(("django-insecure-", "replace-"))
):
    raise ImproperlyConfigured("Production requires a strong, independently generated SECRET_KEY.")
if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:
    raise ImproperlyConfigured("Production requires explicit DJANGO_ALLOWED_HOSTS.")
try:
    TRUSTED_INGRESS_IPS = tuple(
        str(ip_address(value)) for value in env.list("DJANGO_TRUSTED_INGRESS_IPS", default=[])
    )
except ValueError as exc:
    raise ImproperlyConfigured("Provide exact trusted ingress IP addresses.") from exc
for origin in CSRF_TRUSTED_ORIGINS + CORS_ALLOWED_ORIGINS:
    if not origin.startswith("https://") or "*" in origin:
        raise ImproperlyConfigured("Production CORS/CSRF origins must be explicit HTTPS origins.")
for url in (REDIS_URL, CELERY_BROKER_URL, CELERY_RESULT_BACKEND):
    if urlsplit(url).scheme != "rediss":
        raise ImproperlyConfigured("Production Redis connections require rediss:// TLS URLs.")
    query = parse_qs(urlsplit(url).query)
    if query.get("ssl_cert_reqs", ["required"]) != ["required"] or query.get(
        "ssl_check_hostname", ["true"]
    ) != ["true"]:
        raise ImproperlyConfigured("Production Redis TLS must verify server certificates.")

CELERY_BROKER_USE_SSL = {"ssl_cert_reqs": ssl.CERT_REQUIRED, "ssl_check_hostname": True}
CELERY_REDIS_BACKEND_USE_SSL = {"ssl_cert_reqs": ssl.CERT_REQUIRED, "ssl_check_hostname": True}

DEBUG = False
PRIVATE_PARSER_SOCKET = "/run/private-parser/parser.sock"
ENABLE_ADMIN = False  # Remains unavailable until staff MFA/access controls are implemented.
ENABLE_API_DOCS = False
DATABASES["default"]["OPTIONS"]["sslmode"] = env("DATABASE_SSLMODE", default="verify-full")
if DATABASES["default"]["OPTIONS"]["sslmode"] not in {"verify-ca", "verify-full"}:
    raise ImproperlyConfigured("Production database TLS must verify the server certificate.")
if database_ca := env("DATABASE_SSL_ROOT_CERT", default=""):
    DATABASES["default"]["OPTIONS"]["sslrootcert"] = database_ca
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_SSL_REDIRECT = True
# Internal containers probe over the private network. The public proxy still requires HTTPS.
SECURE_REDIRECT_EXEMPT = [r"^health/(live|ready)/$", r"^ops/metrics/$"]
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
# Set true only when a trusted ingress strips and overwrites client-supplied headers.
if env.bool("DJANGO_TRUST_PROXY_SSL_HEADER", default=False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = env("EMAIL_HOST")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = True
account_link_url = urlsplit(AUTH_PUBLIC_BASE_URL)
if (
    account_link_url.scheme != "https"
    or not account_link_url.hostname
    or account_link_url.username
    or account_link_url.password
    or account_link_url.query
    or account_link_url.fragment
):
    raise ImproperlyConfigured(
        "Production requires an HTTPS AUTH_PUBLIC_BASE_URL for account links."
    )
if DEFAULT_FROM_EMAIL.endswith(".invalid"):
    raise ImproperlyConfigured("Production requires a deliverable DEFAULT_FROM_EMAIL.")

endpoint = urlsplit(PRIVATE_S3_ENDPOINT)
if not PRIVATE_S3_BUCKET or (
    PRIVATE_S3_ENDPOINT
    and (
        endpoint.scheme != "https"
        or not endpoint.hostname
        or endpoint.username is not None
        or endpoint.password is not None
        or endpoint.query
        or endpoint.fragment
        or endpoint.path not in {"", "/"}
    )
):
    raise ImproperlyConfigured("Production requires a private S3 bucket and an HTTPS endpoint.")
if not ERASURE_JOURNAL_BUCKET or ERASURE_JOURNAL_BUCKET == PRIVATE_S3_BUCKET:
    raise ImproperlyConfigured("Production requires a separate private erasure journal bucket.")
RESUME_RAW_RETENTION_DAYS = env.int("RESUME_RAW_RETENTION_DAYS", default=30)
if not 1 <= RESUME_RAW_RETENTION_DAYS <= 365:
    raise ImproperlyConfigured("Set raw resume retention between 1 and 365 days.")
if VOICE_STT_PROVIDER == "whisper" and urlsplit(VOICE_STT_ENDPOINT).scheme != "https":
    raise ImproperlyConfigured("Production custom transcription endpoints require HTTPS.")

AI_ENFORCE_BUDGET = True
AI_MONTHLY_LIMIT_MICROS = env.int("AI_MONTHLY_LIMIT_MICROS", default=0)
AI_USER_DAILY_LIMIT_MICROS = env.int("AI_USER_DAILY_LIMIT_MICROS", default=0)
AI_USER_DAILY_CALLS = env.int("AI_USER_DAILY_CALLS", default=0)
try:
    AI_RESERVATION_MICROS = json.loads(env("AI_RESERVATION_MICROS", default="{}"))
except ValueError as exc:
    raise ImproperlyConfigured("Configure valid JSON for AI reservation costs.") from exc
if (
    not isinstance(AI_RESERVATION_MICROS, dict)
    or any(
        key not in {"generation", "embedding", "transcription", "speech"}
        or type(value) is not int
        or not 0 < value <= 1_000_000_000
        for key, value in AI_RESERVATION_MICROS.items()
    )
    or not (
        0 <= AI_MONTHLY_LIMIT_MICROS <= 1_000_000_000_000
        and 0 <= AI_USER_DAILY_LIMIT_MICROS <= AI_MONTHLY_LIMIT_MICROS
        and 0 <= AI_USER_DAILY_CALLS <= 10_000
    )
):
    raise ImproperlyConfigured("AI quotas and reservation costs are out of range.")
if OPS_METRICS_TOKEN and len(OPS_METRICS_TOKEN) < 32:
    raise ImproperlyConfigured("The operations metrics token must be at least 32 characters.")
