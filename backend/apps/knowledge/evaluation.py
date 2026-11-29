import json
from pathlib import Path

from .models import KnowledgeChunk
from .retrieval import assemble, retrieve, verified_citations

CORPUS = Path(__file__).with_name("corpus")


def load_corpus(name):
    return json.loads((CORPUS / name).read_text(encoding="utf-8"))


def evaluate(cases, k):
    recall, mrr, positives, negative, empty = 0.0, 0.0, 0, 0, 0
    citations, correct = 0, 0
    for case in cases:
        hits = retrieve(
            case["query"],
            topic=case.get("topic"),
            difficulty=case.get("difficulty"),
            k=k,
            public_query=case["query"],
        )
        actual = [hit.chunk.document.key for hit in hits]
        expected = set(case["expected"])
        if expected:
            positives += 1
            recall += len(expected.intersection(actual)) / len(expected)
            mrr += next((1 / rank for rank, key in enumerate(actual, 1) if key in expected), 0)
        else:
            negative += 1
            empty += not hits
        context = assemble(hits)
        for excerpt in context:
            quote = excerpt["text"][:120].strip()
            if len(quote) < 12:
                continue
            citations += 1
            matches = verified_citations([{"id": excerpt["id"], "quote": quote}], context, hits)
            if not matches:
                continue
            citation = matches[0]
            stored = KnowledgeChunk.objects.filter(
                pk=citation["chunk_id"],
                document_id=citation["document_id"],
                document__is_current=True,
                section=citation["section"],
                document__version=citation["version"],
                document__key=citation["key"],
                document__title=citation["title"],
                document__source_url=citation["source_url"],
                document__related_url=citation["related_url"],
                document__license=citation["license"],
            ).first()
            correct += stored is not None and quote in stored.text
    return {
        "k": k,
        "positive_queries": positives,
        "negative_queries": negative,
        "recall_at_k": round(recall / positives, 4) if positives else None,
        "mrr_at_k": round(mrr / positives, 4) if positives else None,
        "citation_correctness": round(correct / citations, 4) if citations else None,
        "citations_checked": citations,
        "negative_queries_with_no_results": empty,
    }
