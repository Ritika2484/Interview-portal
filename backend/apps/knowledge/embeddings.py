import hashlib
import math
import re
from collections.abc import Sequence

from django.conf import settings
from langchain_core.embeddings import Embeddings

from apps.ai_services.providers import AnalysisError, post_json

from .content import chunk_config
from .models import DIMENSIONS

WORD = re.compile(r"[a-z][a-z0-9_]+", re.I | re.ASCII)
STOP = frozenset(
    "about after also and are can could describe does explain for from how into make "
    "one should some than that the their them then there these they this through two "
    "use used using was were what when where which while why will with would you your".split()
)


def keywords(text):
    return [word for word in WORD.findall(text.lower()) if word not in STOP]


class LocalEmbeddings(Embeddings):
    def embed_documents(self, texts):
        return [self.embed_query(text) for text in texts]

    def embed_query(self, text):
        vector = [0.0] * DIMENSIONS
        words = keywords(text)
        features = {*words, *(f"{a} {b}" for a, b in zip(words, words[1:], strict=False))}
        for feature in features or {"_"}:
            digest = hashlib.blake2s(feature.encode(), digest_size=4).digest()
            bucket = int.from_bytes(digest, "big") % DIMENSIONS
            vector[bucket] += 0.5 if " " in feature else 1.0
        return vector


class OpenAIEmbeddings(Embeddings):
    def embed_documents(self, texts):
        return self._embed(texts, timeout=15)

    def _embed(self, texts, *, timeout):
        if not settings.OPENAI_API_KEY:
            raise AnalysisError("EMBEDDING_NOT_CONFIGURED")
        vectors = []
        for start in range(0, len(texts), 48):
            batch = texts[start : start + 48]
            response = post_json(
                "https://api.openai.com/v1/embeddings",
                {"Authorization": f"Bearer {settings.OPENAI_API_KEY}"},
                {"model": settings.RAG_EMBEDDING_MODEL, "input": batch, "dimensions": DIMENSIONS},
                timeout=timeout,
            )
            try:
                entries = sorted(response["data"], key=lambda item: item["index"])
                if [item["index"] for item in entries] != list(range(len(batch))):
                    raise ValueError
                vectors.extend(item["embedding"] for item in entries)
            except (KeyError, ValueError, TypeError):
                raise AnalysisError("INVALID_EMBEDDING_RESPONSE") from None
        return vectors

    def embed_query(self, text):
        return self._embed([text], timeout=5)[0]


def embedder():
    provider = settings.RAG_EMBEDDING_PROVIDER
    if provider == "local":
        return LocalEmbeddings()
    if provider == "openai" and settings.RAG_EMBEDDING_MODEL in {
        "text-embedding-3-small",
        "text-embedding-3-large",
    }:
        return OpenAIEmbeddings()
    raise AnalysisError("EMBEDDING_NOT_CONFIGURED")


def index_profile():
    size, overlap = chunk_config()
    model = (
        "local-hash-v1"
        if settings.RAG_EMBEDDING_PROVIDER == "local"
        else settings.RAG_EMBEDDING_MODEL
    )
    return f"{settings.RAG_EMBEDDING_PROVIDER}/{model}/{DIMENSIONS}/bytes-v1/{size}/{overlap}"


def validate_vector(vector):
    if not isinstance(vector, Sequence) or len(vector) != DIMENSIONS:
        raise AnalysisError("INVALID_EMBEDDING_RESPONSE")
    if not all(
        type(value) in {float, int} and math.isfinite(value) and abs(value) <= 1e6
        for value in vector
    ):
        raise AnalysisError("INVALID_EMBEDDING_RESPONSE")
    norm = math.sqrt(sum(value * value for value in vector))
    if norm < 1e-12:
        raise AnalysisError("INVALID_EMBEDDING_RESPONSE")
    return [value / norm for value in vector]
