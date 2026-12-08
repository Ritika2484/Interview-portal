# Protecting the main branch

Use the **Platform CI** check named **`ci-gate`** as the required check on `main`. This check waits on all 18 job IDs and succeeds only after every one reports success. The backend matrix expands into two check runs. Failure, an unexpected skip, and cancellation of a prerequisite each prevent the gate from passing. Cancelling an entire run can cancel the gate itself, which also blocks that run from satisfying the ruleset.

## Activate the ruleset

A repository maintainer can apply these settings after the workflow is published and a pull request targeting `main` has run:

1. Open the repository **Settings → Rules → Rulesets**. Select **New ruleset → New branch ruleset**.
2. Name it **Protect main** and set **Enforcement status** to **Active**. Leave the bypass list empty.
3. Under **Target branches**, include the branch pattern `main`.
4. Enable **Require a pull request before merging**. Use one approving review when a second maintainer can review changes. Also enable **Block force pushes** and **Restrict deletions**.
5. Enable **Require status checks to pass**. Add **`ci-gate`** from the **Platform CI** pull request run and choose **GitHub Actions** as the expected source if offered. Enable **Require branches to be up to date before merging**.
6. Save the ruleset. Open a pull request against `main` and confirm GitHub waits for this check on the newest commit. Use the pull request check when selecting the name. The release workflow has its own job path.

GitHub lists recently run checks in the selector. If the check is missing, allow the first pull request workflow to run and verify the job name in its **Checks** tab. The pull request workflow has no path filters, so a docs-only PR also creates the check. GitHub's UI may show the workflow or event next to the job's name. [Creating branch rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/creating-rulesets-for-a-repository) · [Required check troubleshooting](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/collaborating-on-repositories-with-code-quality-features/troubleshooting-required-status-checks)

## Check names

The branch ruleset requires `ci-gate` only. These are the individual job names shown under **Platform CI**:

- `backend-tests (3.12)`
- `backend-tests (3.14)`
- `backend-lint`
- `migration-check`
- `authentication-tests`
- `rag-tests`
- `ai-agent-tests`
- `ai-response-validation`
- `frontend-lint`
- `frontend-typecheck`
- `frontend-tests`
- `frontend-build`
- `python-dependency-audit`
- `javascript-dependency-audit`
- `secret-scan`
- `security-static`
- `workflow-lint`
- `container-smoke`
- `docker-build`
- `ci-gate`

Keep `ci-gate` unique across ordinary pull request workflows. Leave merge queue off for this configuration. A future queue needs a `merge_group` trigger so queue commits also get the required check.

For the separate **Publish reviewed images** workflow, configure the `release-artifacts` environment with maintainer review and a deployment branch restriction to `main`, if supported by the repository plan. This is separate from the merge ruleset. [CI and releases](CI-CD.md)
