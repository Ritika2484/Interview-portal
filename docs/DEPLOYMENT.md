# Production deployment

Phase 12 prepares an opt-in pilot on a single **Hetzner Cloud CX33-class x86 VM**, with Docker Compose and private S3-compatible buckets for uploads, the erasure journal and encrypted backups. Use a region allowed by the application's data policy. The configuration uses PostgreSQL 17 with pgvector, Redis with TLS, Gunicorn, a Celery worker and singleton beat, a network-disabled candidate file parser, and Caddy for the built React app and same-origin API. [Cost comparison](COST_ESTIMATION.md)

The operator owns OS and container patches, PostgreSQL and Redis maintenance, disk capacity, TLS rotation and recovery. A VM outage takes the entire app offline. The design assumes a small pilot with brief maintenance windows. Move stateful services to managed infrastructure before accepting a high-availability commitment.

| Platform | Fit | Constraints |
| --- | --- | --- |
| Hetzner Cloud VM | Runs the supplied Compose topology. pgvector and workers use the same container images as the tested stack. S3-compatible storage and egress policy are independent of compute. | Single failure domain. Operator runs the database, broker, ingress, and restore drills. Validate firewall rules and certificate rotation. [Hetzner Cloud](https://www.hetzner.com/cloud/cost-optimized/) |
| Render | Managed PostgreSQL supports `vector`, paid Key Value persists data, and Docker web and background worker services are available. | Separate always-on API, worker, scheduler, and reverse proxy add fixed cost. Rework internal routing and verify managed Redis and PostgreSQL TLS settings before switching. Use a private external bucket for shared uploads. [Postgres extensions](https://render.com/docs/postgresql-extensions) · [Workers](https://render.com/docs/background-workers) · [Pricing](https://render.com/pricing) |
| Railway | Supports Docker services, PostgreSQL templates with pgvector, private networking, and S3-compatible buckets. A worker and beat can run as separate services. | Metered cost depends on RAM, CPU and volume use. Evaluate single-node versus managed HA and verify backups, role grants and certificates for the selected tier. [PostgreSQL](https://docs.railway.com/databases/postgresql) · [Buckets](https://docs.railway.com/storage-buckets) · [Pricing](https://docs.railway.com/pricing) |

## Prepare the host

1. After approval, prepare a supported Linux VM with at least 8 GiB of RAM for this topology. Install Docker Engine, Compose v2, Bash, OpenSSL, age, rclone and flock. Restrict SSH to the operator network. Permit public TCP 80 and 443 only. Use a DNS-only record pointing at the VM. Do not publish broker, database, API, or Prometheus ports. The proxy subnet in the Compose file must be free on the host.
2. Place the release checkout in `/opt/interview`. Copy the templates from `deploy/*.env.example` to `/etc/interview/` and replace every placeholder. Use a secret manager or root-readable files with mode 0600. Quote values if required by Compose dotenv parsing. Use independently generated hex database and Redis passwords, a strong Django secret, and an independent scrape token. Keep a reviewed redacted configuration record separate from the secrets.
3. Create separate private upload, erasure journal and encrypted backup buckets after approval. Set bucket-scoped application, recovery and rclone credentials. Validate provider TLS, region, blocked public endpoints, lifecycle and private deletion. Confirm immutable journal writes and record activation before taking the first covered backup. Leave any previously used upload bucket configured until old objects are migrated or erased. [Journal and recovery](BACKUP_AND_RECOVERY.md#erasure-journal)
4. Create the internal CA and service certificates with `bash deploy/internal-tls.sh /etc/interview/tls`. Store its signing key offline. The application mounts only the public CA, and each data service mounts only its own certificate directory. PostgreSQL verifies the hostname `db` and Redis uses `redis`. Caddy manages public ACME certificates. Local smoke uses a locally trusted Caddy CA.
5. Create `/var/lib/interview/ops` for the backup freshness marker and release locks. Give the API read access to that directory and configure the scrape token file for the Prometheus container user. Provision an authenticated TLS SMTP provider and verify deliverability. The example starts with hosted AI and transcription disabled. [Operations](OPERATIONS_RUNBOOK.md)

## Release and migrate

Use the exact backend and frontend digests emitted by the gated image workflow. Store the current and candidate release files separately. Evaluate the migration plan before release and apply additive changes while the previous images still run. Back up first. PostgreSQL bootstrap creates pgvector as an administrative role and grants a migration role DDL. The runtime role gets table and sequence access without schema creation. Bootstrap SQL runs only on a new database volume. Existing installations need a separately reviewed grants and ownership migration.

```bash
cd /opt/interview
# Use only reviewed settings for the intended host.
export RELEASE_ENV=/etc/interview/release-candidate.env
# Load BACKUP_RECIPIENT, BACKUP_REMOTE, BACKUP_STATUS_DIR and RCLONE_CONFIG from approved secrets/settings.
bash deploy/release.sh
```

The script takes a host release lock, pulls the reviewed images, checks the data services, uploads and verifies the encrypted pre-migration backup, runs Django deployment checks, runs forward migrations under a PostgreSQL advisory lock, then starts the API, parser, worker, beat and frontend. Run the HTTPS and authentication smoke before marking the candidate configuration active. Use `docker compose --env-file "$RELEASE_ENV" -f deploy/compose.production.yaml --profile monitoring up -d prometheus` to enable internal alert rules. [Rollback](CI-CD.md) · [Backups](BACKUP_AND_RECOVERY.md)

## Local verification

From the repository root with Docker Desktop, Python and Git for Windows installed:

```powershell
docker build --target production -f backend/Dockerfile -t interview-api:phase12-local .
docker build -f frontend/Dockerfile -t interview-ui:phase12-local .
.venv\Scripts\python.exe deploy/production_smoke.py
```

On Linux run the same builds and `python deploy/production_smoke.py`. The smoke creates a randomly named Compose project, generated certificates and scratch volumes. It binds the listener to loopback, tests production behavior with synthetic accounts, and tears down the scratch project. Keep it on a separate test host if the configured private subnet already exists.

With `age`, `age-keygen` and `rclone` on PATH, add `--recovery` to verify encrypted restore, erasure replay, private local S3 operations and the internal Prometheus scrape.

### Before inviting candidates

- [ ] Approve spend, hosting and storage regions, DNS, deletion and processor terms. Approve the digest artifacts and image OS scan.
- [ ] Confirm ports and firewall, certificate verification, strong secrets, private buckets, upload limits and readiness.
- [ ] Check registration mail, CSRF and cookies, resume/voice uploads, expiration and S3 deletion using synthetic accounts on the actual environment.
- [ ] Rehearse encrypted offsite restore and erasure reconciliation on the approved infrastructure. Confirm parser isolation and review OS findings for the exact release digest before broad public uploads.
- [ ] Confirm worker recovery, operational paging and backup alerts, and measure a realistic workload. Leave administrator access gated under the existing MFA policy.
- [ ] For hosted AI, approve provider terms and hard provider-side spend limits, set conservative operation reservations, and complete the independent quality review.

## Release readiness report

| Area | Verified locally | Open gate |
| --- | --- | --- |
| Production images and topology | Both production Dockerfiles built. The isolated Compose drill exercised certificate-verified HTTPS, SPA routing, authenticated sessions and CSRF, pgvector migrations, Redis TLS, a Celery round trip and private Prometheus scraping with five rules loaded. | DNS and public ACME issuance, host firewall, capacity, external availability monitoring and delivery to the approved alert destination. |
| Image advisories | Updating the OS packages cleared all six high-severity package findings that had available fixes. Trivy found zero OS advisories in the rebuilt frontend image. | The final Debian backend scan lists 17 critical and 449 high package findings without vendor fixes listed. Review applicability, including FFmpeg, before approving public uploads and deployment. [Debian FFmpeg advisory](https://security-tracker.debian.org/tracker/CVE-2026-135736) |
| Storage and cleanup | The local S3-compatible service accepted signed TLS uploads, reads and deletes. The isolated parser processed a PDF and WAV and rejected a malformed PDF. Backend tests cover owner-scoped access, retry, and retention. | Check the actual provider's bucket permissions, object lifecycle and journal retention lock. Reconfirm parser controls and capacity on the staging host. |
| Backup and restore | The Windows drill produced an age-encrypted archive, read it back through rclone, restored PostgreSQL and pgvector, and twice replayed a synthetic post-snapshot account erasure. | Run the Linux timer and restore with the actual offsite storage, approved key custody and retention policies. |
| CI and code checks | Docker backend suite had 231 passes and one Node-dependent skip. The skipped Swagger test passed separately under Windows. Django checks, migration drift, strict OpenAPI and Ruff passed. The frontend production build, five Vitest tests and ten Playwright cases passed, including a browser run against local Django and Mailpit. | Run the GitHub workflows and configure branch and release approvals. |
| AI controls | Verified reservations and reported tokens with mocked transports, plus local privacy and storage tests. | Approve the provider account cap, reconcile measured invoices and verify independent AI quality before enabling hosted workloads. |

Local reports are under the ignored `reports/` directory. This configuration is ready for an approved, isolated staging rehearsal. Public use is blocked pending the open gates.
