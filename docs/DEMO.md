# Reproduce the portfolio demo

The fixture represents Jordan Vale, a fictional candidate applying to a fictional community library. It uses the project's default offline AI settings and the bundled shared technical corpus.

| Fixture | Use |
| --- | --- |
| [Synthetic résumé](../demo/resume.docx) | Upload as a DOCX. It contains Python, Django, and SQL evidence. |
| [Synthetic job description](../demo/job-description.txt) | Paste into the job analysis page. Python, Django, and SQL are required. Redis and Kubernetes are preferred. |
| [Sample answers](../demo/answers.md) | Choose the response that fits the question shown. |
| [Bundled technical corpus](../backend/apps/knowledge/corpus/seed.json) | Seed the reviewed shared sources used for retrieval and learning. |

## Setup

1. Start the API, worker, and frontend with the [local installation commands](../README.md#installation). Use the defaults `ANALYSIS_PROVIDER=local`, `RAG_EMBEDDING_PROVIDER=local`, `VOICE_STT_PROVIDER=disabled`, and `VOICE_TTS_PROVIDER=browser`. Leave the hosted AI options unchecked throughout.
2. From the repository root, run `docker compose exec -T api python manage.py seed_knowledge --sync`. On the first run with a fresh database, it accepts 18 new sources. Repeating the command keeps the existing source records.
3. In [Interview Studio](http://localhost:5173), register as **Jordan Vale** with a unique `@example.invalid` address and a password you generate for the demo. Open the message in [Mailpit](http://127.0.0.1:8025), follow the verification link, select **Verify your email**, then sign in. For onboarding, enter **Backend Engineer** and use **Beginner**.
4. Open **Resumes**, upload `demo/resume.docx`, and label it **Jordan Vale demo**. When analysis completes, review the findings and select **Save reviewed findings**.
5. Open **Job descriptions**, paste the contents of `demo/job-description.txt`, and select **Analyze job description**. Wait for completion. In **Skill gaps**, select those two records and choose **Compare skills**. Look for Python, Django, and SQL evidence and for Redis and Kubernetes listed without résumé evidence. The weighted coverage is 75% because each of the three required skills counts twice and each of the two preferred skills counts once.

## Practice and review

1. Choose **Start interview**. Set **Backend Engineer**, **Technical**, **Beginner**, **Python**, **10 minutes**, **1 question**, **Text**, and **Standard interview**. Select the reviewed résumé and completed job description. Create and start the interview.
2. Wait for the question and submit the matching answer from the fixture. Select **View feedback** after completion. Review the saved answer, the qualitative feedback, and its Python reading recommendation. The local assessment leaves the aggregate score unset.
3. For the adaptive comparison, create another **Technical**, **Beginner**, **Text** session with the same source records. Select **Automatically select** for the knowledge topic, **3 questions**, and **Adaptive topic planning**. Start the interview. Copy the session UUID from the room URL. Open `http://localhost:5173/api/v1/interviews/{id}/` on the same signed-in origin, replacing `{id}` with the UUID, and inspect `current_question.planned_topic` while a question is active. Submit answers that match the actual questions. After completion, open `http://localhost:5173/api/v1/interviews/{id}/orchestration/` and refresh until `report_status` is `ready`. The report includes topic coverage and practice suggestions.
4. Open **Learning roadmap** and create a **7 days** plan for **Backend Engineer**. Open the plan and complete a task. Check the progress update.
5. For a voice preview, select **Voice** when creating another session. Use **Play question** if your operating system supplies a supported voice. With transcription disabled, the room offers text entry. For a separate configured speech demo, use the [voice guide](VOICE_INTERVIEWS.md).

For another run, reuse the completed synthetic records or register a new demo address. To remove a demo account, use **Settings & privacy → Delete account** and verify completion on the deletion status page.

## Five-minute presentation script

Prestage the verified account, two completed documents, the comparison, one completed standard interview, one completed adaptive interview, and a seven-day plan. Open the needed screens in separate tabs. Keep a second, new interview ready if you want to submit one answer live.

| Time | Show | Narration |
| --- | --- | --- |
| 0:00–0:40 | Candidate dashboard and skill comparison | “Interview Studio helps software engineering candidates prepare for a specific job. This fictional candidate can see the role's requirements beside the actual résumé evidence, then decide what to practice.” |
| 0:40–1:35 | Résumé review and evidence excerpts | “The upload is processed in the background. The candidate reviews the extracted findings before interview personalization uses them. For this role, Python, Django, and SQL have evidence. Redis and Kubernetes have no résumé evidence.” |
| 1:35–2:35 | Active interview and saved feedback | “Django owns the timer and stores the answer before Celery evaluates it. Technical practice retrieves from versioned approved sources. Here the offline evaluator shows qualitative feedback and curated reading, and leaves scoring unset.” |
| 2:35–3:35 | Adaptive report JSON and architecture diagram | “LangGraph plans topic slots and routes bounded follow-ups. PostgreSQL checkpoints keep progress recoverable. In a small Linux test, coverage was three recognized topics versus one, with higher median local processing time. This was a synthetic coverage result.” |
| 3:35–4:25 | Seven-day plan and progress | “The plan schedules practice, prerequisites, and review. I can complete a task and see progress. The planner distinguishes assessment evidence from preparation signals.” |
| 4:25–5:00 | Evaluation table and release readiness | “The bundled retrieval benchmark achieved 100% Recall@3 across 22 synthetic relevant queries and verified 40 citations. This measures corpus retrieval and quote provenance. Independent grading validation and public staging are separate release gates.” |

[Evaluation report](AI_EVALUATION_REPORT.md) · [Portfolio discussion notes](PORTFOLIO.md)

## Reproduce the offline measurements

Run from the repository root against the seeded local stack.

```powershell
foreach ($k in 1, 3, 5) {
    docker compose exec -T api python manage.py evaluate_knowledge --k $k
}
docker compose exec -T api python manage.py evaluate_feedback --provider fixture --runs 3
docker compose exec -T api python manage.py evaluate_feedback --provider local --runs 3
docker compose --profile test run --rm test python -m pytest -qs backend/tests/test_orchestration.py -k 'comparison'
```

Record corpus size, configuration, case counts, and platform with the output. Wall time varies across hosts and runs. Use a fresh or previously demo-only database for a comparable retrieval run, since additional current sources change the candidate retrieval pool. [Benchmark limitations](AI_EVALUATION_REPORT.md)
