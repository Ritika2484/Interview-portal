# Operations runbook

Run Compose commands from the reviewed checkout using `--env-file /etc/interview/release-active.env -f deploy/compose.production.yaml`. Keep this file and the previous release record. Avoid unredacted `docker compose config` output and never place full environments, tokens or candidate data in incident tickets.

## Health and monitoring

- `GET /health/live/` checks Django liveness. `GET /health/ready/` verifies PostgreSQL, pgvector, operational schema and Redis. Container checks also cover Caddy, Celery and the parser socket. Investigate readiness failures with `ps` and `logs --tail 100 api parser worker beat db redis`. Test remote S3, SMTP and hosted AI separately with synthetic records.
- Django logs include route, status, latency and request ID. Celery uses the same JSON formatter. Docker rotates container output. Configure collection and restricted retention on the host. Caddy keeps access logging off by default. Exercise proxy and worker logs before relying on redaction.
- Prometheus privately scrapes bearer-protected `/ops/metrics/`, which Caddy blocks publicly. Observe request counts, API errors, p95 duration, successful-backup age, monthly hosted request reservations, token usage and transport failures. Provider dashboards remain authoritative for invoices. The optional monitoring profile evaluates alerts locally. It requires approved notification routing and an out-of-host availability check before serving real users.
- Check disk available, PostgreSQL connection saturation, Redis memory and pending job age. The VM is a single failure domain. Use SSH and Compose access for operator diagnostics. No public monitoring dashboard is configured.

## Hosted AI controls

Production enables reservation enforcement and denies hosted calls while the monthly limit or an operation reservation is zero. Set `AI_MONTHLY_LIMIT_MICROS`, `AI_USER_DAILY_LIMIT_MICROS` and `AI_USER_DAILY_CALLS` in the application environment. Set `AI_RESERVATION_MICROS` to a JSON object with positive integer worst-case USD micro-unit amounts for the enabled classes `generation`, `embedding`, `transcription`, or `speech`. One USD equals one million micro-units. Derive each value from the highest-price enabled model and the maximum request size, including reasoning tokens or media duration when billed.

The platform counter covers hosted attempts, including indexing and retries. Candidate-scoped calls also consume daily user allowances. The database locks make the pre-call reservations atomic across workers. Reservations are retained on timeout or failure because billing may already have occurred. Known token counts are recorded separately. Rate limits and operation budgets remain in force. Cover usage outside this app with an independent provider project cap. Never treat this estimated reservation system as a guarantee of provider billing.

## Operational actions

| Condition | Action and success criterion |
| --- | --- |
| 5xx or slow API | Match a request ID to API and proxy logs. Check the dashboard and data-service health. Roll back compatible image regressions. Close the incident when error rate and latency recover. |
| Redis or PostgreSQL unavailable | Check disk, max connections, passwords and certificate expiry. Preserve volumes. After restoring connectivity, verify readiness and a worker probe. Investigate leases and queue drain before re-enqueueing. |
| Jobs stuck | Verify worker and exactly one beat. Check memory and provider/storage transport errors. Existing leases and retries fence stale work. Avoid manually modifying state until the recovery path is understood. |
| Candidate parser unavailable | Check the parser's socket health, restarts and memory usage. Redeploy the reviewed parser image and confirm a synthetic PDF and audio clip work. Production worker retries are bounded and parsing stays in the isolated container. |
| S3 outage or deletion backlog | Confirm credentials, DNS and private bucket access. Check deletion outbox age. The periodic task retries deletions. After an upload failure or rollback, run `manage.py reconcile_private_blobs` to count old unreferenced objects. Review the result before adding `--apply`. Never run it against a bucket shared with another deployment. |
| Cannot record erasure | Investigate `erasure_journal_write_unavailable`, verify the journal bucket and restore conditional writes. Affected deletion requests return 503 and can be retried after service is restored. Confirm with a synthetic deletion and verify the object remains under retention. |
| Budget nearly exhausted | Inspect reservation rate and provider billing. Restrict affected provider traffic or lower the upper cap in the reviewed application configuration. Rotate credentials on suspected exposure. |
| Backup stale | Inspect timer status and remote upload verification. Repair credentials or capacity and rerun the backup service. A newer timestamp alone is insufficient evidence of restorability. |

Audio expires under the existing audio and draft policies. The maintenance task removes raw resume bytes after the configured age for finished analyses, retries object deletion and prunes stale AI counters. Reviewed resume text remains candidate data until deleted under the account or resume workflow. Set policies for backup retention and derived data with the data owner. [Recovery and erasure](BACKUP_AND_RECOVERY.md)
