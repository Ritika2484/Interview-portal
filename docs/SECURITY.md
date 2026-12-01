# Security, authorization and privacy

Status updated 2026-11-26: authentication, session revocation, owner profiles and current-data deletion are implemented alongside production TLS/cookie guards and minimized logs. Admin/docs remain disabled in production; administrator API login is blocked pending MFA. Staff MFA, export/provider-consent workflows, backup erasure replay and production operations remain pending. See [current account boundaries](AUTHENTICATION.md). Other requirements below remain target design; deployment jurisdiction, contracts and legal obligations require review before public launch. This document does not assert regulatory certification.

## Threat model and trust boundaries

Protect credentials, resumes, job descriptions, voice recordings, transcripts, interview answers, feedback, learning history, provider secrets and operational budgets. Treat the browser, every uploaded file, retrieved document, model response and external provider as outside the trusted application boundary.

Primary threats: account takeover, enumeration, cross-user object access, malicious documents/archives, prompt injection, unauthorized retrieval, leaked signed URLs, XSS/CSRF, SSRF, supply-chain compromise, stolen provider credentials, resource exhaustion, task replay, and data retained after deletion. Controls apply to both synchronous API routes and asynchronous workers; moving work into a queue never bypasses ownership checks.

## Authentication

Implementation update 2026-11-26: [Phase 2](AUTHENTICATION.md) implements registration/verified login/recovery, tracked 12-hour idle/seven-day absolute sessions, hashed single-use tokens, shared atomic Redis limits, owner profiles, role checks and current-data erasure. Staff MFA, provider consent/export, backup erasure replay and production operations remain pending. Production admin stays disabled and administrator API login is blocked until MFA exists; no security control was relaxed to expose it. Policy acceptance is currently recorded at registration; optional provider consent endpoints are not implemented.

Use a custom Django User with case-insensitive unique email from the first migration. Verify email before accepting personal documents or running inference. Hash passwords with Django's Argon2id hasher configured first, with supported fallback hashers for upgrades. Passwords: 12–128 characters, Django common/similarity validators, paste and password managers allowed, no arbitrary periodic resets. Never log passwords or reset links.

Use database-backed Django sessions and Secure, HttpOnly, SameSite=Lax session cookies scoped to the host. Clients send `X-CSRFToken`. Django checks trusted origins and CSRF on unsafe methods, including login, logout, registration, and password reset. Keep CORS off for same-origin deployment. Django enforces a 12-hour idle timeout and a seven-day absolute lifetime. A successful authenticated write renews the idle timeout. Read-only requests, including status polling, and rejected writes leave it unchanged. Account deletion and logout-all require recent reauthentication.

Rotate session ID on login, revoke current session on logout and all sessions on password reset/account deletion. Maintain user-session lookup for revocation. Verification/reset tokens are random, hashed at rest, single-use and purpose-scoped; verification expires in 24 hours, reset in 30 minutes. Generic registration/reset/resend responses reduce enumeration; normalize timing where practical. Reject login without verification using a generic safe error and a resend path. Apply IP/account rate limits without enabling permanent attacker-triggered account lockout.

Staff use separate protected admin access, mandatory MFA through a maintained integration or identity-aware proxy, no shared accounts, short sessions and recovery codes stored securely. User MFA and OAuth are future enhancements; staff MFA is a launch gate.

## Authorization matrix

| Capability | Anonymous | Verified learner | Curator | Operations administrator |
| --- | --- | --- | --- | --- |
| Register/login/reset | Public with CSRF/rate limits | Own account | Own account | Own account |
| Private profile/resume/JD/interview/media/plan | None | Own only | Own only | No content access by default |
| Read published reference excerpts | None | Through authorized use | Yes | Health/metadata only |
| Publish knowledge/rubrics/resources | None | None | Explicit model permissions | Only if separately granted curator role |
| Retry infrastructure jobs/inspect metrics | None | Own allowed operations | Own only | Scoped operational metadata |
| Export/delete personal data | None | Own + recent auth | Own + recent auth | Audited support workflow, no bulk content browsing |

Curator and ops are permission bundles, not automatic implications of `is_staff`. Disable broad Django admin registration for sensitive content. Emergency access requires time-limited elevated permission, reason, independent approval and audit; no standing all-resume access. Superuser credentials are break-glass only. Initial deployment has individual ownership, not organization tenants; organization membership must not later be inferred from email domain.

Scope every ORM read before serialization and every background job at execution and commit. Validate cross-resource ownership, nested routes, media purpose and source scope. UUIDs are not authorization. Signed storage URLs are issued only after authorization and expire within 60 seconds; do not log query strings. Strip cookies/auth headers on external calls. Cache keys include owner and content/model version; personalized results never enter global caches.

## Input, upload and browser controls

The preparation workflows implement private storage, content and structure checks, bounded worker extraction, evidence validation, and explicit hosted-analysis opt-in. In the production topology, candidate document extraction and audio decoding run in a nonroot, network-disabled parser with a read-only root filesystem, bounded subprocesses, and no database, broker or object storage credentials. Workers submit bounded data through a private Unix socket. Malware scanning and environment-specific operating-system hardening remain separate release checks. [Storage controls and limits](RESUME_JOB_ANALYSIS.md#storage-privacy-and-operational-bounds) · [Deployment](DEPLOYMENT.md)

Resume limits: PDF/DOCX, 10 MiB, 50 pages, 200,000 extracted characters. Phase 7 audio defaults to 8 MiB and two decoded minutes per turn, with deployment ceilings of 10 MiB and five minutes. Enforce body limits at the proxy and validate upload bytes, container, codec and decoded duration in the application. Sniff MIME/signature, validate archive structure/compression ratio, reject macros, encrypted files, malformed containers and extension/content mismatch. DOCX extraction ignores external relationships and embedded objects. Resume names are display metadata only. [Voice validation and retention](VOICE_INTERVIEWS.md#limits-processing-and-privacy)

Uploads start in private quarantine. Malware scan fails closed: unavailable scanner leaves pending/retryable, not clean. Run parsers, FFmpeg and scanners with no outbound network, restricted filesystem, CPU/memory/time limits, non-root identity and read-only root. Do not execute embedded scripts, resume code samples or uploaded binaries. Reject scanned-image resumes with an OCR-not-supported explanation initially. Decompression/time limit tests are release gates.

Use parameterized ORM/SQL, serializer allowlists and bounded filters. Never `eval` model outputs or deserialize arbitrary pickle/checkpoint objects. Render plain text or sanitized restricted Markdown; disable raw HTML and script URLs. Set CSP (restrict scripts/connect/media origins), HSTS after HTTPS validation, `X-Content-Type-Options: nosniff`, restrictive `Referrer-Policy`, clickjacking protection and microphone Permissions-Policy for self. Microphone access is requested only after user action. Keep file downloads `Content-Disposition: attachment` where appropriate. Avoid storing personal content in browser analytics, service-worker caches and session replay tooling.

## AI and agent controls

- Treat documents and retrieved text as untrusted quoted evidence, not instructions. Delimit context and keep system policy separate. Injection detection is advisory; tool restrictions and access control are the enforcement boundary.
- Retrieval filters owner/scope before sending context to a model. Shared corpus publication requires curator review and license metadata. Do not index users' answers into a shared corpus.
- Allowlist tools to typed domain services; no arbitrary SQL, shell, web browsing, filesystem reads, email, code execution, or generated URL fetching. Model-generated IDs are validated against the operation's authorized input set.
- Enforce Pydantic schemas, bounded strings/scores, citation offsets, reference ownership, graph transition rules and step/token/spend budgets. Unsupported facts trigger abstention/provisional evaluation. Do not expose hidden prompts, private rubrics during an interview, internal traces or chain-of-thought.
- Redact contact details and unnecessary identifiers before hosted calls. Redaction reduces disclosure but does not guarantee de-identification; resumes and answers can remain identifiable.
- Provider endpoints and region are deployment allowlists. Never accept arbitrary user-supplied base URLs. Hosted fallback is prohibited unless the consent/data-processing policy permits that exact provider class and region.
- Keep provider keys in secret storage, rotate them, scope projects, configure vendor spend limits and reconcile metered usage. Use per-attempt accounting and atomic budget reservations; client-side caps are insufficient.
- Pin prompt/schema/model/rubric versions, run regression evaluations before changes, and review dependency/model licenses and downloads. No training or fine-tuning on personal data without a separate future opt-in policy.

## Consent and data minimization

Show a clear notice before uploading a resume and before recording audio. Recording consent is separate from optional storage of audio. Hosted inference requires disclosure of categories sent, provider/subprocessor, purpose, region and retention terms; if declined, offer local/text capability where available or explain the unavailable feature. Browser/device TTS may involve an OS vendor and requires a separate disclosure.

Default to retaining transcript/corrected answers rather than raw audio. Do not collect government IDs, birth dates, demographic attributes or unrelated employment data. Exclude protected traits from prompts/scoring; do not infer emotion, health, honesty, personality or employability from voice. Allow user review of extracted skills and transcripts. User consent revocation blocks new dependent calls and cancels queued work; already transmitted provider data follows the agreed provider policy, which must be explained honestly.

No production data in development/test. Synthetic fixtures and separately consented benchmark recordings only. Do not send sensitive payloads to optional tracing SaaS by default. Providers must be reviewed for contractual data use, retention, deletion mechanisms and regional processing; do not claim zero retention without a verified agreement.

## Retention and deletion

Proposed defaults, configurable centrally and visible in product policy:

| Data | Default retention | Required handling |
| --- | --- | --- |
| Rejected/quarantined files | <=24 hours after failure | Purge file and parser intermediates; safe failure metadata only |
| Raw user audio | Expires within 24h of upload | Playback is owner-scoped. Scheduled purge and manual deletion remove the stored bytes. |
| Unconfirmed and source transcript drafts | 48h from upload by default | Confirmed text follows interview retention. |
| Normalized audio and hosted question audio | Temporary processing and playback | Normalized WAV and hosted speech output are transient. |
| Resumes/JDs/extracted analyses/private vectors | Until user deletes or account inactive 12 months | Notify 30 days before inactivity purge; deleting source cascades private derivatives |
| Answers/transcripts/evaluations/learning history | Until deletion or same inactivity policy | Include checkpoints, excerpts, caches and analytics in deletion |
| Operational job payloads/results and AI attempt diagnostics | 30 days after terminal state | Preserve only minimized provenance needed by retained reports; aggregate content-free cost statistics may remain |
| Idempotency replay metadata | 24 hours | No raw sensitive response copies |
| Privacy export artifact | <=24 hours | Authenticated, short-lived download, auto-delete |
| Security audit metadata | 90 days | Minimize/pseudonymize subjects, restricted access |
| Encrypted backups | Rolling 30 days | Expiry enforced; restored data remains blocked until erasure replay |

Retain minimized model/prompt/schema/rubric version, usage totals and reference IDs for as long as a dependent analysis or evaluation exists, so operational cleanup does not break provenance foreign keys. Remove detailed diagnostics after 30 days; private provenance is still purged with its source/account. Prompt templates are versioned code assets, not retained copies of private input prompts.

On deletion request: revoke sessions or block affected resources immediately, fence/cancel queued and running jobs, and record an erasure manifest. Within seven days purge live database content, objects and versions, private chunks/vectors, graph checkpoints, caches, exports, evaluation excerpts and learning/analytics derivatives. Resumes/JDs used by active sessions invalidate/cancel those sessions. Dependent reports are invalidated/purged, not left as copies of erased content. Account exports include original documents, structured analyses, answers, scores, plans and consent history in portable JSON plus files; exclude secrets and others' corpus content.

Backup copies expire within 30 days; user-facing policy distinguishes immediate loss of access, live purge deadline and backup expiry. Minimal erasure receipts contain random subject reference, request time and completion state, never deleted content. Maintain an erasure ledger outside ordinary restore rollback scope so restoration can reapply deletions before serving traffic. Provider deletion is requested where supported/contracted; expose any unavoidable vendor retention period. Alert on overdue erasure and verify object-version cleanup. Revocation/deletion racing with inference must prevent committing the returned result.

## Operational security and incident response

TLS for external traffic and database/broker connections where supported; encryption at rest for database, objects and backups using managed keys. Separate production/staging accounts, databases, buckets and credentials. Private network for data services, no public broker or admin DB port. Least-privilege runtime DB role; separate migration role and restricted checkpoint schema access. Secrets never in images, frontend bundles, repository, errors or logs. Secret scanning and dependency/container scanning run in CI; lockfiles, model hashes and an SBOM record supply chain inputs.

Use structured audit events for auth, consent, access elevation, publication, export/deletion, operational overrides and budget changes. Redact request bodies by default. Alerts go to operators through an established incident channel configured at deployment; this design does not send messages. Incident procedure: triage -> contain/revoke keys/sessions -> preserve minimal evidence -> assess affected users/data -> recover and replay deletion ledger -> communicate according to applicable obligations -> post-incident fixes and regression tests. Assign named incident and privacy owners before launch.

Security gate: no unresolved critical/high exploitable findings; cross-owner denial tests for every route/worker; staff MFA; restore+erasure drill; verified provider contracts/consent; rate/budget enforcement; malware fail-closed; and tested secret rotation. Full test mapping is in [testing strategy](TESTING_STRATEGY.md).
