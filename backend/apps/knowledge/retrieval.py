import json
import re
from collections import Counter
from dataclasses import dataclass

from django.conf import settings
from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVector
from django.db.models import Q
from pgvector.django import CosineDistance

from apps.ai_services.extraction import INSTRUCTION
from apps.ai_services.providers import AnalysisError

from .content import token_bound
from .embeddings import embedder, index_profile, keywords, validate_vector
from .models import KnowledgeChunk, SourceKind, Topic

RANK_WINDOW = 24
LEARNING_KINDS = (SourceKind.DOCUMENTATION, SourceKind.EDUCATION)
UNTRUSTED = re.compile(r"<\s*/?\s*(?:system|assistant|developer)\b|\[/?INST\]", re.I)

# Closed terminology ensures hosted embedding queries cannot contain private free text.
TERMS = {
    Topic.PYTHON: (
        "python",
        "generator",
        "iterator",
        "decorator",
        "gil",
        "context manager",
        "comprehension",
    ),
    Topic.DJANGO: (
        "django",
        "queryset",
        "select_related",
        "prefetch_related",
        "n plus one",
        "middleware",
        "migration",
        "orm",
        "csrf",
    ),
    Topic.SQL: (
        "sql",
        "postgresql",
        "composite index",
        "transaction",
        "isolation",
        "deadlock",
        "database index",
        "query plan",
        "join",
    ),
    Topic.DATA_STRUCTURES: (
        "data structures",
        "hash table",
        "hash map",
        "collision",
        "stack",
        "queue",
        "heap",
        "trie",
    ),
    Topic.ALGORITHMS: (
        "algorithms",
        "binary search",
        "sorting",
        "breadth first search",
        "dynamic programming",
        "time complexity",
        "graph traversal",
    ),
    Topic.REST: (
        "rest",
        "rest api",
        "api contracts",
        "http",
        "idempotency",
        "idempotent",
        "status codes",
    ),
    Topic.OS: (
        "operating systems",
        "virtual memory",
        "page fault",
        "paging",
        "scheduler",
        "threads",
        "processes",
        "kernel",
    ),
    Topic.NETWORKING: (
        "networking",
        "tcp",
        "udp",
        "dns",
        "packet loss",
        "handshake",
        "transport protocol",
    ),
    Topic.SYSTEM_DESIGN: (
        "system design",
        "cache",
        "cache aside",
        "replication",
        "partitioning",
        "availability",
        "consistency",
        "distributed systems",
        "load shedding",
    ),
}
TERM_PATTERNS = {
    term: re.compile(rf"(?<![a-z0-9_]){re.escape(term)}(?:s|es)?(?![a-z0-9_])")
    for terms in TERMS.values()
    for term in terms
}


def topic_terms(text, topic):
    normalized = re.sub(r"[-\s]+", " ", text.lower())
    return [term for term in TERMS[topic] if TERM_PATTERNS[term].search(normalized)]


def infer_topic(text):
    matches = {topic: topic_terms(text, topic) for topic in TERMS}
    topic = max(matches, key=lambda key: sum(len(term.split()) for term in matches[key]))
    return topic if matches[topic] else None


def published_chunks(*, topic=None, difficulty=None, kinds=None):
    chunks = KnowledgeChunk.objects.filter(document__is_current=True)
    if topic:
        chunks = chunks.filter(document__topic=topic)
    if difficulty:
        chunks = chunks.filter(Q(document__difficulty=difficulty) | Q(document__difficulty=""))
    if kinds:
        chunks = chunks.filter(document__kind__in=kinds)
    return chunks


@dataclass(frozen=True)
class Hit:
    chunk: KnowledgeChunk

    def citation(self):
        doc = self.chunk.document
        return {
            "chunk_id": str(self.chunk.id),
            "document_id": str(doc.id),
            "key": doc.key,
            "version": doc.version,
            "title": doc.title,
            "section": self.chunk.section,
            "source_url": doc.source_url,
            "related_url": doc.related_url,
            "license": doc.license,
        }


def retrieve(query, *, topic=None, difficulty=None, kinds=None, k=5, public_query=None):
    """Search the shared corpus. Only explicitly public text may reach a hosted embedder."""
    query = query[:1600]
    words = set(keywords(query))
    if not words:
        return []
    k = max(1, min(k, 10))
    chunks = published_chunks(topic=topic, difficulty=difficulty, kinds=kinds)
    vector = SearchVector("text", config="english")
    search = SearchQuery(" | ".join(sorted(words)[:32]), config="english", search_type="raw")
    lexical = list(
        chunks.annotate(search=vector)
        .filter(search=search)
        .annotate(rank=SearchRank(vector, search))
        .order_by("-rank", "pk")
        .values_list("pk", flat=True)[:RANK_WINDOW]
    )
    semantic = []
    local = settings.RAG_EMBEDDING_PROVIDER == "local"
    if local or public_query:
        try:
            neighbors = chunks.filter(document__index_profile=index_profile())
            if neighbors.exists():
                embedding = validate_vector(
                    embedder().embed_query(query if local else public_query)
                )
                semantic = list(
                    neighbors.annotate(distance=CosineDistance("embedding", embedding))
                    .filter(distance__lte=1 - settings.RAG_SEMANTIC_MIN_SIMILARITY)
                    .order_by("distance", "pk")
                    .values_list("pk", flat=True)[:RANK_WINDOW]
                )
        except AnalysisError:
            # Retain the independent FTS branch when the provider is unavailable.
            pass
    scores = Counter()
    for ranking in (lexical, semantic):
        for rank, chunk_id in enumerate(ranking, 1):
            scores[chunk_id] += 1 / (30 + rank)
    lexical_ids = set(lexical)
    ranked = []
    for chunk in chunks.filter(pk__in=scores).select_related("document"):
        parts = f"{chunk.section}\n{chunk.text}\n{chunk.document.title}"
        if INSTRUCTION.search(parts) or UNTRUSTED.search(parts):
            continue
        overlap = len(words.intersection(keywords(parts)))
        if local and not overlap and chunk.pk not in lexical_ids:
            continue
        boost = 0.02 * overlap / len(words) if settings.RAG_RERANK else 0
        ranked.append((scores[chunk.pk] + boost, str(chunk.pk), Hit(chunk)))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in ranked[:k]]


def assemble(hits, budget=None):
    """Pack verbatim excerpts under a serialized evidence budget."""
    budget = settings.RAG_CONTEXT_TOKENS if budget is None else budget
    packed = []
    for hit in hits:
        item = {"id": str(hit.chunk.id), "text": ""}
        remaining = budget - token_bound(json.dumps([*packed, item], ensure_ascii=False))
        if remaining < 80:
            break
        full = hit.chunk.text
        if token_bound(json.dumps(full, ensure_ascii=False)) - 2 > remaining:
            excerpt = full.encode()[:remaining].decode(errors="ignore")
            while token_bound(json.dumps(excerpt, ensure_ascii=False)) - 2 > remaining:
                excerpt = excerpt[:-1]
            split = excerpt.rfind(" ")
            item["text"] = excerpt[:split].rstrip() if split > 40 else excerpt.rstrip()
        else:
            item["text"] = full
        if len(item["text"]) >= 12:
            packed.append(item)
    return packed


def verified_citations(claims, context, hits):
    """Reject the whole result if any identifier or verbatim quote is unsupported."""
    offered = {item["id"]: item["text"] for item in context}
    by_id = {str(hit.chunk.id): hit for hit in hits}
    if not claims or len({claim["id"] for claim in claims}) != len(claims):
        return []
    citations = []
    for claim in claims:
        source_id = claim["id"]
        quote = claim["quote"].strip()
        if not quote or source_id not in by_id or quote not in offered.get(source_id, ""):
            return []
        citations.append({**by_id[source_id].citation(), "quote": quote})
    return citations
