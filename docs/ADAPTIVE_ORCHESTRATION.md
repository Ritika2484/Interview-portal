# Phase 8 adaptive interview orchestration

LangGraph is available per interview. Django still controls ownership, time, answer submission, scoring validation, and final writes. The existing deterministic mode remains the default. The graph runs in the existing Celery worker and adds no orchestration service.

## Run an adaptive session

```powershell
Set-Location C:\interview-plat
docker compose up --build --wait --wait-timeout 300 api worker
docker compose exec -T api python manage.py seed_knowledge
```

Open Swagger, sign in as a verified candidate, and send this body to `POST /api/v1/interviews/`. Approved resume and completed job description IDs are optional for this example. [Local Swagger](http://127.0.0.1:8001/api/v1/docs/) · [Verification and sign-in](AUTHENTICATION.md#manual-testing-in-swagger-ui)

```json
{
  "job_role": "Python backend engineer",
  "interview_type": "technical",
  "difficulty": "intermediate",
  "knowledge_topic": "python",
  "duration_minutes": 10,
  "question_count": 4,
  "orchestration": "langgraph",
  "allow_external_ai": false
}
```

Start the session with `POST /api/v1/interviews/{id}/start/`. Use the existing detail, pause, resume, and answer endpoints. An explicitly confirmed voice transcript enters the same answer service. At the end, poll `GET /api/v1/interviews/{id}/orchestration/` until `report_status` is `ready`. The report and learning plan are built asynchronously. [Text interview workflow](TEXT_INTERVIEWS.md) · [Voice interview workflow](VOICE_INTERVIEWS.md)

## Graph and responsibilities

```mermaid
flowchart TD
    W["Django claims a leased operation"] --> S{"Restore saved cursor"}
    S -->|"first question"| P["Profile analysis"]
    P --> L["Interview plan"]
    L --> V["Supervisor"]
    S -->|"next question or confirmed answer"| V
    V -->|"follow-up allowed"| F["Targeted follow-up"]
    V -->|"primary question or assessment"| R["Knowledge retrieval"]
    F --> R
    R -->|"question"| Q["Validated question generation"]
    R -->|"assessment"| A["Rubric evaluation"]
    Q --> C["Django commits under the lease"]
    A --> C
    S -->|"terminal report"| T["Report generation"]
    T --> H["Learning plan"]
    H --> J["Publish terminal report"]
    S -->|"validated result already saved"| C
```

Each node writes a checkpoint before the next edge runs. If work restarts, the graph enters at the saved cursor. A terminal report has its own operation and checkpoint. [LangGraph graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) · [LangGraph persistence concepts](https://docs.langchain.com/oss/python/langgraph/persistence)

| Node | Behavior |
| --- | --- |
| Profile analysis | Reads the session's approved resume and job snapshots and controlled signals from saved candidate preferences. Extracts vocabulary from the supported topic catalog. |
| Interview planning | Distributes primary slots across relevant topics and focus areas. A selected `knowledge_topic` narrows the plan. |
| Supervisor | Reserves coverage for primary questions and uses Django's time, answer and question limits. Two primary scores of at least 80 raise difficulty one band. Two below 40 lower it one band. A null score leaves the band unchanged. |
| Follow-up | Uses a validated low rubric dimension and a supported concept from an observed gap where available. A follow-up inherits the parent scope. |
| Knowledge retrieval | Uses the existing authorized shared RAG search. The graph records chunk IDs and resolves current eligible versions when resuming a retrieval checkpoint. |
| Question generation | Uses the existing local or configured hosted question service, including duplicate and output validation. Hosted primary questions with a planned topic must mention supported terminology for that topic. |
| Answer evaluation | Uses the existing rubric evaluator and verification of exact answer and source quotes. A score still requires the evidence specified by the rubric. |
| Report generation | Aggregates authoritative answer coverage, rubric feedback, strengths, gaps and completion information. |
| Learning plan | Uses repeated gaps first, then individual observed gaps. It recommends up to three practice tasks and links a current curated source when one matches. With no usable evidence it recommends gathering more practice observations. |

Only question generation and evaluation can call a hosted LLM. All other nodes use deterministic application functions. No node accepts an executable tool, query, prompt template, or arbitrary target from a model or client.

## Limits, recovery, and privacy

- Django enforces the interview timer and the configured maximum of 20 questions. Follow-ups use the same question budget, cannot chain, and are limited to the smaller of two and one-third of total slots rounded down. The supervisor protects up to three primary slots for coverage.
- Each operation can take up to 12 graph transitions and has a 24-second graph deadline. Provider timeouts use the remaining allowance. The existing Celery 30-second soft and 45-second hard limits remain in effect. A graph limit switches the current turn to local question generation or coaching. A terminal report can retry under its own bounded lease.
- Adaptive sessions use the existing token budget and a saved cost policy. Set `INTERVIEW_GRAPH_MAX_COST_USD` in `.env` to control the per-session estimated cost limit. The default is `0.50`. A zero cap or missing valid `ANALYSIS_USD_PER_MILLION` keeps an adaptive session local. With hosted consent, reservations use the higher configured input/output USD-per-million rate on the full conservative token estimate. Subsequent calls also account for returned token usage. Hosted embeddings are skipped by the graph to keep its hosted calls inside the same accounting path. Provider billing can differ from configured rates or returned usage.
- PostgreSQL stores Pydantic-validated versioned JSON state keyed by the session and a server-defined question, answer, or report operation. Lease changes fence delayed workers. A validated result is reusable after a worker interruption and canonical writes stay idempotent. A durable receipt precedes a hosted call. If the result is lost after the receipt, recovery uses local handling. Interrupted turns can retain conservative reservations when usage is uncertain.
- Pause stops new leases; an already claimed turn may settle. Resume uses the existing interview clock and starts from the saved operation when a lease must be recovered. Cancellation and erasure prevent subsequent canonical writes.
- The checkpoint holds scoped IDs, plan selections, source IDs, bounded transition events, and validated result data. Event records include node names, next edges, decisions and elapsed time. Raw provider replies and hidden reasoning are excluded. The graph disables LangSmith tracing. Checkpoints cascade with the interview, and only server workers and authorized database operators access their raw contents. Candidate clients receive the owner-scoped projection.

## API

| Contract | Behavior |
| --- | --- |
| `POST /api/v1/interviews/` | Optional immutable `orchestration` field. Supported values are `deterministic` and `langgraph`. |
| `GET /api/v1/interviews/{id}/` | Includes `configuration.orchestration`. Current questions include the assigned `planned_topic` and `planned_difficulty` when available. |
| `GET /api/v1/interviews/{id}/orchestration/` | Reports mode, token and estimated cost reservations, graph limits, topic distribution and report state. Costs are integer microdollars. |

Report states are `not_applicable` for deterministic interviews and `active`, `pending`, `ready` or `unavailable` for adaptive interviews. The `report` field is populated only when ready. It includes completion reason, coverage, follow-up count, feedback and learning tasks. Retired or deleted sources are removed from recommendations. All existing history, summary and feedback endpoints remain available. Nonowners receive **404**.

## Comparison with the deterministic workflow

The local Docker comparison uses three three-question sessions per engine, the same seeded technical corpus, the same Python/Django/SQL job requirements, identical answers and synchronous task invocation against PostgreSQL. Wall time includes local API work and graph checkpoint writes and excludes Celery queue time. Recognized topic count and exact repeats are question-quality proxies.

| Local metric | Deterministic | LangGraph |
| --- | ---: | ---: |
| Completed sessions | 3/3 | 3/3 |
| Median session wall time | 245 ms | 393 ms |
| Median recognized required topics | 1/3 | 3/3 |
| Exact duplicate questions | 0 | 0 |
| Hosted cost | USD 0 | USD 0 |

A separate three-question hosted fixture for each engine injected one transient evaluation failure. Both sessions completed with seven provider attempts and USD 0.00108 estimated for the six successful fixture calls. The failed fixture had no billable token measurements. Adaptive checkpoint tests separately verified recovery around planning, result persistence, provider interruption, stale commits, and terminal report generation. These runs establish application behavior on a small controlled workload. Live hosted spend, queue latency under load, and human-rated question quality remain unmeasured.

```powershell
docker compose --profile test run --build --rm test python -m pytest -q backend/tests/test_orchestration.py
```
