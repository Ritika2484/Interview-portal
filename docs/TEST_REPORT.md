# Test report

Run date — 2026-11-30, Asia/Calcutta. Tests used synthetic data, Windows with Chrome, and the local Docker Desktop Compose stack with PostgreSQL 17, pgvector, Redis, Celery and Mailpit. AI providers were deterministic or mocked. The live browser scenario used local Django and Mailpit. No hosted provider calls were made.

## Executed checks

| Check | Result |
| --- | --- |
| Native backend baseline | 211 passed, 4 skipped, 92% rounded line coverage. The real worker, broker and result backend probe passed. Four audio checks skipped because the Windows PATH did not have FFmpeg. |
| New regressions before fixes | Six failures. Four auth routes raised 500 for invalid body shape, a read renewed idle activity, and blank citation evidence passed. The first throttle fix exposed the independent serializer error. |
| Linux Compose after code fixes | 219 passed, 1 skipped, 92% rounded line coverage. All four real FFmpeg audio checks passed. Node was unavailable inside the container for the Swagger JavaScript check. |
| Linux Compose rebuilt with DRF 3.18.3 | 219 passed, 1 skipped, 92% rounded line coverage. Same container-only Swagger skip. The test image was rebuilt. The existing app containers were left running on their current images. |
| Patched DRF on Windows | 4 OpenAPI and Swagger tests passed, including the JavaScript check. Strict OpenAPI validation passed again on DRF 3.18.3. |
| Final auth and RAG regression pass | 76 passed on Windows after preserving the existing throttle buckets for malformed input. Ruff, system checks, and migration drift checks also passed after the final edit. |
| Frontend | ESLint, TypeScript and the production build passed. Vitest passed 5 tests. Playwright passed 10 Chrome scenarios, including the live Django/Mailpit smoke. |
| Standalone recorder | 7 Node tests passed. They cover consent, microphone denial, formats, pause, limits, cleanup and network retry. |
| Django and static checks | `pip check`, Ruff lint and format checks, Django system checks, migration drift check, strict OpenAPI schema validation, and `docker compose config --quiet` passed. |
| Bandit 1.9.4 | Four low-severity findings, zero medium or high, and no scanner errors. The reviewed flags are imports and argument-vector invocations of subprocess in the FFmpeg wrapper and local test runner. They use fixed commands without a shell. |
| npm advisories | Zero advisories reported by `npm audit` for the locked dependency graph. |
| Python advisories | The 18 development-only pins had zero reported advisories. The first scan of the 91 runtime pins reported three advisories in DRF 3.18.1. After pinning 3.18.3, the runtime scan reported zero. The initial runtime lookup hit a certificate trust failure. The successful retry used the host certificate store with verification enabled. |
| Targeted secret check | Zero matches for the checked provider, Git hosting, cloud-key ID and private-key patterns across 226 tracked files and Git history additions. `.env` was ignored and had no tracked history. |
| Offline AI checks | Ran the starter retrieval suite, a 12-query language/style sample, and two 75-run feedback benchmark modes. [Measured results](AI_EVALUATION_REPORT.md) |

## Functional and recovery coverage

- Backend suites exercised registration, password reset, verification, login and revocation, resume/job analysis, skill comparisons, text/voice practice, adaptive follow-ups, feedback, retrieval, learning and deletion. Playwright exercised the live account, job, interview, learning and erasure journey. Other browser workflows used HTTP fixtures, including resume upload, voice transcript review and admin ingestion.
- Synthetic tests exercised provider timeout and invalid responses, embedding and transcription failures, broker round trips, duplicate answers and uploads, session and lease recovery, network retry, and concurrent requests. Readiness tests inject database and Redis failures. Auth tests verify fail-closed behavior during Redis failure.
- A disposable test database also exercised real transport failures. A reserved, non-listening loopback port produced connection refusals from Redis and PostgreSQL separately. Liveness stayed at 200, readiness returned 503, and auth failed closed during the Redis outage. Restoring each connection setting restored readiness to 200.
- Physical microphone capture and device playback, actual service restarts and network partitions, and production TLS and reverse proxy behavior were not run. The developer stack was left running. The manual plan covers those checks in a disposable environment. [Manual plan](MANUAL_TEST_PLAN.md)

## Bounded load smoke

Loopback HTTP to the Compose dev server on port 8001. Each endpoint had 5 warm-ups, then 80 measured requests across four clients. Requests had a five-second timeout, with redirects disabled.

| Endpoint | Results | p50 | p95 | Max | Throughput |
| --- | --- | ---: | ---: | ---: | ---: |
| `/health/live/` | 80 × 200 | 8.58 ms | 12.79 ms | 18.17 ms | 417.24 req/s |
| `/health/ready/` | 80 × 200 | 25.60 ms | 37.67 ms | 50.71 ms | 147.42 req/s |

An independent load sample ran four authenticated Django test clients against a disposable PostgreSQL test database and real Redis. Each client read a profile, interview list, own interview detail and learning progress five times after warming the paths. All 80 responses returned 200. Latency was 46.61 ms p50, 95.10 ms p95, and 109.06 ms max at 75.84 requests per second. This in-process sample measures middleware, serialization and storage access without a network proxy. Queued writes, upload throughput, provider capacity and production traffic remain unmeasured.

## Reproduce

```powershell
.venv\Scripts\python.exe -m ruff check backend scripts
.venv\Scripts\python.exe -m ruff format --check backend scripts
.venv\Scripts\python.exe backend/manage.py spectacular --validate --fail-on-warn --file reports/qa-openapi.yaml
node --test backend/tests/voice_browser.test.mjs
docker compose config --quiet
docker compose build test
docker compose --profile test run --rm --no-deps -e OPENAI_API_KEY= -e GEMINI_API_KEY= -e RAG_EMBEDDING_PROVIDER=local -e VOICE_STT_PROVIDER=disabled -e VOICE_TTS_PROVIDER=browser test python -m pytest --cov --cov-report=term
Set-Location frontend
npm.cmd run lint
npm.cmd run typecheck
npm.cmd test
npm.cmd run build
$env:PLAYWRIGHT_CHANNEL = 'chrome'
$env:PLAYWRIGHT_LIVE = '1'
npm.cmd run test:e2e
```

Raw local results are in the ignored `reports/` directory. [Audit findings and release blockers](SECURITY_AUDIT.md)

## Production follow-up

| Check | Executed result |
| --- | --- |
| Django in Docker | 231 passed and one Node-dependent Swagger test was skipped. That test passed separately on Windows. The suite includes rollback on erasure journal failure, ownership, dry-run, invalid journal records and idempotent replay. |
| Static and configuration checks | Ruff lint and formatting, Django system checks, migration drift and strict OpenAPI validation passed. |
| Frontend | ESLint, TypeScript, the production Docker build, five Vitest tests and seven Node voice-recorder tests passed. Ten Playwright cases passed, including real registration, Mailpit verification, interview practice, learning and deletion using a synthetic account. The Windows runner needed its test Vite helpers stopped after the assertions finished. |
| Production recovery drill | The final isolated Compose run passed HTTPS, session and CSRF checks, pgvector migrations, Redis TLS, a Celery task, the no-network parser, private S3 operations against a local emulator, Prometheus scraping and an encrypted archive restore followed by two erasure replays. A prior run timed out during worker startup. The final run used the revised worker probe. |
| Container OS scans | Both rebuilt application images were scanned. No high or critical findings with vendor fixes available remained. The final backend report still lists 17 critical and 449 high package findings. The frontend report has zero OS findings. |

Evidence includes `qa-phase12-followup-backend.xml`, `qa-phase12-swagger-js.xml`, `phase12-verified-smoke.txt`, `phase12-verified-api-os.json` and `phase12-candidate-ui-os.json` under `reports/`. The target cloud, live hosted AI, GitHub execution and the Linux backup timer remain outside this local verification. [Release gates](DEPLOYMENT.md#release-readiness-report)
