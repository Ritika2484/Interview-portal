# Phase 6 answer evaluation and feedback

Feedback evaluates a candidate's written practice answer. Each dimension uses a 0–4 rubric and has its own answer evidence. Technical and system-design factual dimensions also require support from the shared knowledge corpus. The owner sees feedback once the session ends.

## Run and verify

```powershell
Set-Location C:\interview-plat
docker compose up --build --wait --wait-timeout 240 api worker
docker compose exec -T api python manage.py seed_knowledge
```

The seed step is idempotent. Let the worker finish indexing before trying a technical interview. Verify the corpus with `docker compose exec -T api python manage.py manage_knowledge list`.

1. Sign in as a verified candidate in Swagger. Create an interview using `POST /api/v1/interviews/` with the body below. Save its `id`. [Local Swagger](http://127.0.0.1:8001/api/v1/docs/) · [Authentication and CSRF](AUTHENTICATION.md#manual-testing-in-swagger-ui)
2. Call `POST /api/v1/interviews/{id}/start/` with `{}`. Poll session detail until `current_question` is present. Save the question ID.
3. Call `POST /api/v1/interviews/{id}/questions/{question_id}/answers/` with `{"text":"A generator resumes its frame on the next iteration. I would test exhaustion by consuming it and checking the next call."}`. The answer is saved before evaluation runs. Poll session detail until `status` is `completed`.
4. Call the two feedback APIs below. In local mode expect an `unscored` result, a null aggregate, and coaching. Relevant curated reading is available when retrieval finds it. To try hosted scoring, configure the existing OpenAI or Gemini provider and create a new session with `allow_external_ai: true`. [Provider configuration](RESUME_JOB_ANALYSIS.md#run-and-configure)

```json
{
  "job_role": "Python Backend Engineer",
  "interview_type": "technical",
  "knowledge_topic": "python",
  "difficulty": "beginner",
  "duration_minutes": 10,
  "question_count": 1,
  "allow_external_ai": false
}
```

## Feedback APIs

| Endpoint | Response |
| --- | --- |
| `GET /api/v1/interviews/{id}/questions/{question_id}/feedback/` | Evaluation status, nullable aggregate, rubric and prompt versions, model identifier, retrieved sources, and structured answer feedback |
| `GET /api/v1/interviews/{id}/feedback/` | Total, evaluated and scored answers, same-version average, repeated knowledge gaps and strengths, and coverage limitations |

Both endpoints require a verified owner session and send `Cache-Control: no-store`. An active interview returns **409**. Another user's session or a question outside the specified session returns **404**. A terminal answer without a Phase 6 evaluation returns **404 NO_FEEDBACK**. Interview history still exposes previously stored assessments and uses whole-number scores. The feedback APIs return the full rubric precision.

Per-answer feedback includes dimension scores and exact answer excerpts with Unicode character offsets using half-open intervals. The result includes verified correct, missing and incorrect technical concepts, practical suggestions, a track-specific example template with an optional cited fact, relevant follow-up questions, learning resources, and evaluation limitations. Templates use placeholders for personal experiences. The server constructs the user-facing prose from the rubric and shows checked knowledge quotes separately. Session feedback treats a concept or rubric dimension as recurring when at least two distinct answers show it. Scores of 0–2 indicate a practice area and scores of 3–4 contribute a strength. Retired or deleted sources are flagged and their quotes and resource recommendations are withheld.

## Rubrics and scoring

| Interview type | Dimensions and default weights |
| --- | --- |
| Technical | Correctness 35, relevance 20, completeness 15, clarity 15, practical understanding 15 |
| Behavioral | Relevance 20, Situation–Task–Action–Result 35, specificity 25, outcome explanation 20 |
| HR | Relevance 20, role alignment 30, support for stated preferences 35, clarity 15 |
| Project-based | Relevance 20, individual contribution 25, decisions and trade-offs 25, validation 15, clarity 15 |
| System design | Requirements 15, feasibility 30, trade-offs 20, scale and reliability 20, clarity 15 |

Resume-based interviews use the project rubric. Each dimension uses the anchors included in the feedback response. Set `FEEDBACK_RUBRIC_WEIGHTS` in `.env` to override selected positive integer weights from 1 to 100, then recreate the API and worker. The configuration rejects unknown rubrics, dimensions, or invalid weights.

```dotenv
FEEDBACK_RUBRIC_WEIGHTS='{"technical":{"correctness":45,"relevance":15}}'
```

Weights are relative. Django computes the 0–100 aggregate using `25 × sum(weight × score) / sum(weight)` and rounds to two decimal places. The model never supplies the aggregate. A missing dimension or materially minimized answer leaves the aggregate null, and assessed dimensions can still appear as partial feedback. Local mode and insufficient evidence can produce `unscored`; provider failures and rejected results are `unavailable` when no dimension can be released.

Rubrics are snapshotted at session creation. The rubric version hashes its definition and weights. The answer evaluation stores the full definition, prompt version, requested provider/model ID, validated result, retrieval provenance and excerpt hashes, and attempt metrics. A session uses one rubric definition even when configuration changes during the interview. Deleting an answer, its session or its account cascades to feedback.

## Validation and limitations

- The worker sends the sanitized question and answer excerpt through the existing structured LLM service only with hosted consent. It labels all supplied material as untrusted. It drops known injection patterns and direct identifiers, validates strict JSON, and verifies answer evidence against both the submitted text and the provider input.
- A source-required dimension only receives a score when a finding cites a known current retrieval chunk and an exact quote from the excerpt supplied to the model. Technical correctness and practical understanding require citations for technical questions. Architectural feasibility and scale/reliability require citations for system design. Citation validation checks identity and literal text. Whether a quote actually supports the grade still requires human review.
- Under the existing worker lease, a transient provider failure may retry once if the session budget reserved that attempt. The two evaluation calls each have an eight-second transport timeout. Malformed output and fabricated citations fail closed without a content retry. An expired session or stale worker lease cannot commit new work. The original answer remains available.
- Interview scores are coaching signals for the submitted text. Behavioral, HR and project answers describe self-reported events. The engine does not infer personality, intelligence, honesty, emotions, confidence, employability, or demographic traits. It receives no voice, accent, or appearance inputs.

## Benchmark and review

The synthetic dataset contains strong, partial, incorrect, ambiguous, and irrelevant answers for each of the five rubrics. Draft labels are included for fixture regression. Independent human review is pending. [Benchmark cases](../backend/apps/feedback/benchmark/cases.json)

```powershell
docker compose exec -T api python manage.py evaluate_feedback --runs 3
docker compose exec -T api python manage.py evaluate_feedback --provider local --runs 3
docker compose exec -T api python manage.py evaluate_feedback --export-review
```

| Measurement | Fixture replay, 25 cases × 3 runs |
| --- | ---: |
| Fully scored runs | 69/75 |
| Median score range across 23 fully scored repeat cases | 0.00 |
| Mean absolute dimension error against fixture labels | 0.00/4 over 333 pairs |
| Factual labels matched in the fixture | 30/30 |
| Citation ID and quote checks | 60/60 |

Fixture replay feeds the labeled outputs through the real application validator and aggregator. These figures measure pipeline reproducibility and citation integrity. The local coaching run correctly returned 0/75 scored outputs. Hosted evaluation quality, semantic entailment, and agreement with independent reviewers are unmeasured.

For a reviewed benchmark, export the blind review packet and have two domain reviewers score all cases independently using the rubric anchors and the cited starter versions. Adjudicate differences in a JSON file containing `dataset_version`, two distinct `reviewer_ids`, and a `cases` object keyed by case ID. Each case contains a `ratings` map keyed by dimension with integers 0–4 or null, and a `facts` map keyed by the packet's concept with `correct`, `incorrect`, or `missing`. Use an empty facts map when the packet has no concept. The command validates coverage and records review as externally attested.

With a configured provider, place the adjudicated file under `backend/` so it can be read in the local container and run:

```powershell
docker compose exec -T api python manage.py evaluate_feedback --provider openai --model YOUR_MODEL --runs 3 --reviews /app/backend/reviews.json
```

The hosted benchmark submits only the bundled synthetic answers and approved excerpts, and can consume provider quota. Review dimension error and score coverage together. Factual-label agreement measures the labeled concepts the evaluator addressed. Extra findings and semantic entailment need blinded claim-level review. Citation correctness measures exact support provenance, including rejected structured citation attempts. Track run coverage and the model, prompt, rubric, and source versions when comparing results.
