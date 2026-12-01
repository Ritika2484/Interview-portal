"""Shared configuration. Secrets and infrastructure have no production fallback."""

import json
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

from apps.feedback.rubrics import validate_weights
from apps.interviews.orchestration.policy import parse_cap
from apps.voice.policy import check_settings as check_voice_settings

BASE_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BASE_DIR.parent
env = environ.Env()

# Only development opts into reading a local file, before importing this module.
SECRET_KEY = env("DJANGO_SECRET_KEY")
PRIVATE_S3_BUCKET = env("PRIVATE_S3_BUCKET", default="")
PRIVATE_S3_ENDPOINT = env("PRIVATE_S3_ENDPOINT", default="")
PRIVATE_S3_REGION = env("PRIVATE_S3_REGION", default="auto")
PRIVATE_PARSER_SOCKET = ""
ERASURE_JOURNAL_BUCKET = env("ERASURE_JOURNAL_BUCKET", default="")
ERASURE_RESTORE_DATABASE = env("ERASURE_RESTORE_DATABASE", default="")
RESUME_RAW_RETENTION_DAYS = env.int("RESUME_RAW_RETENTION_DAYS", default=0)
AI_ENFORCE_BUDGET = False
AI_RESERVATION_MICROS = {}
AI_MONTHLY_LIMIT_MICROS = 0
AI_USER_DAILY_LIMIT_MICROS = 0
AI_USER_DAILY_CALLS = 0
OPS_METRICS_TOKEN = env("OPS_METRICS_TOKEN", default="")
OPS_MULTIPROCESS_METRICS = env.bool("OPS_MULTIPROCESS_METRICS", default=False)
BACKUP_STATUS_FILE = env("BACKUP_STATUS_FILE", default="")
TRUSTED_INGRESS_IPS = ()
DEBUG = False
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[])
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "accounts.User"

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "corsheaders",
    "drf_spectacular",
    "drf_spectacular_sidecar",
    "apps.accounts",
    "apps.resumes",
    "apps.jobs",
    "apps.interviews",
    "apps.voice",
    "apps.feedback",
    "apps.knowledge",
    "apps.learning",
    "apps.analytics",
    "apps.ai_services",
    "apps.common",
]
MIDDLEWARE = [
    "apps.common.middleware.RequestLogMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.middleware.AccountSessionMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]
DATABASES = {"default": env.db("DATABASE_URL")}
if DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql":
    raise ImproperlyConfigured("DATABASE_URL must select PostgreSQL; SQLite is not supported.")
DATABASES["default"].update(CONN_MAX_AGE=env.int("DATABASE_CONN_MAX_AGE", default=60))
statement_timeout = env.int("DATABASE_STATEMENT_TIMEOUT_MS", default=5000)
lock_timeout = env.int("DATABASE_LOCK_TIMEOUT_MS", default=0)
if not 1000 <= statement_timeout <= 600_000 or not 0 <= lock_timeout <= 60_000:
    raise ImproperlyConfigured("Database timeouts are outside the supported range.")
DATABASES["default"]["OPTIONS"] = {
    **DATABASES["default"].get("OPTIONS", {}),
    "connect_timeout": 3,
    "options": f"-c statement_timeout={statement_timeout} -c lock_timeout={lock_timeout}",
}
REDIS_URL = env("REDIS_URL")
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
        "KEY_PREFIX": "interview-platform",
        "OPTIONS": {"socket_connect_timeout": 2, "socket_timeout": 2},
    }
}
SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 12 * 60 * 60
AUTH_SESSION_IDLE_SECONDS = 12 * 60 * 60
AUTH_SESSION_ABSOLUTE_SECONDS = 7 * 24 * 60 * 60
AUTH_REAUTH_SECONDS = 10 * 60
AUTH_VERIFY_TOKEN_SECONDS = 24 * 60 * 60
AUTH_RESET_TOKEN_SECONDS = 30 * 60
AUTH_POLICY_VERSION = "2026-11-26"
AUTH_PUBLIC_BASE_URL = env("AUTH_PUBLIC_BASE_URL", default="http://localhost:5173").rstrip("/")
AUTH_ADMIN_LOGIN_ENABLED = False
AUTH_RATE_PREFIX = "interview-auth-v1"
AUTH_RATE_LIMITS = {
    "login": [(30, 60), (5, 60)],
    "register": [(20, 3600), (3, 3600)],
    "email": [(20, 3600), (3, 3600)],
    "token": [(60, 60), (30, 60)],
    "reauthenticate": [(30, 60), (5, 60)],
    "authenticated": [(300, 60), (120, 60)],
    "voice_upload": [(45, 60), (12, 60)],
    "voice_speech": [(30, 60), (8, 60)],
}
CSRF_FAILURE_VIEW = "apps.accounts.errors.csrf_failure"
CSRF_COOKIE_HTTPONLY = False  # The future browser client must read/send the CSRF token.
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])
CORS_ALLOWED_ORIGINS = env.list("DJANGO_CORS_ALLOWED_ORIGINS", default=[])
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOW_CREDENTIALS = True
CORS_URLS_REGEX = r"^/api/.*$"
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.accounts.authentication.VerifiedSessionAuthentication"
    ],
    "EXCEPTION_HANDLER": "apps.accounts.errors.account_exception_handler",
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_PAGINATION_CLASS": "apps.common.pagination.DefaultCursorPagination",
    "PAGE_SIZE": 20,
}
ENABLE_API_DOCS = env.bool("DJANGO_ENABLE_API_DOCS", default=False)
ENABLE_ADMIN = False
SPECTACULAR_SETTINGS = {
    "TITLE": "AI Interview Preparation Platform API",
    "DESCRIPTION": (
        "Swagger sends CSRF credentials automatically for same-origin writes. "
        "Use the login operation to establish a browser session. For other HTTP clients, "
        "GET /api/v1/auth/csrf/, keep its cookie, and send its csrf_token as X-CSRFToken "
        "with each unsafe request. Repeat the GET after login rotates the cookie. "
        "Registration requires the policy_version returned by that GET."
    ),
    "VERSION": "1.0.0",
    "ENUM_NAME_OVERRIDES": {
        "InterviewOrchestrationEnum": "apps.interviews.models.OrchestrationMode",
        "InterviewStatusEnum": "apps.interviews.models.SessionStatus",
        "ExperienceDifficultyEnum": "apps.interviews.models.Difficulty",
        "KnowledgeTopicEnum": "apps.knowledge.models.Topic",
        "KnowledgeSourceKindEnum": "apps.knowledge.models.SourceKind",
        "DeletionRequestKindEnum": ["account", "personal_data"],
        "AnalysisStatusEnum": [
            ("pending", "Pending"),
            ("processing", "Processing"),
            ("completed", "Completed"),
            ("failed", "Failed"),
        ],
    },
    "SERVE_INCLUDE_SCHEMA": False,
    "SWAGGER_UI_DIST": "SIDECAR",
    "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    "REDOC_DIST": "SIDECAR",
    "SWAGGER_UI_SETTINGS": {"persistAuthorization": False},
}

CELERY_BROKER_URL = env("CELERY_BROKER_URL")
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND")
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = "UTC"
CELERY_ENABLE_UTC = True
CELERY_TASK_DEFAULT_QUEUE = "default"
CELERY_TASK_TRACK_STARTED = True
CELERY_TASK_TIME_LIMIT = 120
CELERY_TASK_SOFT_TIME_LIMIT = 100
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_BROKER_CONNECTION_TIMEOUT = 3
CELERY_BROKER_TRANSPORT_OPTIONS = {"visibility_timeout": 300, "socket_timeout": 3}
CELERY_RESULT_BACKEND_TRANSPORT_OPTIONS = {"socket_timeout": 3}
CELERY_RESULT_EXPIRES = 3600
CELERY_WORKER_HIJACK_ROOT_LOGGER = False
CELERY_BEAT_SCHEDULE = {
    "private-data-maintenance": {
        "task": "apps.common.tasks.maintain_private_data",
        "schedule": 120.0,
    },
    "dispatch-learning-plans": {
        "task": "apps.learning.tasks.dispatch_learning_plans",
        "schedule": 10.0,
    },
    "dispatch-graph-reports": {
        "task": "apps.interviews.tasks.dispatch_graph_reports",
        "schedule": 10.0,
    },
    "dispatch-voice": {"task": "apps.voice.tasks.dispatch_recordings", "schedule": 5.0},
    "purge-voice": {"task": "apps.voice.tasks.purge_recordings", "schedule": 60.0},
    "dispatch-knowledge": {"task": "apps.knowledge.tasks.dispatch_knowledge", "schedule": 10.0},
    "dispatch-interviews": {"task": "apps.interviews.tasks.dispatch_interviews", "schedule": 5.0},
    "dispatch-analysis": {"task": "apps.ai_services.tasks.dispatch_analyses", "schedule": 10.0},
    "auth-email-outbox": {"task": "apps.accounts.tasks.process_auth_emails", "schedule": 10.0},
    "auth-record-retention": {"task": "apps.accounts.tasks.prune_auth_records", "schedule": 3600.0},
}
CELERY_WORKER_REDIRECT_STDOUTS = False
CELERY_TASK_SEND_SENT_EVENT = False

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_ROOT = BASE_DIR / "media"
# Resume bytes are stored in PostgreSQL and never exposed through MEDIA_URL.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
DATA_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="no-reply@example.invalid")
EMAIL_TIMEOUT = 5
ANALYSIS_PROVIDER = env("ANALYSIS_PROVIDER", default="local")
ANALYSIS_MODEL = env("ANALYSIS_MODEL", default="")
OPENAI_API_KEY = env("OPENAI_API_KEY", default="")
VOICE_STT_PROVIDER = env("VOICE_STT_PROVIDER", default="disabled")
VOICE_STT_ENDPOINT = env("VOICE_STT_ENDPOINT", default="")
VOICE_STT_LABEL = env("VOICE_STT_LABEL", default="Configured Whisper service")
VOICE_STT_API_KEY = env("VOICE_STT_API_KEY", default="")
VOICE_STT_MODEL = env("VOICE_STT_MODEL", default="whisper-1")
VOICE_STT_LANGUAGE = env("VOICE_STT_LANGUAGE", default="")
VOICE_STT_PRIVACY_URL = env("VOICE_STT_PRIVACY_URL", default="")
VOICE_TTS_PROVIDER = env("VOICE_TTS_PROVIDER", default="browser")
VOICE_TTS_MODEL = env("VOICE_TTS_MODEL", default="tts-1")
VOICE_TTS_VOICE = env("VOICE_TTS_VOICE", default="alloy")
VOICE_TTS_PRIVACY_URL = env("VOICE_TTS_PRIVACY_URL", default="")
VOICE_MAX_BYTES = env.int("VOICE_MAX_BYTES", default=8 * 1024 * 1024)
VOICE_MAX_SECONDS = env.int("VOICE_MAX_SECONDS", default=120)
VOICE_AUDIO_RETENTION_HOURS = env.int("VOICE_AUDIO_RETENTION_HOURS", default=24)
VOICE_DRAFT_RETENTION_HOURS = env.int("VOICE_DRAFT_RETENTION_HOURS", default=48)
VOICE_PROVIDER_TIMEOUT = env.int("VOICE_PROVIDER_TIMEOUT", default=25)
VOICE_SPEECH_METRICS = env.bool("VOICE_SPEECH_METRICS", default=True)
check_voice_settings(globals())
GEMINI_API_KEY = env("GEMINI_API_KEY", default="")
ANALYSIS_USD_PER_MILLION = env("ANALYSIS_USD_PER_MILLION", default="")
INTERVIEW_GRAPH_MAX_COST_MICROS = parse_cap(env("INTERVIEW_GRAPH_MAX_COST_USD", default="0.50"))
RAG_EMBEDDING_PROVIDER = env("RAG_EMBEDDING_PROVIDER", default="local")
RAG_EMBEDDING_MODEL = env("RAG_EMBEDDING_MODEL", default="text-embedding-3-small")
RAG_CHUNK_TOKENS = env.int("RAG_CHUNK_TOKENS", default=1200)
RAG_CHUNK_OVERLAP = env.int("RAG_CHUNK_OVERLAP", default=160)
RAG_CONTEXT_TOKENS = env.int("RAG_CONTEXT_TOKENS", default=1600)
RAG_SEMANTIC_MIN_SIMILARITY = env.float("RAG_SEMANTIC_MIN_SIMILARITY", default=0.30)
RAG_RERANK = env.bool("RAG_RERANK", default=False)
try:
    FEEDBACK_RUBRIC_WEIGHTS = validate_weights(
        json.loads(env("FEEDBACK_RUBRIC_WEIGHTS", default="{}"))
    )
except json.JSONDecodeError as exc:
    raise ImproperlyConfigured("Invalid FEEDBACK_RUBRIC_WEIGHTS JSON.") from exc

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"()": "apps.common.logging.SafeJsonFormatter"}},
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
            "stream": "ext://sys.stdout",
        }
    },
    "root": {"handlers": ["console"], "level": env("DJANGO_LOG_LEVEL", default="INFO")},
    "loggers": {
        "django": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "django.server": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "celery": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}
