# AI evaluation report

Run date — 2026-11-30. The automated run used the bundled shared corpus, local lexical and hashed-vector retrieval, deterministic interview behavior and structured provider fixtures. Actual provider spend was USD 0.

On 2026-12-07 the Compose rerun reproduced the starter retrieval and feedback fixture counts below. The repeated orchestration comparison also reproduced the completion, recognized-topic counts, and exact-repeat counts. Median session wall times in that run were 453.04 ms for deterministic mode and 518.01 ms for LangGraph. The latest run used three three-question sessions per mode with synchronous local task invocation. The earlier timings remain useful as separate observations of the same synthetic workload. [Final verification](RELEASE_READINESS.md)

## Retrieval and provenance

PostgreSQL held 18 approved starter documents. The frozen benchmark included 22 relevant queries and four outside-corpus queries.

| K | Mean Recall@K | MRR@K | Verified citation provenance | Outside-corpus queries returning no hits |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 95.45% | 1.00 | 22/22 | 4/4 |
| 3 | 100% | 1.00 | 40/40 | 4/4 |
| 5 | 100% | 1.00 | 41/41 | 4/4 |

Recall counts the fraction of labeled source keys found per query. Some queries have more than one expected key, even with a relevant top result. Provenance checks the returned quote and chunk against the current version. Starter queries were written against this corpus.

### Wording and language

A separate disposable PostgreSQL run used four synthetic matched triples with one expected source per topic. Full English and short English each had Recall@3 of 100%, MRR@3 of 1.00, and 4/4 verified citations. The Spanish paraphrases had Recall@3 of 25%, MRR@3 of 0.25, and 1/1 verified citations. The English search configuration and ASCII keyword extractor are consistent with the measured gap. The four-case comparison identifies a limitation for multilingual retrieval. It cannot establish grading fairness or support claims about language, voice or accent.

| Expected key | Full English | Short English | Spanish paraphrase |
| --- | --- | --- | --- |
| `python-generators` | How does yield pause and resume an iterator? | yield pause iterable | Como se suspende y reanuda una funcion generadora? |
| `django-related-queries` | How can a queryset load related objects in batches? | prefetch_related batch fetching | Como evitar muchas consultas al obtener objetos relacionados? |
| `sql-isolation` | Why must I retry transactions after serialization failures? | serialization retry transaction | Por que hay que repetir una transaccion despues de un fallo de serializacion? |
| `networking-dns` | How long can a DNS resolver reuse a cached answer? | DNS resolver cache TTL | Cuanto tiempo puede reutilizarse una respuesta almacenada por el resolutor de nombres? |

## Evaluation consistency and factuality

Ran the `phase6-v1` 25-case benchmark three times per case for both modes. The benchmark uses the `answer-rubric-v1` prompt and five versioned rubrics. Its draft reference labels are awaiting independent human review.

| Metric | Structured fixture | Local assessment |
| --- | ---: | ---: |
| Runs / failed | 75 / 0 | 75 / 0 |
| Runs with aggregate score | 69 | 0 |
| Repeat cases with all runs scored | 23 | 0 |
| Median repeated score range | 0 | Unavailable |
| Mean absolute dimension error vs draft reference, 0–4 scale | 0 across 333 pairs | Unavailable |
| Agreement with draft factual labels | 30/30 | Unavailable |
| Verified citation provenance | 60/60 | No citations attempted |

Fixture outputs are derived from the draft labels. Agreement measures the scoring and evidence pipeline using known inputs. The local assessment abstains from aggregate grading in this benchmark. Independent technical factual accuracy, semantic entailment of citations, human agreement, and live scoring repeatability remain unmeasured.

## Interview questions, latency and cost

The Windows synthetic orchestration benchmark completed three interviews per mode. Both modes produced zero exact duplicate questions in that sample. Median topic coverage on its relevance proxy was one topic for deterministic mode and three for LangGraph. Median local wall time was 745.52 ms and 1,098.21 ms respectively. The small proxy does not measure human-rated question quality or broader diversity.

The rebuilt Linux test image run produced the same completion, duplicate-question and topic metrics. Its medians were 225.27 ms for deterministic mode and 356.99 ms for LangGraph. Compare timing within each run because the environments differ.

The hosted transport fixture completed one three-question interview per mode. Each mode recorded seven mock provider attempts and a synthetic estimated cost of USD 0.00108. Provider latency and billed cost per completed interview were not measured.

Unit tests exercised untrusted candidate and document text, invalid structured outputs, fabricated quotes and IDs, typed agent state, bounded follow-up routing, and provider fallback. The audit added rejection of normalized blank citations. These tests cover observed defensive behavior under fixtures. They do not establish live or multilingual injection resistance.

## Evaluation gate for release

Have two domain reviewers independently score a frozen held-out benchmark across target topics, evidence conditions, answer styles and supported languages. Adjudicate factual errors, citation entailment, grading disagreement, question relevance, redundancy and abstention. Run separate transcription quality evaluation on consented or synthetic speech. Hosted runs require separate approval of a hard budget and fixed attempt limit. Record model revision, rubric and prompt versions, call latency, retries, and billed cost per completed interview. [Reproduction commands](FEEDBACK.md#benchmark-and-review)
