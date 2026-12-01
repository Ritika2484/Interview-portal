import json
import unicodedata
import uuid
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from django.conf import settings

from apps.ai_services.providers import AnalysisError, NoRedirect
from apps.common.budget import BudgetDenied, meter

from .policy import OPENAI_STT_ENDPOINT

TRANSCRIPT_MAX = 8000


class TranscriptionProvider(Protocol):
    def transcribe(self, wav: bytes, *, model: str, language: str) -> str: ...


class SpeechProvider(Protocol):
    def synthesize(self, question: str) -> bytes: ...


def read_response(url, token, media_type, body, *, timeout, max_bytes):
    operation = "speech" if url.endswith("/speech") else "transcription"
    try:
        with meter(operation):
            return fetch_response(
                url, token, media_type, body, timeout=timeout, max_bytes=max_bytes
            )
    except BudgetDenied as exc:
        raise AnalysisError(str(exc)) from None


def fetch_response(url, token, media_type, body, *, timeout, max_bytes):
    headers = {"Content-Type": media_type}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(url, data=body, headers=headers, method="POST")
    try:
        with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
            content = response.read(max_bytes + 1)
            if not content or len(content) > max_bytes:
                raise AnalysisError("VOICE_PROVIDER_INVALID_RESPONSE")
            return content
    except HTTPError as exc:
        retryable = exc.code in {408, 425, 429, 500, 502, 503, 504}
        raise AnalysisError("VOICE_PROVIDER_UNAVAILABLE", retryable=retryable) from None
    except TimeoutError:
        raise AnalysisError("VOICE_PROVIDER_TIMEOUT", retryable=True) from None
    except (URLError, OSError):
        raise AnalysisError("VOICE_PROVIDER_UNAVAILABLE", retryable=True) from None


class WhisperHTTP:
    def __init__(self, endpoint, token):
        self.endpoint = endpoint
        self.token = token

    def transcribe(self, wav, *, model, language):
        boundary = uuid.uuid4().hex
        values = {"model": model, "response_format": "json"}
        if language:
            values["language"] = language
        parts = []
        for key, value in values.items():
            header = f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n'
            parts.append(f"{header}\r\n{value}\r\n".encode())
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="turn.wav"\r\n'
            "Content-Type: audio/wav\r\n\r\n".encode()
        )
        parts.extend([wav, f"\r\n--{boundary}--\r\n".encode()])
        result = read_response(
            self.endpoint,
            self.token,
            f"multipart/form-data; boundary={boundary}",
            b"".join(parts),
            timeout=settings.VOICE_PROVIDER_TIMEOUT,
            max_bytes=128_000,
        )
        try:
            text = json.loads(result)["text"]
        except (ValueError, KeyError, TypeError):
            raise AnalysisError("VOICE_PROVIDER_INVALID_RESPONSE") from None
        if not isinstance(text, str):
            raise AnalysisError("VOICE_PROVIDER_INVALID_RESPONSE")
        text = "".join(
            symbol
            for symbol in text
            if symbol in "\n\t" or unicodedata.category(symbol) not in {"Cc", "Cf", "Cs"}
        ).strip()
        if not text:
            raise AnalysisError("TRANSCRIPT_EMPTY")
        if len(text) > TRANSCRIPT_MAX:
            raise AnalysisError("TRANSCRIPT_TOO_LONG")
        return text


def transcription_provider(provider) -> TranscriptionProvider:
    if provider == "openai" and settings.OPENAI_API_KEY:
        return WhisperHTTP(OPENAI_STT_ENDPOINT, settings.OPENAI_API_KEY)
    if provider == "whisper" and settings.VOICE_STT_ENDPOINT:
        return WhisperHTTP(settings.VOICE_STT_ENDPOINT, settings.VOICE_STT_API_KEY)
    raise AnalysisError("VOICE_PROVIDER_DISABLED")


class OpenAISpeech:
    def synthesize(self, question):
        result = read_response(
            "https://api.openai.com/v1/audio/speech",
            settings.OPENAI_API_KEY,
            "application/json",
            json.dumps(
                {
                    "input": question,
                    "model": settings.VOICE_TTS_MODEL,
                    "voice": settings.VOICE_TTS_VOICE,
                    "response_format": "mp3",
                }
            ).encode(),
            timeout=min(12, settings.VOICE_PROVIDER_TIMEOUT),
            max_bytes=512_000,
        )
        if not result.startswith(b"ID3") and not (
            len(result) >= 2 and result[0] == 255 and result[1] & 224 == 224
        ):
            raise AnalysisError("VOICE_PROVIDER_INVALID_RESPONSE")
        return result


def speech_provider() -> SpeechProvider:
    if settings.VOICE_TTS_PROVIDER == "openai" and settings.OPENAI_API_KEY:
        return OpenAISpeech()
    raise AnalysisError("VOICE_PROVIDER_DISABLED")
