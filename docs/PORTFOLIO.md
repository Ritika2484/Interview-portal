# Portfolio and technical interview notes

Interview Studio gives software engineering candidates a way to turn a target role into practice, evidence-linked feedback, and a study plan. The engineering challenge is keeping private data, asynchronous workflows, and AI evaluation understandable and recoverable in the same application.

## Résumé-ready descriptions

**One line**

Built a full-stack interview preparation workspace with React, Django REST Framework, PostgreSQL/pgvector, Celery, and LangGraph for role-specific practice, evidence-linked feedback, and learning plans.

**Backend and reliability emphasis**

- Implemented timed interview sessions with idempotent answer submission, lease-fenced Celery work, and PostgreSQL-backed LangGraph checkpoints for interrupted turns.
- Designed private document and voice workflows with owner-scoped access, transcript review, verified-email sessions, and account erasure replay after a backup restore.

**Applied AI emphasis**

- Built a versioned RAG pipeline combining PostgreSQL full-text search and pgvector, with topic filtering, bounded evidence, and verbatim quote validation.
- Evaluated the bundled 18-source corpus against 22 relevant synthetic queries and four outside-corpus queries. Observed 100% Recall@3 and verified provenance for 40/40 returned citations in that benchmark.
- Implemented adaptive topic planning and rubric-guided follow-ups. In a three-session-per-mode synthetic Linux comparison, median recognized topic coverage rose from one to three topics while median local runtime rose from 453.04 ms to 518.01 ms.

[Evaluation protocol and sample sizes](AI_EVALUATION_REPORT.md)

## Major engineering decisions

| Decision | Rationale and trade-off |
| --- | --- |
| Modular Django application and one PostgreSQL database | Keep ownership, foreign keys, transactions, state, and migrations within one application boundary. Redis and Celery give slow work a separate process. Move a workload to a separate service when isolation or measured capacity calls for it. |
| PostgreSQL full-text search plus pgvector | Reuse the database to filter current versions and preserve source metadata alongside search. Lexical ranking handles interview terminology. Cosine ranking can add complementary matches. The current exact distance search and small curated corpus need profiling before sizing a larger collection. |
| Persist answers before queuing assessment | A browser retry or worker interruption can recover an accepted answer. Constraints, locks, and leases prevent duplicate advancement. Celery can redeliver work. Application state determines which result can commit. |
| Fixed graph nodes with typed checkpoints | Topic planning and reporting are explicit and inspectable. Routing and operational limits live in application code. Checkpoint persistence adds database writes. A provider attempt receipt addresses uncertainty between a remote call and recording its result. |
| Score calculation outside the provider | The provider returns structured evidence and dimension ratings. The application validates excerpts and calculates the weighted aggregate with a saved rubric snapshot. Missing verified evidence can produce abstention. Semantic validity still needs review. |
| Browser session and CSRF | Same-origin routing simplifies cookie-based auth. A tracked session allows revocation and recent reauthentication for sensitive operations. Reads validate session state and successful writes renew idle activity. |
| Explicit consent and bounded hosted operations | Offline defaults make the demo reproducible. Hosted features use operation-specific consent and bounded payloads, retries, and reservations. Provider invoices can differ from application estimates. |
| Private storage and recovery-aware erasure | Development keeps binary uploads in PostgreSQL. Production stores private objects and uses a network-disabled parser. An erasure journal lets operators replay deletions after a restore. This adds storage, key custody, and restore verification to operations. |

[Authentication](AUTHENTICATION.md) · [Retrieval](RAG.md) · [Adaptive workflow](ADAPTIVE_ORCHESTRATION.md) · [Backup and erasure replay](BACKUP_AND_RECOVERY.md)

## Standard LLM generation and RAG-grounded generation

Here, standard LLM generation means a direct hosted prompt with no corpus retrieval. It is a comparison baseline. The application's **Standard interview** setting refers to orchestration and can use RAG for technical or system design practice.

| Dimension | Direct LLM baseline | RAG-grounded application path |
| --- | --- | --- |
| Input | Prompt, selected context, and model prior knowledge | Prompt plus retrieved passages from current approved sources |
| Evidence | A direct output requires external verification for factual claims | Offered chunk IDs and verbatim quotes are verified before use. Semantic entailment still requires evaluation. |
| Failure modes | Confident unsupported claims and stale prior knowledge | Missing or irrelevant retrieval, incomplete corpus coverage, injection-like content, and misinterpretation of a valid quote |
| Latency | One generation path has no retrieval stage | Adds PostgreSQL search, ranking, packing, and validation. Optional hosted query embeddings add a provider round trip where enabled. |
| Cost | Generation cost depends on the base prompt, completion, and retries | Retrieved context increases input tokens. Local indexing and retrieval use database resources and incur no provider embedding charges. Hosted embeddings add a separate billable workload where used. |
| Evidence available | No matched live baseline run | Synthetic Recall@K, MRR, quote provenance, and fixture behavior. No measured live accuracy, latency, or billed cost delta against a direct prompt. |

A controlled future comparison should hold the model revision, role inputs, answers, rubric, and output schema fixed. Vary evidence retrieval, then have independent reviewers score factual correctness, citation entailment where applicable, and abstention. Measure retrieval, generation, and total wall time separately and reconcile provider usage with invoices. [Evaluation methodology](AI_EVALUATION_REPORT.md) · [Cost assumptions](COST_ESTIMATION.md)

## Deterministic and LangGraph orchestration

| Dimension | Deterministic | LangGraph |
| --- | --- | --- |
| Topic policy | Configured or inferred focus, with a bounded follow-up rule | Plans slots from approved role context, balances primary coverage and follow-ups, and can adapt difficulty after consistent scored evidence |
| Recovery | Durable interview state and lease-fenced task commits | Same durable interview state plus versioned per-operation checkpoints and validated result reuse |
| Output | Terminal history, summary, and feedback | Same surfaces plus coverage, a terminal orchestration report, and practice recommendations |
| Linux Docker medians across three 3-question sessions per mode, 2026-12-07 | 453.04 ms wall time, 1 recognized topic | 518.01 ms wall time, 3 recognized topics |
| Observed completion and repetition | 3/3 completed, 0 exact repeats | 3/3 completed, 0 exact repeats |
| Hosted transport fixture | 7 mock attempts, USD 0.00108 estimated | 7 mock attempts, USD 0.00108 estimated |

The Docker timing used synchronous worker invocation and includes PostgreSQL work. It excludes queue and real provider latency. The observed median difference was 64.97 ms in that run. An earlier Linux run measured 225.27 ms and 356.99 ms. Topic recognition and exact repeats are proxies for coverage and redundancy. Neither establishes better grading or human-rated questions. Both local modes incurred USD 0 in provider charges. Cost accounting uses configured prices, usage, and conservative reservations. [Measured runs](AI_EVALUATION_REPORT.md) · [Workflow and limits](ADAPTIVE_ORCHESTRATION.md)

## Technical interview questions

1. **Why keep search and vectors in PostgreSQL?** Discuss one operational boundary, current-version filters, lexical GIN indexing, the exact cosine path, and when profiling would justify an approximate vector index or external search.
2. **How do you keep an expired worker from advancing an interview?** Walk through the database claim, lease identifier, ownership and expiry checks, and commit-time validation. Explain why Celery delivery alone gives no exactly-once guarantee.
3. **What if a worker dies after sending a hosted request?** Explain when the attempt receipt is saved, when a result can be reused, and why local fallback avoids indiscriminate retries when billing or completion is uncertain.
4. **How does retrieval affect a score?** Explain the difference between a relevant result, a verifiable quote, semantic entailment, and the decision to leave a rubric dimension unscored.
5. **How do you prevent private material from entering shared retrieval?** Explain separate ingestion authority, owner-scoped records, and the closed public terminology used for hosted embedding queries.
6. **How would you improve Spanish retrieval?** Start with the four-query finding and build a larger held-out set. Compare multilingual lexical configuration, tokenization, and embedding profiles with the same test queries.
7. **When would you choose the deterministic workflow?** Discuss predictable routing, simpler operations, and situations where a fixed topic is appropriate. Describe how the observed coverage change motivated the adaptive option.
8. **Why use browser sessions and CSRF over a client token store?** Explain same-origin routing, tracked sessions, server-side revocation, and how requests receive a fresh CSRF token.
9. **How does a backup restore preserve account erasure?** Describe durable deletion receipts, the journal outside the database snapshot, replay and idempotency, and validation against both database rows and private objects.
10. **What would you measure before turning on hosted AI?** Define a held-out review method, accuracy and abstention metrics, per-stage latency, retries, queue depth, and the cost per completed interview.
11. **What can you infer from Recall@3 of 100%?** Explain labeled source coverage on the frozen synthetic set, the difference from ranking and citation correctness, and the limits of generalization.
12. **Why review a transcript before scoring?** Explain how revision checks protect the reviewed text and how the user can recover with a typed answer when transcription is unavailable.

[Five-minute live demonstration](DEMO.md)
