# CI and releases

The repository workflow runs Python 3.12 and 3.14 backend checks with PostgreSQL, pgvector, Redis, Celery and FFmpeg. Required frontend gates run install from the lockfile, ESLint, TypeScript, Vitest, a Vite production build and Chromium Playwright. Dependency gates audit the Python runtime and development pins and the npm graph. The production smoke builds both release targets and exercises a disposable production Compose project on loopback with synthetic configuration.

## Required controls when enabling GitHub workflows

Require the backend matrix, container smoke, frontend, dependency audit and production smoke jobs in protected-branch rules. Require a review for deployment and dependency changes. Protect the `release-artifacts` environment with a release approver. The checked-in files define jobs. Repository protection, permission and reviewer settings must be configured and verified in the actual project.

The manual **Publish reviewed images** workflow runs the same gates, then builds and exercises encrypted recovery against the exact images. Trivy attaches OS advisory reports and blocks publication on high or critical OS findings with vendor fixes available. Review high and critical findings still awaiting vendor fixes before approving deployment. The workflow records the digests it publishes to GHCR and has no access to the host or production credentials. Approve publication separately, use a private registry, and give the host read-only pull credentials. Record both digests, the commit, the migration plan, the backup object and operator approval before running the host release script.

## Safe rollback

- During a failed build, gate or backup, keep the active release. A failed migration stops the rollout before swapping application images. Inspect the migration state and fix forward if the database cannot serve the preceding release.
- If the new code fails with an additive compatible schema, select the previous immutable release file. Pull those digests and restart `api parser worker beat frontend` with Compose `up -d --no-deps --wait`. Verify login, a safe read and a worker probe. Keep one beat instance and wait for workers to drain during restart. Rollbacks with live candidate traffic require a compatible image that reads object references and journals erasures. If a compatible image is unavailable, keep the service offline while restoring or fixing forward.
- Never use an automatic down migration after the new code accepted writes. For damaged schema or data, recover to a new database with the isolated restore process. Reconcile writes and erasures after the backup timestamp before permitting traffic. [Recovery](BACKUP_AND_RECOVERY.md)

## Dependency maintenance

Dependabot proposes changes for Python, npm, Dockerfiles and Actions. Review transitive changes and upstream release notes. Regenerate exact application pins and lockfiles together. Rebuild and scan the actual image digests, including OS packages and FFmpeg, before release. Verify database-extension upgrades in a restore rehearsal. Handle urgent security fixes promptly with the same gates. Enabled workflows must not automatically merge updates or push images on normal source changes.
