# Security audit

Audit date — 2026-11-30, Asia/Calcutta. Scope included the Django APIs and workers, React client, PostgreSQL models and migrations, Redis, AI and retrieval code, LangGraph, Dockerfile, Compose, production settings, and CI. Evidence came from source inspection, automated tests, local HTTP, static analysis, and dependency advisories. [Executed checks](TEST_REPORT.md)

## Verified findings

| ID | Severity | Finding | Fix |
| --- | --- | --- | --- |
| SEC-01 | Medium | A JSON body with the wrong shape raised HTTP 500 on login, registration, resend verification, and password reset. The rate limiter expected an object and the strict serializer independently failed to construct a validation response. | Apply the IP limit even if the request has no usable email. Return a structured 400 from the shared serializer. Four API regressions verify the response. |
| SEC-02 | Medium | Status polls and CSRF-rejected writes advanced the idle timeout. An unattended open tab could keep a login active until its absolute expiry. | Only a successful authenticated write renews idle activity. Reads still validate session state on every API request. The regression covers a read, a rejected write, and a valid write. |
| AI-01 | Low | The shared citation helper accepted an empty normalized quote as a substring of any passage. The evaluator had additional evidence checks. | Require a nonempty verbatim quote in offered context, backed by a known chunk. Regression coverage also checks fabricated and unknown evidence. |
| DEP-01 | High priority | The initial PyPI scan flagged DRF 3.18.1 for CVE-2026-114136, CVE-2026-114137, and CVE-2026-114138. The maintainer groups the fixes under content negotiation, charset validation, and token proxy deletion. | Pinned DRF 3.18.3, which includes the security fixes introduced in 3.18.2 and the subsequent compatibility fix. The pinned runtime rescan reported zero advisories. Rebuild running application images to acquire the patched package. [DRF release notes](https://www.django-rest-framework.org/community/release-notes/#318x-series) |

## Controls and residual risks

| Area | Verified evidence and limitations |
| --- | --- |
| Authentication, authorization, and tokens | Runtime Argon2, verified email, tracked server-side sessions, recent reauthentication, role checks, and revocation were reviewed. Tests exercise rotation, expiry, privilege attempts and generic failed login. Reset, verification, and receipt secrets are hashed server-side. Production staff login remains disabled pending MFA and access controls. |
| Ownership and isolation | Candidate APIs select by owner or by a scoped parent. Backend tests exercise foreign resume, job, interview, voice, feedback, and learning records. Shared RAG publication is restricted to approved staff-managed material. A shared corpus still needs provenance and ongoing curation. |
| SQL injection | Reviewed custom SQL uses constant statements or bound parameters. ORM filters bind candidate input. Full-text terms come from a constrained tokenizer. The audit found no unsafe interpolation in these reviewed paths. |
| XSS and CSRF | React renders data as text and sanitizes external citation links. Django checks CSRF on session writes and public auth writes. Swagger and React use the token bootstrap. Production settings require secure cookies and explicit HTTPS origins. Verify the actual static frontend CSP and trusted proxy configuration before release. |
| Uploads and retention | PDF and DOCX parsing enforce size and structure limits. FFmpeg decoding pins supported formats, duration, timeouts and protocol access. Raw uploads are private PostgreSQL values. Native parser isolation remains incomplete. Audio and draft expiry is enforced before cleanup. Resume retention is user-driven. Current-data erasure does not establish deletion from backups or hosted processors. |
| Sensitive data, logs and secrets | Structured logs allowlist metadata. Targeted Git checks found no matches for the tested high-confidence token and key formats. Results do not cover backup copies, live process settings, or arbitrary credential formats. Provider transport and production proxy logs require separate review. |
| Rate limiting and resource consumption | Shared atomic Redis limits fail closed. Per-operation request sizes, retries, output schemas, worker leases, and graph budgets bound work. Body limits and traffic shaping at ingress still need operational evidence. Hosted AI requires aggregate quotas, approved spend caps, and alerting. |
| Direct and indirect prompt injection | Candidate and retrieved text are untrusted payload fields. Tests cover instruction-like text, schema failures, missing evidence and fabricated citations. Prompt and filter checks are layered mitigations with known language and semantic limits. |
| RAG authorization and agent tools | Retrieval reads current shared knowledge with topic and difficulty filters. Hosted embedding queries use selected catalog terms. LangGraph uses fixed nodes, typed inputs and bounded routing. The reviewed graph exposes no arbitrary shell, HTTP, or database execution tool. LangSmith tracing is disabled for graph invocation. |
| Dependencies and deployment | Python and npm advisory checks, Bandit, local Compose, and production-setting tests were run. Final image OS advisories, target TLS and ingress, firewall rules, secret injection, and the production backup workflow still require independent verification. [Results](TEST_REPORT.md) |

## Release blockers

- Verify the target HTTPS proxy, same-origin cookies and CSRF, upload and connection limits, service network controls, and exact image and OS dependency advisories.
- Complete upload parser isolation and prove backup restore with erasure replay. Approve audio, resume, and provider data retention terms.
- Extend the local transport and authenticated read checks with disposable-stack PostgreSQL, Redis and worker restart drills plus representative queued-write load. Keep administrative login gated until staff access controls are ready.
- Gate hosted and multilingual quality claims on independent evaluation and approved provider spend limits. [AI quality and evaluation limits](AI_EVALUATION_REPORT.md) · [Manual release checks](MANUAL_TEST_PLAN.md)

## Production follow-up

The production Compose drill verified HTTPS and session security, a network-disabled parser container, and signed private storage operations over local TLS. Recovery replay removed a synthetic account and its sessions from a restored database. Provider bucket permissions, journal immutability, the offsite backup timer and public ingress still require a staging rehearsal. [Release readiness](DEPLOYMENT.md#release-readiness-report)

Trivy reported six backend OS findings with published fixes. Base package upgrades removed those findings and cleared the frontend OS report. Critical and high findings without applicable vendor fixes remain in the backend scan and require review before a public release. FFmpeg processing is confined to the isolated parser and uses fixed audio formats, codecs and arguments. Debian still tracks an open FFmpeg advisory for the installed release line. [Debian FFmpeg advisory](https://security-tracker.debian.org/tracker/CVE-2026-135736)
