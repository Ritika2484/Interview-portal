# CI and releases

`.github/workflows/ci.yml` defines **Platform CI**. It runs on pull requests targeting `main`, pushes to `main`, and manual dispatch. The manual image-release workflow also calls it before publishing. Jobs have timeouts, and newer runs supersede older runs for the same workflow, event and ref. Pull requests run with read-only repository access, including changes that only touch documentation.

## Required jobs

| GitHub check name | What it runs |
| --- | --- |
| `backend-tests (3.12)`, `backend-tests (3.14)` | Full Django/Pytest suite against PostgreSQL 17 with pgvector and Redis 7.4. Runs a real Celery worker, FFmpeg audio tests, the Swagger JavaScript check and the Node recorder tests. |
| `backend-lint` | Ruff lint and format checks plus the repository guard for accidental environment files and conflict markers. |
| `migration-check` | Django system checks, unapplied model changes check, migrations from an empty service database, and strict OpenAPI validation. |
| `authentication-tests` | Account lifecycle, password reset, sessions, CSRF, role escalation, cross-user access, and erasure tests. |
| `rag-tests` | Real pgvector retrieval, the labeled relevance benchmark, grounding and citations, index versions, tenant boundaries, and embedding failures. |
| `ai-agent-tests` | LangGraph routing, checkpoint recovery, state transitions, and operation limits. |
| `ai-response-validation` | Structured extraction and scoring, prompt injection, malformed output, bounded retries, transport failures and spend controls. |
| `frontend-lint`, `frontend-typecheck` | ESLint and TypeScript checks. |
| `frontend-tests`, `frontend-build` | Vitest and the production Vite build, each installed from `frontend/package-lock.json`. |
| `python-dependency-audit`, `javascript-dependency-audit` | pip-audit of runtime and development pins, and npm's audit of the frontend lockfile, including development dependencies. |
| `secret-scan` | Gitleaks scans the checked-out commit's reachable Git history with findings redacted. |
| `security-static` | Bandit blocks configured medium- and high-severity Python findings. |
| `workflow-lint` | actionlint validates the GitHub Actions workflow files. |
| `container-smoke` | Builds and starts the disposable development Compose stack. Runs Playwright fixtures and the live synthetic Django/Mailpit candidate journey. |
| `docker-build` | Builds both production images and runs the isolated production Compose smoke. |
| `ci-gate` | Checks every required job result, including the backend matrix. Each result must be `success`. |

The focused authentication and AI jobs repeat selected tests from the full suite so regressions are easy to locate. Require only **`ci-gate`** on `main`. Add each new mandatory job to its `needs` list. [GitHub ruleset setup](BRANCH_PROTECTION.md)

## Environment and reports

- Standard CI needs no repository secrets, AI credentials, cloud resources, or production configuration. Pytest uses `config.settings.testing`, the disposable `interview_ci` PostgreSQL service database with a separate Django test database, and Redis DBs 0, 1 and 2 for caching, the broker and results. The workflow supplies `DATABASE_URL`, `REDIS_URL`, `CELERY_BROKER_URL`, and `CELERY_RESULT_BACKEND`.
- `ANALYSIS_PROVIDER=local`, `RAG_EMBEDDING_PROVIDER=local`, `VOICE_STT_PROVIDER=disabled`, and `VOICE_TTS_PROVIDER=browser` are the defaults. Provider and tracing keys are empty. Tests that exercise provider transports use mocks and synthetic inputs.
- The development Compose smoke uses `scripts/initialize_env.py` to create a fresh runner-only `.env`. It uses Mailpit for email and sets `PLAYWRIGHT_LIVE=1` to run the live browser case. The production smoke generates its own scratch configuration, certificates and accounts.
- Python and npm caches key on repository pins and the npm lockfile. Failed and successful test runs can attach the available JUnit XML and Python coverage XML for seven days. The migration job also publishes the validated OpenAPI schema. CI keeps raw environment files, mailboxes, unredacted secret reports, and worker logs out of artifacts.

## Run checks locally

From the repository root in PowerShell with Docker Desktop running, pinned development tools installed and your development Compose environment prepared:

```powershell
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m ruff format --check .
node --test backend/tests/voice_browser.test.mjs
actionlint
docker compose up --build --wait --wait-timeout 240 api worker
docker compose exec -T api python manage.py check
docker compose exec -T api python manage.py makemigrations --check --dry-run
docker compose exec -T api python manage.py spectacular --validate --fail-on-warn --file /tmp/openapi.yaml
docker compose --profile test run --rm test python -m pytest --cov
.venv\Scripts\python.exe -m pytest backend/tests/test_schema.py::test_swagger_interceptor_uses_one_current_same_origin_csrf_header
```

The verification commands assume a disposable development stack with local-only providers and synthetic data. Run `pip-audit --strict --disable-pip --no-deps -r requirements/base.txt -r requirements/dev.txt`, `bandit -r backend/apps backend/config scripts deploy --severity-level medium`, and `gitleaks git --redact=100 --no-banner --log-opts='--full-history -m HEAD' .` from the repository root with the tools installed.

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run lint
npm.cmd run typecheck
npm.cmd test
npm.cmd run build
npm.cmd audit
npx.cmd playwright install chromium
$env:PLAYWRIGHT_LIVE = '1'
$env:FRONTEND_API_TARGET = 'http://127.0.0.1:8001'
npm.cmd run test:e2e
```

Set `FRONTEND_API_TARGET` to the port published by your local Compose stack. Compose defaults to 8000 unless your `.env` overrides it. Use `PLAYWRIGHT_MAILPIT` if Mailpit uses a port other than 8025. The local Docker test container lacks Node, so run the listed Swagger test separately under a host Python environment with Node available. Linux CI runs it as part of the full matrix. [Executed results](CI_TEST_REPORT.md) · [Production smoke commands](DEPLOYMENT.md#local-verification)

## Troubleshooting

- For a waiting or missing `ci-gate`, check the PR base, merge conflicts, skip-CI commit markers, workflow approvals for forks and the selected ruleset check. A run superseded by a newer commit can be cancelled. The latest commit must have a successful gate.
- A database or Celery failure calls for checking the service health checks, the worker startup, and the cache, broker and result URLs. Pytest creates its own database. The worker probe also requires migrations on the disposable service database.
- A failure in the live browser case calls for checking the Vite proxy target, Mailpit and the Celery worker. Run it against an isolated stack. A browser binary error calls for installing the Playwright Chromium build.
- For a dependency finding or secret match, inspect only the redacted finding and its rule or advisory. Patch affected pins and lockfiles or rotate a real credential. Keep the check enforced while resolving findings.

## Publication and rollback

The manual **Publish reviewed images** workflow calls the same CI, builds both digest candidates and exercises encrypted recovery. Trivy attaches OS findings and blocks publishing on high or critical findings with a vendor fix available. Review remaining advisories before deployment. The publish job uses the protected `release-artifacts` environment and a job-scoped package write permission. Keep the registry private and give the host read-only pull credentials.

- Record the digests, commit, migration plan, backup object and operator approval before executing the host release script.
- A failed gate or migration stops rollout before swapping images. If the prior images support the current schema, storage references and erasure journal, redeploy the prior release file and verify login, readiness and a worker probe.
- If the schema or data is damaged, restore to a separate database, reconcile writes and erasures after the snapshot, and verify before directing traffic to it. [Recovery](BACKUP_AND_RECOVERY.md)

Dependabot proposes Python, npm, Docker and Actions updates. Review transitive changes, rebuild exact digests, and verify database extension upgrades in a restore rehearsal.
