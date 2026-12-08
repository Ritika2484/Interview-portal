# AI Interview Preparation Platform

Interview Studio is a full-stack practice workspace for software engineering candidates. Generic mock interviews often ignore the role, give feedback without showing its basis, and leave candidates to work out what to study next. Interview Studio brings the résumé, job description, timed practice, evidence-linked feedback, and study plan into one workflow. Its default configuration runs locally without paid AI services.

[Run locally](#installation) · [Reproduce the demo](docs/DEMO.md) · [Portfolio and interview notes](docs/PORTFOLIO.md) · [Release readiness](docs/RELEASE_READINESS.md)

## Main features

- **Prepare for a specific role.** Upload a selectable-text PDF or DOCX, review extracted findings against source excerpts, paste a job description, and compare required and preferred skills with résumé evidence.
- **Run a timed mock interview.** Choose technical, behavioral, HR, résumé-based, project-based, or system design practice at one of three difficulties. Sessions present one question at a time and support pause, resume, and saved history.
- **Practice with text or voice.** Use browser question playback. With a configured transcription provider, consent to recording, edit the draft transcript, and confirm the text before evaluation. The voice room supports typed answers.
- **Review feedback.** Versioned rubrics associate feedback with answer excerpts and, for technical scoring when supported, curated knowledge citations. Local coaching is qualitative and leaves the aggregate score unset.
- **Choose an interview workflow.** Standard sessions follow a bounded rule-based flow. The optional LangGraph workflow plans topic coverage, targets follow-ups, adjusts difficulty when it has sufficient scored evidence, and produces a terminal report.
- **Plan the next practice session.** Generate a 7-, 14-, or 30-day plan with prerequisites, curated reading, spaced review, progress tracking, and links to available evidence.

## Technology stack

| Layer | Technologies |
| --- | --- |
| Web | React, TypeScript, Vite, Tailwind CSS, TanStack Query, React Router, Recharts |
| API | Python, Django, Django REST Framework, drf-spectacular, Gunicorn for production |
| Data and async | PostgreSQL 17, pgvector, PostgreSQL full-text search, Redis, Celery worker and beat |
| AI and documents | LangGraph, Pydantic, local heuristics, optional OpenAI or Gemini generation, optional OpenAI embeddings, optional Whisper-compatible transcription, pypdf, python-docx, FFmpeg |
| Delivery and verification | Docker Compose, Caddy, Mailpit in development, private S3-compatible storage and internal Prometheus in the production topology, Ruff, pytest, Vitest, Playwright, GitHub Actions |

## System architecture

```mermaid
flowchart LR
    B["Candidate browser"] --> UI["React SPA"]
    UI -->|"Same-origin /api"| P["Vite proxy locally / Caddy in production"]
    P --> API["Django REST API"]
    API --> DB[("PostgreSQL + pgvector")]
    API --> R[("Redis cache and broker")]
    S["Celery beat"] --> R
    R --> W["Celery worker"]
    W --> DB
    W -->|"File and audio parsing"| F["Parser / isolated service in production"]
    API --> U[("Private uploads: PostgreSQL locally / S3 in production")]
    W --> U
    W -->|"Optional, with consent"| AI["Hosted AI and speech providers"]
    W --> M["Mailpit locally / SMTP in production"]
```

Django owns authorization, interview state, and durable writes. Celery handles asynchronous ingestion, generation, evaluation, and cleanup. The React UI polls in-progress resources. Production Caddy terminates HTTPS and serves the built SPA. The network-disabled production parser reads inputs forwarded by the application through a Unix socket. [Deployment topology](docs/DEPLOYMENT.md)

### RAG architecture

```mermaid
flowchart LR
    A["Approved shared source"] --> C["Extract and chunk by section"]
    C --> V["Embed and publish current revision"]
    V --> PG[("PostgreSQL chunks")]
    Q["Question, role and topic context"] --> L["English lexical search"]
    Q --> E["Cosine search over eligible vectors"]
    PG --> L
    PG --> E
    L --> F["Fuse ranks, filter, bound verbatim excerpts"]
    E --> F
    F --> G["Question / assessment evidence"]
    G --> H["Check returned chunk IDs and quotes"]
    H --> I["Citations and supported scores, or abstention"]
```

Admins approve shared documents before ingestion. Celery builds the new index before promoting the revision. Retrieval filters current sources by topic and difficulty, combines lexical and vector rankings, and optionally reranks by overlap. The default embedder hashes local text features and requires no API key. Only explicitly public catalog terms are sent as queries when hosted embeddings are used. Candidate résumés, job descriptions, and answers stay outside the shared index. Quote verification proves provenance within the offered excerpts. Independent review is needed to measure whether a citation supports a claim. [RAG implementation and benchmark](docs/RAG.md) · [Evidence and grading](docs/FEEDBACK.md)

### LangGraph workflow

```mermaid
flowchart TD
    P["Profile and approved role context"] --> T["Plan topic slots"]
    T --> S["Supervisor selects next operation"]
    S -->|"Eligible follow-up"| F["Select rubric dimension or concept"]
    S -->|"Primary question or submitted answer"| R["Retrieve current references"]
    F --> R
    R --> Q["Generate and validate question"]
    Q --> H["Save question and wait for candidate answer"]
    H --> S
    R --> E["Evaluate answer and verify evidence"]
    E -->|"Question budget remains"| S
    E -->|"Terminal session"| X["Aggregate report"]
    X --> L["Recommend practice and finish report"]
```

The diagram follows a session across separate worker operations. Each graph invocation runs bounded, typed nodes and persists versioned operation state in PostgreSQL. Lease checks fence stale workers, and a recorded hosted-call attempt allows recovery to use local fallback when the provider result is missing. Hosted generation and evaluation use the same application services as the standard workflow. Django enforces time, token, question, and consent limits. [Adaptive orchestration](docs/ADAPTIVE_ORCHESTRATION.md) · [Workflow comparison](docs/PORTFOLIO.md#deterministic-and-langgraph-orchestration)

The React setup form exposes the mode selector. The session API exposes planned question metadata and the terminal adaptive report.

### Database design

```mermaid
erDiagram
    USER ||--|| PROFILE : owns
    USER ||--o{ RESUME : owns
    USER ||--o{ JOB_DESCRIPTION : owns
    RESUME ||--o{ SKILL_GAP : compares
    JOB_DESCRIPTION ||--o{ SKILL_GAP : compares
    USER ||--o{ INTERVIEW_SESSION : owns
    INTERVIEW_SESSION ||--|| INTERVIEW_CONFIGURATION : defines
    INTERVIEW_SESSION ||--|| INTERVIEW_STATE : tracks
    INTERVIEW_SESSION ||--o{ INTERVIEW_CHECKPOINT : saves
    INTERVIEW_SESSION ||--o{ INTERVIEW_QUESTION : contains
    INTERVIEW_SESSION ||--o| INTERVIEW_SUMMARY : finalizes
    INTERVIEW_QUESTION ||--o| INTERVIEW_ANSWER : receives
    INTERVIEW_QUESTION ||--o{ VOICE_TURN : records
    INTERVIEW_ANSWER ||--o| ANSWER_EVALUATION : evaluates
    KNOWLEDGE_DOCUMENT ||--o{ KNOWLEDGE_CHUNK : indexes
    USER ||--o{ LEARNING_PLAN : owns
    USER ||--o{ USER_SKILL_PROGRESS : tracks
    LEARNING_PLAN ||--o{ LEARNING_TASK : schedules
    LEARNING_PLAN ||--o{ PRACTICE_RECOMMENDATION : recommends
```

This diagram shows the core relationships. UUIDs identify private resources. Interview configuration snapshots selected source findings and rubric details. Unique constraints protect answer and evaluation cardinality and enforce one published knowledge revision per source key. Learning has a versioned topic and skill taxonomy. Users’ private data and the shared corpus have independent lifecycles. PostgreSQL migrations and Django models define the full physical schema. [Schema notes](docs/DATABASE_DESIGN.md)

## Installation

Install Git, Docker with Linux containers and Compose v2.24 or later, Python 3.12 or 3.14, and Node.js 24. Run from the repository root with Docker Desktop or Docker Engine started.

```powershell
if (-not (Test-Path .env)) { python scripts/initialize_env.py }
docker compose config --quiet
docker compose up --build --wait --wait-timeout 240 api worker
```

Compose starts PostgreSQL, Redis, and Mailpit, applies migrations, and starts the API, worker, and scheduler. Use a second PowerShell terminal from the repository root for the frontend.

```powershell
Set-Location frontend
npm.cmd ci
$env:FRONTEND_API_TARGET = 'http://127.0.0.1:8000'
npm.cmd run dev
```

Open [Interview Studio](http://localhost:5173) and [Mailpit](http://127.0.0.1:8025). The initializer template uses port 8000. If your existing `.env` uses port 8001, set `FRONTEND_API_TARGET` to `http://127.0.0.1:8001` or omit that line in a fresh shell to use Vite’s default. On Linux or macOS, use `test -f .env || python3 scripts/initialize_env.py`, replace `npm.cmd` with `npm`, and run `FRONTEND_API_TARGET=http://127.0.0.1:8000 npm run dev`.

Seed the bundled technical sources for local reading recommendations and retrieval tests.

```powershell
docker compose exec -T api python manage.py seed_knowledge --sync
```

Open `/health/ready/` on your API port to verify the database and cache. Stop the stack with `docker compose down` to retain its data. [Frontend setup and troubleshooting](docs/FRONTEND.md)

### Environment configuration

The initializer creates `.env` from [the development template](.env.example) and generates credentials. It preserves an existing file. Development Django reads the root file, and Compose supplies internal service URLs. Production uses separate templates under `deploy/` and externally supplied secrets.

| Setting | Purpose |
| --- | --- |
| `DJANGO_SECRET_KEY`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Development credentials and database name |
| `API_PORT`, `POSTGRES_PORT`, `REDIS_PORT`, `MAILPIT_WEB_PORT` | Compose loopback port mappings |
| `DATABASE_URL`, `REDIS_URL`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND` | Connections when running Django natively. Compose overrides them for containers. |
| `AUTH_PUBLIC_BASE_URL`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS` | Email-link origin and browser security settings |
| `FRONTEND_API_TARGET` | Vite process environment variable for the backend proxy |
| `ANALYSIS_PROVIDER`, `ANALYSIS_MODEL`, `OPENAI_API_KEY`, `GEMINI_API_KEY` | Optional hosted analysis and generation. The default provider is `local`. |
| `RAG_EMBEDDING_PROVIDER`, `RAG_CONTEXT_TOKENS`, `RAG_RERANK` | Index profile, context size, and reranking. Retrieval uses local embeddings by default. |
| `INTERVIEW_GRAPH_MAX_COST_USD`, `ANALYSIS_USD_PER_MILLION` | Adaptive hosted reservation cap and estimated price inputs |
| `VOICE_STT_PROVIDER`, `VOICE_STT_MODEL`, `VOICE_TTS_PROVIDER` | Transcription and playback selection. Default mode uses browser playback with hosted transcription disabled. |
| `PRIVATE_S3_BUCKET`, `ERASURE_JOURNAL_BUCKET`, `AI_*` | Production storage, backup-erasure journal, and hosted usage controls. See deployment templates for required companion settings. |

## API documentation

Open [Swagger UI](http://127.0.0.1:8000/api/v1/docs/) or download the [OpenAPI schema](http://127.0.0.1:8000/api/v1/schema/) from the running development API. Substitute the configured port if it differs. Production disables Swagger. Use `GET /api/v1/auth/csrf/` to bootstrap CSRF, then send the returned token as `X-CSRFToken` on writes alongside the browser’s session cookies.

| Area | Representative routes |
| --- | --- |
| Accounts | `/api/v1/auth/register/`, `/api/v1/auth/verify-email/`, `/api/v1/auth/login/`, `/api/v1/me/`, `/api/v1/me/personal-data/` |
| Candidate analysis | `/api/v1/resumes/` (multipart upload), `/api/v1/resumes/{id}/review/`, `/api/v1/job-descriptions/`, `/api/v1/gap-analyses/` |
| Interviews | `/api/v1/interviews/` and session subroutes for start, pause, resume, cancel, history, summary, orchestration, and feedback |
| Turns and voice | `/api/v1/interviews/{id}/questions/{question_id}/answers/`, `/api/v1/voice/options/`, and per-question recording and transcript endpoints |
| Learning | `/api/v1/learning/plans/`, `/api/v1/learning/progress/`, `/api/v1/learning/taxonomy/` |
| Knowledge and ops | `/api/v1/admin/knowledge/documents/`, `/health/live/`, `/health/ready/`, `/ops/metrics/` (authenticated scrape) |

Accepted background jobs may return HTTP 202. Poll the relevant detail route for a terminal or ready state. Foreign private records return 404. [API reference and linked walkthroughs](docs/API_DESIGN.md)

## Screenshots

Captured from the running app with the synthetic candidate and local AI settings.

![Timed text interview showing a Python generator question and a synthetic answer](docs/screenshots/interview.png)

[Skill comparison with supporting excerpts](docs/screenshots/skill-gaps.png) · [Interview feedback and question references](docs/screenshots/feedback.png) · [Seven-day roadmap with a completed task](docs/screenshots/learning.png)

## Testing

Start Compose as described above, then run the backend suite against PostgreSQL/pgvector, Redis, and the live worker.

```powershell
docker compose --profile test run --build --rm test python -m pytest --cov --cov-report=term
docker compose exec -T api python manage.py makemigrations --check --dry-run
docker compose exec -T api python manage.py spectacular --validate --fail-on-warn --file /tmp/openapi.yaml
node --test backend/tests/voice_browser.test.mjs
```

Run the web checks from `frontend/` after `npm.cmd ci`.

```powershell
npm.cmd run lint
npm.cmd run typecheck
npm.cmd test
npm.cmd run build
npx.cmd playwright install chromium
npm.cmd run test:e2e
```

The default Playwright run uses API fixtures and skips the live scenario. For the live run, set `PLAYWRIGHT_LIVE=1` and use the same `FRONTEND_API_TARGET` as the development app. [Live browser test setup](docs/FRONTEND.md#automated-checks) · [Final checks and skips](docs/RELEASE_READINESS.md)

## Measured AI evaluation

These results came from a frozen synthetic benchmark against the bundled 18-source corpus. They describe retrieval quality and scoring-pipeline behavior under controlled inputs.

| Check | Measured result |
| --- | --- |
| Retrieval, 22 relevant and 4 outside-corpus queries | Recall@1 **95.45%**, Recall@3 **100%**, MRR@3 **1.00**, **4/4** outside-corpus queries returned no hits |
| Provenance at K=3 | **40/40** returned citations passed source and quote checks |
| Small language check, 4 queries per group | Recall@3 was **100%** for full and telegraphic English and **25%** for Spanish paraphrases |
| Scoring fixture, 25 cases × 3 runs | **69/75** runs scored, zero failed, **60/60** citations passed provenance checks, and **30/30** draft factual labels matched fixture-derived outputs |
| Local assessment on the same 75 runs | Zero aggregate scores and zero failures. Local coaching abstained from grading. |
| Orchestration, 2026-12-07 Linux Docker sample of three 3-question sessions per mode | Median **453.04 ms** standard and **518.01 ms** LangGraph, median **1 vs. 3** recognized topics, zero exact repeats in either mode |

The reported offline AI runs incurred **USD 0 in provider charges**. A separate hosted transport fixture estimated **USD 0.00108** per mode across seven mock attempts per session. Live provider latency, invoices, independent grading accuracy, and end-to-end accuracy gains from grounding remain unmeasured. [Evaluation dataset and methodology](docs/AI_EVALUATION_REPORT.md) · [Reproduction and trade-offs](docs/PORTFOLIO.md)

## Security and privacy

- Verified email, Argon2 password hashing, tracked server-side sessions, session revocation, Redis-backed throttling, and CSRF-protected writes.
- Owner-scoped access, private uploads and recordings, time-limited voice drafts, reviewed transcripts, and account and personal-data erasure with a status receipt.
- Per-operation hosted consent, bounded structured input and output, token and estimated cost reservations, and local fallback. The graph exposes fixed application nodes.
- Production HTTPS, secure cookies, restricted database roles, TLS for data services, private S3-compatible storage, network-disabled file parsing, an erasure journal, and encrypted backup and restore tooling.

[Security audit and production follow-up](docs/SECURITY_AUDIT.md) · [Backup and erasure design](docs/BACKUP_AND_RECOVERY.md)

## Deployment

The production templates target a single Linux host with Compose, Caddy, Gunicorn, a worker and scheduler, a network-disabled parser, and private upload, erasure journal, and backup storage. Configure DNS, TLS, SMTP, secret files, and bucket policies on the approved host. Review immutable image digests and run an encrypted backup before locked migrations. The release script orchestrates those steps and starts the application services. Validate HTTPS, registration, private uploads, and restore with erasure replay in staging. [Production runbook and release command](docs/DEPLOYMENT.md) · [Image release and rollback](docs/CI-CD.md)

## Known limitations

- The starter corpus is small and English-oriented. The measured multilingual result is based on four queries per group.
- Local feedback is unscored. The labeled fixture tests validate pipeline behavior. Independent model grading, claim entailment, question quality, and speech accuracy need evaluation.
- Scanned résumé documents require OCR before upload. Hosted AI and transcription require configuration and participant consent.
- The documented deployment has one availability domain. Public release depends on reviewing exact image advisories, staging ingress and offsite recovery, and completing the staff access controls.
- The project’s evidence comes from synthetic workloads and local verification. Production usage and capacity remain unmeasured.

## Future improvements

- Commission independent held-out reviews for grading, abstention, citation entailment, and question quality. Add multilingual and speech evaluation with synthetic or consented material.
- Measure queue latency and upload capacity under representative staging traffic. Track provider retries, latency, and billed cost per completed interview when hosted runs are approved.
- Evaluate OCR and a larger multilingual corpus. Keep publication versioned and preserve source provenance.
- Complete staff MFA, target-environment monitoring, and offsite recovery drills before expanding deployment.

## Project materials

- [Synthetic demo and five-minute script](docs/DEMO.md)
- [Résumé bullets, engineering decisions, and technical interview questions](docs/PORTFOLIO.md)
- [Release readiness and verification evidence](docs/RELEASE_READINESS.md)
- [Operational runbook](docs/OPERATIONS_RUNBOOK.md) · [Pilot cost assumptions](docs/COST_ESTIMATION.md)
