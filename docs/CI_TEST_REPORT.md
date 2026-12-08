# CI verification report

Verification date **8 December 2026**. Checks ran on the local Windows workstation and disposable Linux containers. GitHub-hosted execution and repository ruleset enforcement still need the first pull request run.

| Check | Executed result |
| --- | --- |
| Django / Pytest on Python 3.12.16 | **232 passed** with no skips. Line coverage was **89.98%**. The test container included Node and FFmpeg and ran the worker against isolated PostgreSQL and Redis services. |
| Django / Pytest on Python 3.14.10 | **231 passed**, one Swagger JavaScript skip in the development test image. That test **passed separately** with host Node. Line coverage was **89.93%**. The suite included real PostgreSQL, pgvector, Redis, Celery and FFmpeg. |
| Focused suites | Collected **72 authentication**, **19 RAG**, **21 agent**, and **34 AI response** cases from the exact workflow selectors. These cases ran within the full backend suite. The bundled retrieval benchmark reached Recall@3 and citation correctness of **1.00** on its fixture queries. |
| Django schema and migrations | System checks, clean database migration, migration drift check and strict OpenAPI validation passed. |
| Frontend | Lockfile install, ESLint, TypeScript and Vite build passed. **5 Vitest** and **10 Playwright** cases passed. The browser run included a real local Django/Mailpit candidate journey. |
| Recorder | **7 Node tests passed**, including permission denial, local recovery and upload retry. |
| Workflow wiring | actionlint passed for both workflows. The gate's dependency list covered every mandatory job. The gate accepted the all-success fixture and rejected **55** fixtures covering each prerequisite's failure, skip and cancellation, plus empty results. |
| Python dependency audit | **114** pinned distributions audited across the runtime and development files. **Zero advisories reported**. |
| npm audit | **Zero advisories reported** after the lockfile update. |
| Gitleaks | **No leaks detected** in the reachable history and the scanned changes. Findings were configured for full redaction. |
| Bandit | **Zero medium or high findings** after updating the readiness probe. **47 low-severity observations** are recorded in the local scanner report. |
| Production images | Rebuilt both images with the final dependency and probe changes. Production smoke passed HTTPS, authenticated sessions, CSRF, Celery, isolated PDF/audio parsing, and PostgreSQL dump and restore. |

## Findings fixed during verification

- The first npm audit flagged React Router and minimatch. Updated `react-router-dom` and the resolved `react-router` to `7.18.7`, and minimatch to `11.0.11`. The final lockfile passed the audit and frontend regression tests. [React Router advisory](https://github.com/advisories/GHSA-2rq8-3rm6-2w8f) · [React Router advisory](https://github.com/advisories/GHSA-qhgm-jj2j-75wj) · [minimatch advisory](https://github.com/advisories/GHSA-3924-r96c-gp9w)
- Bandit flagged the readiness probe's generic URL opener. The probe now makes a fixed localhost HTTP request and requires the same readiness payload with HTTP 200. The production smoke verified the probe after the change.

JUnit, coverage, scanner and production smoke outputs are under the ignored `reports/` directory. The first Python 3.12 test image build encountered a Debian mirror DNS error. The retry reused the local FFmpeg layer and completed the full suite.

The CI smoke used synthetic records and local services. Hosted model quality, production cloud integrations, container OS advisories and branch ruleset enforcement have separate verification gates. [CI commands](CI-CD.md#run-checks-locally) · [Branch ruleset](BRANCH_PROTECTION.md)
