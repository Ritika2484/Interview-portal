# Manual test plan

Use a disposable local or staging stack with synthetic candidate accounts, documents, recordings and answers. Confirm the database, mail sink, worker and mock provider point to the test environment before running the plan. Executed cases and upcoming checks are recorded separately in the test report. [Executed coverage](TEST_REPORT.md)

## Product journeys

| ID | Scenario | Expected result |
| --- | --- | --- |
| M01 | Register two local users in separate browser profiles. Verify one through Mailpit, try the link twice, reset the password and exercise logout-all. | Only verified accounts can sign in. Replayed or expired tokens fail generically. Reset and logout-all revoke prior sessions. |
| M02 | Upload valid PDF and DOCX fixtures, an empty file and a corrupt or scanned document. Review findings, save a job, compare skills and repeat a stale edit from a second tab. | Valid documents stay private and process asynchronously. Invalid input returns safe failures. Stale revisions are rejected. A missing quote or skill is distinguished from proof of weakness. |
| M03 | Run text, standard and adaptive interviews with synthetic role context. Start, submit, pause and resume. Cancel one run and finish another. | State and question budgets are respected. History preserves accepted answers. Candidate question payloads omit answer keys and hidden rubrics. |
| M04 | On desktop and mobile, deny and allow the microphone, then record, pause, play, upload, edit and confirm. Test with transcription off and with a local mock. | Consent precedes recording. Text fallback remains available. Repeated upload or confirmation preserves identity and one answer. Expired audio is inaccessible. |
| M05 | Ingest approved mock knowledge as authorized local staff, reindex, retire a version, and attempt the operation as a candidate. Ask an in-corpus and outside-corpus question. | Only staff can write knowledge. Sources show the approved version and quote. Missing evidence yields an abstention. |
| M06 | Compare scored and unscored reports. Create and refresh 7-, 14-, and 30-day plans, complete tasks, and open analytics with keyboard and screen reader. | Rubric criteria, matched cohorts, evidence and limitations are legible. Completed tasks stay complete. Score values are available in a table. |
| M07 | Delete a synthetic resume, erase one account's preparation data, and delete a second account. Attempt to open old resources and check status with the matching receipt. | Deleted resources disappear and sessions are revoked as designed. Receipts expose minimal status and require the receipt secret. |
| M08 | Complete sign-in and a practice turn at 320–390 px, tablet width, 200% zoom, with dark mode and reduced motion. | Controls stay visible, focused, labeled, and usable with the keyboard. Errors and progress are announced. |

## Failure, concurrency and security

| ID | Exercise in a disposable stack | Expected result |
| --- | --- | --- |
| R01 | Use a local mock to return a timeout, invalid structured output, unavailable embedding or bad transcript, then recover. | Retries are bounded. Text and committed results survive. Lexical retrieval and text fallback remain available. |
| R02 | Interrupt a browser connection during answer submission and audio upload. Resume and retry the same operation. | A draft or uploaded record remains available where appropriate. Each accepted answer or recording appears once. |
| R03 | Stop a disposable worker before delivery and during a claimed synthetic task, then restart it. | Durable pending records are processed. Expired leases recover and stale completions cannot overwrite the winner. |
| R04 | Interrupt a disposable PostgreSQL or Redis service separately and restore it. | Liveness stays available, readiness returns 503, Redis-backed auth denies requests on outage, and jobs recover without leaked secrets. |
| R05 | Use two tabs to submit, revise, pause or delete concurrently. Run a bounded mix of authenticated reads and mock job enqueues. | Ownership, locks, versions and duplicate controls hold. Record request and queue p50/p95, status counts, failure rate, and drain time. |
| R06 | Shorten idle and audio retention timers in a disposable stack. Keep a browser polling, then verify expiry and run purge. | Idle polling cannot renew access. Expired audio is denied before cleanup and stored bytes are removed after purge. |
| S01 | Use both synthetic identities to check owner-only routes and audio, with missing or invalid CSRF on representative writes. Exercise the normal login retry limit, inspecting headers and logs. | Cross-user reads and writes are denied. CSRF failures are enforced. Throttling and response logging expose no auth secrets. |
| S02 | Use apostrophes, angle brackets and multiline strings in synthetic names, job descriptions, answers and knowledge titles. Inspect them on their corresponding pages and verify that retrieval stays within the intended topic and scope. | Values are displayed as text. Queries return authorized rows. Invalid link schemes are rendered without a clickable URL. |

## Release checklist

1. Verify trusted proxy and same-origin HTTPS behavior, Secure and HttpOnly session cookies, CSP, CORS, forwarded headers, upload limits, and network isolation. Scan the exact deployable images and OS packages.
2. Validate parser isolation, encryption and retention policy, deletion from current storage, a backup restore with erasure replay, and processor-side data handling. Keep admin login gated until staff access controls and MFA pass.
3. Run authenticated load and restart drills. Freeze an independent AI benchmark and set hard spending limits before any optional hosted evaluation.

For each run, record commit, environment, date, test ID, actual result and evidence path. Keep candidate data, tokens and provider secrets out of screenshots and logs.
