import hashlib
import json
import re
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

LANGUAGE = re.compile(r"[a-z]{2,3}\Z")
OPENAI_STT_ENDPOINT = "https://api.openai.com/v1/audio/transcriptions"
CONSENT_REVISION = "turn-audio-v1"


def check_settings(values):
    stt, tts = values["VOICE_STT_PROVIDER"], values["VOICE_TTS_PROVIDER"]
    if stt not in {"disabled", "openai", "whisper"} or tts not in {"browser", "openai"}:
        raise ImproperlyConfigured("Invalid voice provider.")
    url = urlsplit(values["VOICE_STT_ENDPOINT"])
    if stt == "whisper" and (
        url.scheme not in {"http", "https"}
        or not url.hostname
        or url.username is not None
        or url.query
        or url.fragment
        or not url.path.endswith("/audio/transcriptions")
    ):
        raise ImproperlyConfigured("Configure the full Whisper-compatible transcription endpoint.")
    for key in ("VOICE_STT_PRIVACY_URL", "VOICE_TTS_PRIVACY_URL"):
        if values[key]:
            link = urlsplit(values[key])
            if link.scheme != "https" or not link.hostname or link.username is not None:
                raise ImproperlyConfigured(f"{key} must be an HTTPS notice URL.")
    language = values["VOICE_STT_LANGUAGE"]
    if language and not LANGUAGE.fullmatch(language):
        raise ImproperlyConfigured("VOICE_STT_LANGUAGE must be a lowercase ISO language code.")
    bounds = {
        "VOICE_MAX_BYTES": (16_384, 10 * 1024 * 1024),
        "VOICE_MAX_SECONDS": (10, 300),
        "VOICE_AUDIO_RETENTION_HOURS": (1, 24),
        "VOICE_DRAFT_RETENTION_HOURS": (24, 168),
        "VOICE_PROVIDER_TIMEOUT": (1, 35),
    }
    for key, (lower, upper) in bounds.items():
        if not lower <= values[key] <= upper:
            raise ImproperlyConfigured(f"{key} is outside its supported range.")
    for key in ("VOICE_STT_LABEL", "VOICE_STT_MODEL", "VOICE_TTS_MODEL", "VOICE_TTS_VOICE"):
        if not values[key].strip() or len(values[key]) > 100:
            raise ImproperlyConfigured(f"Invalid {key}.")


def options():
    provider = settings.VOICE_STT_PROVIDER
    endpoint = OPENAI_STT_ENDPOINT if provider == "openai" else settings.VOICE_STT_ENDPOINT
    result = {
        "transcription_enabled": provider == "whisper"
        or (provider == "openai" and bool(settings.OPENAI_API_KEY)),
        "transcription_provider": provider,
        "provider_label": "OpenAI" if provider == "openai" else settings.VOICE_STT_LABEL,
        "provider_host": urlsplit(endpoint).hostname or "",
        "stt_privacy_url": (
            "https://openai.com/enterprise-privacy/"
            if provider == "openai"
            else settings.VOICE_STT_PRIVACY_URL
        ),
        "default_language": settings.VOICE_STT_LANGUAGE,
        "max_audio_bytes": settings.VOICE_MAX_BYTES,
        "max_audio_seconds": settings.VOICE_MAX_SECONDS,
        "audio_retention_hours": settings.VOICE_AUDIO_RETENTION_HOURS,
        "draft_retention_hours": settings.VOICE_DRAFT_RETENTION_HOURS,
        "hosted_tts_enabled": settings.VOICE_TTS_PROVIDER == "openai"
        and bool(settings.OPENAI_API_KEY),
        "tts_privacy_url": (
            settings.VOICE_TTS_PRIVACY_URL or "https://openai.com/enterprise-privacy/"
        )
        if settings.VOICE_TTS_PROVIDER == "openai"
        else "",
    }
    policy = [
        CONSENT_REVISION,
        endpoint,
        settings.VOICE_STT_MODEL,
        settings.VOICE_TTS_MODEL,
        result,
    ]
    return {
        **result,
        "policy_version": hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest(),
    }
