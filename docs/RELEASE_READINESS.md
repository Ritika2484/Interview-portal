# Release readiness

Verification date **December 7, 2026**. The tests ran on Windows with Chrome and Docker Desktop using a separate local Compose project, PostgreSQL with pgvector, Redis, Celery, and Mailpit. Production smoke used freshly built local images and disposable services. User-facing workflows used synthetic data.

**Portfolio demo** — Verified locally with the bundled synthetic dataset and screenshots.

**Public release** — Pending staging and exact-image security review. Hosted AI quality and invoice verification remain separate gates.

## Final verification

| Area | Result |
| --- | --- |
| Backend | **231 passed, 1 skipped**, rounded **90%** line coverage for measured modules. The Linux image lacked Node for the Swagger interceptor test. The skipped case passed separately on Windows. The Linux run exercised FFmpeg and a real Celery worker round trip. |
| Django and repository | Compose configuration, Django checks, migration drift, strict OpenAPI validation, Python dependency consistency, Ruff lint and format, and Git whitespace checks passed. |
| Frontend | ESLint, TypeScript, Vite production build, **5 Vitest tests**, **7 Node recorder tests**, and **10 Chrome Playwright scenarios** passed. The browser run included real Django and Mailpit registration, verification, practice, learning, and account erasure. The other nine scenarios use API fixtures. |
| Portfolio demo | Uploaded and reviewed the bundled DOCX, analyzed the supplied job description, verified 75% weighted skill coverage, finished a one-question standard session with generator reading, verified the three-question adaptive report through the owner API, and completed a task in a seven-day plan. |
| Offline retrieval | Seeded 18 sources. Across 22 relevant queries and four outside-corpus queries, Recall@1/3/5 was **95.45% / 100% / 100%**, MRR was **1.00** at all three cutoffs, and **4/4** outside-corpus cases had no hits. At K=3, **40/40** returned citations passed provenance checks. |
| Offline evaluation | Each mode ran **25 cases × 3** with zero failures. The fixture produced **69** aggregate scores and **60/60** verified citations. Local mode produced zero aggregate scores. The fixture derives its outputs from draft labels and exercises the evaluation pipeline. |
| Orchestration comparison | Both modes completed **3/3** local sessions with zero exact duplicates. Median recognized topics were **1** standard and **3** LangGraph. Median wall times were **453.04 ms** and **518.01 ms**. Both hosted transport fixtures recorded seven mock attempts and USD 0.00108 estimated per session. |
| Production smoke | Rebuilt both local images. Certificate-verified HTTPS, SPA routing, session and CSRF checks, Celery, PostgreSQL dump and restore, and isolated PDF/audio parsing passed. |
| Secret and cleanup review | Targeted checks of the working tree and 445 reachable Git blobs found zero matches for seven common private-key and provider-token patterns. No live environment file was tracked. The ignore rules and repository hook now cover deploy environment files. Removed the empty analytics app registration and unused model placeholders. |

[Existing test report and historical runs](TEST_REPORT.md) · [AI methods and limits](AI_EVALUATION_REPORT.md) · [Demo steps and fixtures](DEMO.md)

To repeat verification, use the [test commands](../README.md#testing), the [offline benchmark commands](DEMO.md#reproduce-the-offline-measurements), and the [production smoke procedure](DEPLOYMENT.md#local-verification). Local JUnit and Playwright results are in the ignored `reports/` directory.

## Gates before public use

1. Run the hosted CI and image review for the selected commit and exact release digests. Review backend OS advisories for the parser and runtime. The earlier image audit reported unresolved high and critical package findings. [Deployment gate and earlier findings](DEPLOYMENT.md#release-readiness-report)
2. On the approved staging host, verify public ingress and certificates, mail delivery, bucket permissions and journal immutability, expiry and deletion, the backup timer, and restore with real offsite storage. Verify alerts reach the operator. [Deployment and recovery](DEPLOYMENT.md) · [Backup procedure](BACKUP_AND_RECOVERY.md)
3. Complete staff MFA and access controls before enabling production staff login. Establish retention and region policies and test representative queued workloads. [Security audit](SECURITY_AUDIT.md)
4. Before enabling hosted processing, approve provider terms and enforce provider-side spend caps. Validate factual grading, citation entailment, abstention, model latency, and speech quality on independently reviewed synthetic or consented material. [Evaluation gate](AI_EVALUATION_REPORT.md#evaluation-gate-for-release)

The current evidence supports a repeatable local portfolio demonstration. Production traffic, billed hosted-AI spend, and independent grading accuracy remain unmeasured.
