# Phase 4 text mock interviews

Use the Phase 6 feedback endpoints after finishing a session to see rubric scores, supporting excerpts, practice suggestions and recurring themes. [Feedback workflow](FEEDBACK.md)

Verified candidates can practice technical, behavioral, HR, resume-based, project-based, and system design interviews at beginner, intermediate, or advanced difficulty. Django manages the session and Celery generates or assesses one turn at a time. Local questions and coaching work without provider credentials.

## Start the API and worker

Run from the repository root in PowerShell with Docker Desktop running in Linux container mode.

```powershell
Set-Location C:\interview-plat
docker compose up --build --wait --wait-timeout 240 api worker
```

Compose applies migrations and starts the scheduler. Open [Swagger on port 8001](http://127.0.0.1:8001/api/v1/docs/) or substitute your `API_PORT`. Sign in through Swagger and leave **Authorize** blank. The browser handles the session cookie and CSRF. [Registration and login instructions](AUTHENTICATION.md#manual-testing-in-swagger-ui)

For hosted generation and assessment, configure `ANALYSIS_PROVIDER`, `ANALYSIS_MODEL`, and the corresponding key as described in the [provider setup](RESUME_JOB_ANALYSIS.md#run-and-configure). Set `allow_external_ai: true` at creation to consent to sending selected context and answer text. Missing hosted configuration returns `503 AI_NOT_CONFIGURED`. Local mode is the default.

For technical and system design interviews, Phase 5 supports an optional `knowledge_topic` and filters reviewed sources by topic and difficulty. Terminal history includes question provenance, technical assessment citations, and learning resources. Technical scoring abstains when the worker cannot verify a source quote. [Corpus setup and a grounded interview example](RAG.md)

## Complete sample workflow

1. For personalization, upload and analyze a resume and create a job description. Open the completed resume and save an approved set of findings using its review endpoint. Include a `projects` finding if you plan to select `project_based`. Note both resource IDs. Technical, behavioral, HR, and system design also support role-only practice. [Upload, review and job description examples](RESUME_JOB_ANALYSIS.md#api-examples)
2. In Swagger, execute `POST /api/v1/interviews/` with the body below. Replace the sample UUIDs with your completed source IDs, or omit both ID fields for role-only technical practice. Expect **201** and `status: created`. Save the returned session `id`.

   ```json
   {
     "job_role": "Backend Engineer",
     "interview_type": "technical",
     "difficulty": "intermediate",
     "duration_minutes": 10,
     "question_count": 2,
     "resume_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
     "job_description_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
     "allow_external_ai": false,
     "token_budget": 24000
   }
   ```

3. Execute `POST /api/v1/interviews/{id}/start/` with `{}`. Expect **202**. Poll `GET /api/v1/interviews/{id}/` every few seconds until it returns `processing: false` and a `current_question`. Copy the question ID.
4. To test the clock, call `POST /api/v1/interviews/{id}/pause/` with `{}`. Expect `paused` and no current question in the detail response. Check that `remaining_seconds` stays fixed. Call `POST /api/v1/interviews/{id}/resume/` with `{}`. The same unanswered question becomes available again.
5. Execute `POST /api/v1/interviews/{id}/questions/{question_id}/answers/` with the body below. Expect **202** and the saved answer ID. Sending the same text again returns **200** with that ID. Sending a different answer for the same question returns **409**.

   ```json
   {"text": "I would add a regression test."}
   ```

6. Poll session detail until the next `current_question` appears. Short answers can trigger a follow-up, identified by `follow_up_to`. A follow-up uses one of the question slots. Answer the second question, then poll until `status: completed`.
7. Execute `GET /api/v1/interviews/{id}/history/` for the questions, answers, and preliminary coaching. Execute `GET /api/v1/interviews/{id}/summary/` for the completion reason, counts, and average hosted score when available. A local session has `average_ai_score: null`. List sessions with `GET /api/v1/interviews/`.

## API behavior

| Operation | Result |
| --- | --- |
| `POST /api/v1/interviews/` | Create an immutable configuration and session. Types are `technical`, `behavioral`, `hr`, `resume_based`, `project_based`, and `system_design`. Difficulties are `beginner`, `intermediate`, and `advanced`. |
| `GET /api/v1/interviews/{id}/` | Return status, time remaining, processing status, and at most one current unanswered question. |
| `POST …/{id}/start/` | Transition `created` to `in_progress` and queue generation. |
| `POST …/{id}/pause/` | Transition `in_progress` to `paused` and freeze the clock. |
| `POST …/{id}/resume/` | Transition `paused` to `in_progress` and restore the remaining time. |
| `POST …/{id}/cancel/` | End a created, running, or paused session as `cancelled` and keep its history. |
| `POST …/{id}/questions/{question_id}/answers/` | Accept one immutable text answer for the active question. A replay with the same validated text returns the saved answer. |
| `GET …/{id}/history/` | Return question and answer history. Preliminary assessments are visible after the session ends. |
| `GET …/{id}/summary/` | Return a summary for completed, cancelled or failed sessions. Active sessions return **409**. |
| `DELETE …/{id}/` | Permanently erase the interview and its history. |

Foreign resources return **404**. Invalid transitions, late answers, and answers for inactive questions return **409**. Pausing prevents new answers and new work claims. An already claimed operation may finish while paused, and its result will be available when you resume. If it assesses the final answer, the session completes. Time includes worker wait while running. On time expiry, saved answers remain in history, and their assessments may be absent. Two interrupted claims on the same operation end the session as `failed`. Provider errors normally result in local fallback instead.

## Storage, limits and assessment

The six models store the session, configuration, execution state, questions, one answer per question, and terminal summary. The configuration snapshots a bounded selection of reviewed resume and completed job findings. Changing the source leaves existing interviews based on the selected revision. Deleting either source erases its linked interviews to remove the snapshots. Account and personal-data deletion also erase interview history.

Each session supports **1–20 questions**, **1–60 active minutes**, and a hosted reservation budget of **0–48,000 tokens**. The default budget is 24,000. The worker reserves a conservative allowance for input, schema, and up to 512 output tokens for question generation or 1,500 for rubric evaluation. Reservations count for unsuccessful or interrupted calls. An unused, reserved evaluation retry is released when the turn commits. The engine switches to local questions and coaching when the remaining budget cannot cover the next call. The question and time limits still apply. Provider usage records are separate from reservation estimates. Free text can include personal information after filtering, so use synthetic material when testing a hosted provider.

Answers commit before workers assess them. Database locks, uniqueness constraints and worker claims prevent duplicate advancement. The engine checks hosted questions for near-duplicates and uses a local question if needed. Assessment output is preliminary practice feedback. Local coaching uses observable answer detail and assigns no score. Question APIs expose the prompt and turn metadata. Private prompts and scoring instructions stay server-side.

Run the focused tests from PowerShell:

```powershell
docker compose --profile test run --build --rm test python -m pytest backend/tests/test_interviews.py -v
```
