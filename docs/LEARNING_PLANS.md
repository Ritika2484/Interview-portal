# Phase 9 personalized learning plans

Create a 7-, 14-, or 30-day study plan based on a target role, completed job analysis, reviewed resume findings, and comparable interview evidence. The planner schedules one task per day. It tracks task completion separately from interviewed skill performance.

## Run locally

```powershell
Set-Location C:\interview-plat
docker compose up --build --wait --wait-timeout 300 api worker
docker compose exec -T api python manage.py seed_knowledge
```

The learning migration seeds 12 topics and 23 skills. The separate knowledge seed enables curated resources and practice questions. Plans still work before the knowledge sources are ready. Sign in as a verified candidate in Swagger. [Local Swagger](http://127.0.0.1:8001/api/v1/docs/) · [Authentication and verification](AUTHENTICATION.md#manual-testing-in-swagger-ui)

## API contract

All endpoints require the existing verified session. Writes use CSRF. Private responses use `Cache-Control: no-store`. Foreign plans, tasks and selected analysis IDs return **404**.

| Endpoint | Behavior |
| --- | --- |
| `GET /api/v1/learning/taxonomy/` | Shared topics, skills and prerequisite keys. |
| `GET /api/v1/learning/progress/` | Current per-topic and per-skill evidence, comparable cohort, session counts, observations, scores and assessment state. |
| `POST /api/v1/learning/plans/` | Create a roadmap. Repeating the same request on the same local start date returns the current plan with **200**. A new plan returns **201** and archives the previous one. |
| `GET /api/v1/learning/plans/` | Cursor-paginated active and archived plans. |
| `GET /api/v1/learning/plans/{id}/` | Dates, revision, refresh state, coaching state and completed task count. |
| `GET /api/v1/learning/plans/{id}/tasks/` | Daily schedule, with optional `?day=1`. |
| `PATCH /api/v1/learning/plans/{id}/tasks/{task_id}/` | Set `{"completed":true}` or `{"completed":false}`. Repeating the same action preserves its timestamp. Archived tasks are read-only. |
| `GET /api/v1/learning/plans/{id}/recommendations/` | Ranked skills, explanations, point breakdown, evidence IDs, practice prompts, approved references and optional coaching. |
| `POST /api/v1/learning/plans/{id}/refresh/` | Recompute the active plan from current evidence. Submit `{}`. |

Example plan creation body. Pass an owned, completed job description or approved resume ID when you want a specific source.

```json
{
  "duration_days": 14,
  "target_role": "Python Backend Engineer",
  "allow_external_ai": false
}
```

When an input ID is omitted, the latest eligible owned document is selected. An explicit `null` excludes that input. Without a supplied target role, the planner checks the profile, then a selected job title, then uses general software practice. Dates use the profile timezone captured at creation, with UTC if no profile exists.

## Evidence and priority

The taxonomy maps technical skills to shared knowledge topics and includes behavioral, role-focused, and project skills. A question is attributed to one catalog skill. Technical observations require a recognizable skill in the question, a scored evaluation, a factual rubric dimension, and a current source citation for the topic. Behavioral, HR and project observations use the corresponding rubric dimension and describe only what was assessed. Follow-ups, partial or unscored evaluations, and sessions that did not complete contribute no samples.

The engine averages eligible observations within an interview so multiple questions cannot count as multiple sessions. It uses the most recent cohort with the same rubric, rubric version and difficulty, with up to five comparable sessions. Other-cohort sessions are shown separately. An observation links the interview, evaluation IDs and any factual knowledge chunks.

| State | Rule for the comparable window |
| --- | --- |
| `insufficient_data` | Fewer than two assessed sessions. A single low score still appears as a sample. |
| `mixed` | At least one score below 50 and one score at least 75. |
| `demonstrated_weakness` | At least two scores below 50 with no conflicting strong result. |
| `strength` | At least two scores of 75 or higher with no conflicting weak result. |
| `developing` | At least two samples, with no stronger classification above. |

Each recommendation shows its priority factors. A mapped required skill adds **60**, a preferred-only skill adds **30**, a role signal adds **24**, and a reviewed resume claim with supporting text adds **6**. The assessment factor adds **36** for repeated weakness, **18** for mixed results, **14** for developing performance, **6** for insufficient data, and **0** for strength. Missing resume evidence adds no points and carries no performance judgment. Skill order and key break ties.

The planner uses the highest-ranked focus skills and their prerequisites. A prerequisite can be covered by earlier practice in the plan or established as a strength by assessment. For demonstrated weaknesses, review windows open 1, 3, 7 and 14 days after initial practice. If review windows overlap, the higher-priority skill takes the earlier available slot. Completing a study task records practice, and subsequent interview evidence updates skill performance.

## Sample plans

Consider a Python backend role requiring generators, with two comparable interviews showing a gap on generators and a prerequisite in Python fundamentals. This example assumes a single weak skill and an uncompleted prerequisite. The API returns the exact plan for your evidence.

| Day | 7-day plan | 14-day plan | 30-day plan |
| ---: | --- | --- | --- |
| 1 | Practice iteration as a prerequisite | Same prerequisite | Same prerequisite |
| 2 | Explain and test generator exhaustion | Same focus practice | Same focus practice |
| 3 | Recall generator behavior without notes | First spaced review | First spaced review |
| 4 | Practice the next role-relevant prerequisite | Continue the role sequence | Continue the role sequence |
| 5 | Retry the generator question | Second spaced review | Second spaced review |
| 6–7 | Apply the next topic in a small example | Continue daily study | Continue daily study |
| 8–14 | — | Continue daily study, with a generator review from day 9 | Continue daily study, with a generator review from day 9 |
| 15–30 | — | — | Continue daily study, with a generator review from day 16 |

A candidate with no comparable assessments receives assessment tasks, such as trying a practice question unaided and recording what they could explain. Their plan contains no demonstrated weakness.

## Updates, coaching, and deletion

Completing a subsequent interview marks the active plan for refresh. Celery checks for pending work every 10 seconds. A changed revision preserves past tasks and completed tasks, and replaces today's and future incomplete tasks. Identical evidence keeps the same revision and task IDs. A task ID replaced by a refresh returns **404**. Past or archived work remains available for review.

Practice questions and reading links come from current approved knowledge chunks. Local question text fills a catalog gap. The API suppresses retired references and downgrades a recommendation when its factual evidence is no longer current. An active plan is then queued for refresh.

Set `allow_external_ai: true` to opt in to extra study prose using the existing configured provider. The attempt sends up to three catalog skill labels, assessment state and role-signal categories. No raw resume text, job description, role text, answer text or private IDs are sent. Validated coaching may add an explanation and a study activity. Priority, evidence, dates and links remain deterministic. There are at most four hosted attempts per plan across revisions. Provider failures retain the local plan. [Provider setup](RESUME_JOB_ANALYSIS.md#run-and-configure)

Deleting an interview invalidates its derived recommendation evidence and progress. Deleting a plan's selected resume or job description removes the dependent plan. Personal-data and account deletion remove learning plans and progress. The evidence records contain references and derived scores with the same ownership rules as the platform's other private learning data.

## Verify

```powershell
docker compose --profile test run --build --rm test python -m pytest -q backend/tests/test_learning.py
```

Create a seven-day plan from an account with no history. Check that progress is insufficient, read day one, and mark it complete. Repeat the completion to verify idempotency. Complete another interview and poll the plan until `needs_refresh` clears. A new revision appears when eligible evidence changes. An unscored local session leaves assessment counts unchanged. Check that a second account cannot open the first candidate's plan or modify a task.
