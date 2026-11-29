# Phase 5 retrieval-augmented generation

Phase 6 uses the retrieval pipeline with versioned rubrics. A technical dimension requires its own verified citation, and an aggregate score requires all dimensions to be assessable. [Current feedback and scoring contract](FEEDBACK.md)

Phase 5 indexes approved shared technical material and supplies evidence to technical and system design interviews. The starter catalog contains 18 original entries across Python, Django, SQL, data structures, algorithms, REST APIs, operating systems, networking, and system design. It includes technical notes, interview questions, reference answers, and educational material. The original seed text is available under CC0-1.0. Related reading links point to external references. The indexer never fetches those URLs. [Starter catalog](../backend/apps/knowledge/corpus/seed.json) · [CC0](https://creativecommons.org/publicdomain/zero/1.0/)

## Run and verify in PowerShell

```powershell
Set-Location C:\interview-plat
docker compose up --build --wait --wait-timeout 240 api worker
docker compose exec -T api python manage.py seed_knowledge
docker compose exec -T api python manage.py manage_knowledge list
```

Compose applies migrations before the API and worker start. Beat dispatches pending documents every 10 seconds. Run the list command again until the 18 starter sources are `ready current`. Seed ingestion is idempotent. Local embeddings require no credentials.

1. Open [Swagger on port 8001](http://127.0.0.1:8001/api/v1/docs/) or substitute the `API_PORT` from your local environment. Sign in as a verified candidate. Swagger supplies CSRF credentials for same-origin writes. [Registration and login steps](AUTHENTICATION.md#manual-testing-in-swagger-ui)
2. Send `POST /api/v1/interviews/` with this body and save the returned ID.

   ```json
   {
     "job_role": "Python Backend Engineer",
     "interview_type": "technical",
     "difficulty": "beginner",
     "knowledge_topic": "python",
     "duration_minutes": 10,
     "question_count": 1,
     "allow_external_ai": false
   }
   ```

3. Send `POST /api/v1/interviews/{id}/start/` with `{}`. Poll `GET /api/v1/interviews/{id}/` until there is a `current_question`. Answer it using `POST /api/v1/interviews/{id}/questions/{question_id}/answers/` and `{"text": "My answer here."}`.
4. Poll until the session is `completed`, then open `GET /api/v1/interviews/{id}/history/`. Check `question_sources` and `assessment.learning_resources`. Local technical assessment reports `insufficient_evidence` with a null score and can still recommend relevant shared reading.
5. For a hosted assessment, configure the existing generation provider and model, then repeat with `allow_external_ai: true`. A successfully verified assessment returns `evidence_status: grounded`, a preliminary score, and citations with `quote`. Missing evidence, a fabricated quote, a malformed result, or an unavailable provider produces a null technical score. [Generation provider settings](RESUME_JOB_ANALYSIS.md#run-and-configure)

## Administrative ingestion

The JSON API requires a verified administrator with staff status and CSRF for writes. Production keeps its existing administrator sign-in policy. Use an authorized management shell when web administrator login is disabled.

| Operation | Behavior |
| --- | --- |
| `GET /api/v1/admin/knowledge/documents/` | Cursor-paginated metadata and indexing status |
| `POST /api/v1/admin/knowledge/documents/` | Queue approved text. Returns **202** for a new revision and **200** for an identical resubmission. Conflicting versions or duplicate content under another identity return **409**. |
| `GET /api/v1/admin/knowledge/documents/{id}/` | Inspect status, version, profile and error code |
| `POST /api/v1/admin/knowledge/documents/{id}/reindex/` | Queue a rebuild. Use `{}`. |
| `DELETE /api/v1/admin/knowledge/documents/{id}/` | Delete that revision and its stored chunks. Returns **204**. |

Example ingestion request with project-authored text and a separate reference link.

```json
{
  "key": "python-context-manager-cleanup",
  "version": "2026-11",
  "title": "Cleanup on exceptional exit",
  "topic": "python",
  "difficulty": "intermediate",
  "kind": "education",
  "related_url": "https://docs.python.org/3/reference/compound_stmts.html#the-with-statement",
  "license": "CC0-1.0",
  "approved": true,
  "content": "## Exceptional exit\nUse a context manager when a resource requires cleanup. Test the cleanup path by triggering a failure inside the block."
}
```

Use `source_url` for the actual source when reproducing appropriately licensed material. Use `related_url` for further reading. Both links must be HTTPS. Review source ownership, rights, sensitive data, extraction accuracy, and injected instructions before setting `approved`. The original supplied text is immutable per version. Blank difficulty applies to all levels. Supported source kinds are `documentation`, `question`, `reference_answer`, and `education`.

The management command accepts UTF-8 Markdown/text and bounded PDF/DOCX extraction from a local file inside the container. For example, place a reviewed file at `backend/approved-note.md` in the local bind mount.

```powershell
docker compose exec -T api python manage.py ingest_knowledge /app/backend/approved-note.md --key approved-note --version 1 --title "Reviewed Python note" --topic python --kind education --license CC0-1.0 --approved
docker compose exec -T api python manage.py manage_knowledge list
docker compose exec -T api python manage.py manage_knowledge reindex <document-uuid>
```

Replace `<document-uuid>` with a listed ID. To delete a selected revision, run `python manage.py manage_knowledge delete UUID --confirm` from the operator shell. Markup is processed as text and links are never downloaded. Scanned/encrypted PDFs and malformed files are rejected. Import a reviewed OCR transcript if necessary.

## Pipeline and controls

1. **Ingestion and revisioning.** Normalize Unicode, newlines, control characters and trailing whitespace. Hash normalized content with SHA-256. Store metadata and a pending revision in PostgreSQL. Database uniqueness and transaction locks serialize duplicate submissions and publication. Versions use an explicit operator label and numeric insertion order.
2. **Indexing.** A Celery worker claims a timed database lease, extracts Markdown sections, and uses LangChain's recursive splitter. It bounds chunk size and overlap by UTF-8 bytes, a conservative upper bound for byte-pair tokenization. The worker embeds each section and chunk, validates dimension and finite nonzero values, then publishes the entire index atomically. Transient failures retry up to three claims. Re-indexing preserves the last successful index until its replacement commits. Publishing a new revision retires older ones. Deleting the current revision leaves the key unavailable until another revision is successfully published. [LangChain token-based splitting](https://docs.langchain.com/oss/python/integrations/splitters/split_by_token)
3. **Retrieval.** Filter to the shared current corpus by topic, applicable difficulty and source kind. PostgreSQL ranks stemmed English full-text matches using a GIN-indexed expression. pgvector ranks exact cosine neighbors under a similarity threshold and matching embedding profile. Reciprocal-rank fusion combines the two lists, with an optional lexical reranking adjustment. When embeddings are unavailable, full-text retrieval still runs. [PostgreSQL text search](https://www.postgresql.org/docs/current/textsearch.html) · [pgvector cosine search](https://github.com/pgvector/pgvector)
4. **Interview grounding.** Technical interview questions use retrieved context or a local topic-based question. Reference-answer documents are excluded from generation. Technical assessment uses the question to select evidence. The hosted model receives a bounded, structured set of excerpts and can abstain. The server verifies each citation ID and quoted substring against the exact sent context. Feedback presents verified quotes and fixed coaching text. The model supplies the preliminary score, which remains null without verified evidence. Educational and documentation results become learning suggestions. Nontechnical coaching follows the existing workflow.
5. **Privacy and provenance.** Candidate resumes, job descriptions, and answers have no indexing route into the shared corpus. The interview service retains its existing owner checks and hosted-generation consent. OpenAI embedding queries from the interview worker contain allowlisted technical terminology. Retrieval has no network fetch or tool execution. Suspect segments are filtered and model prompts label all excerpts as untrusted data. Review remains essential for detecting subtle injection and accidentally pasted private material.

Question provenance and assessments are visible to the session owner after the session ends. A citation carries a chunk ID, document ID, source key, version, section, license, and configured links. Historical records label retired, deleted or re-chunked citations with `current: false`, omit their quotes, and remove those sources from learning recommendations. Deleting a source removes its document and vectors. Existing private interview histories retain historical metadata and assessment snapshots under their own deletion policy.

## Configuration

| Variable | Default | Behavior |
| --- | --- | --- |
| `RAG_EMBEDDING_PROVIDER` | `local` | Offline hashed word/bigram vectors, or `openai` dense semantic embeddings. OpenAI requires `OPENAI_API_KEY`. |
| `RAG_EMBEDDING_MODEL` | `text-embedding-3-small` | Hosted adapter supports the small and large OpenAI text-embedding-3 models at 384 dimensions. |
| `RAG_CHUNK_TOKENS` | `1200` | Upper bound in UTF-8 bytes per chunk. Range 256–4096. |
| `RAG_CHUNK_OVERLAP` | `160` | Maximum overlap in the same units, at most one-third of chunk size. |
| `RAG_CONTEXT_TOKENS` | `1600` | Serialized excerpt budget. The interview worker caps the excerpt list at 1,490 bytes and reserves the full added budget before dispatch. |
| `RAG_SEMANTIC_MIN_SIMILARITY` | `0.30` | Minimum cosine similarity for the vector branch. Tune on a validation set for the selected embedding profile. |
| `RAG_RERANK` | `False` | Add a deterministic query-term overlap adjustment after rank fusion. |

Changing provider, embedding model or chunk parameters requires re-indexing existing sources. Until rebuild, the active version can still answer keyword searches. OpenAI indexes shared approved passages in batches and may incur charges. Interview requests without hosted-generation consent use local search and skip hosted query embeddings. Exact vector search suits the starter corpus. Benchmark query latency and recall before selecting an approximate index at larger scale.

## Retrieval evaluation

Measured on PostgreSQL with pgvector, default local embeddings, reranking disabled, and the 18-source starter corpus. The labeled suite contains 22 answerable and four unanswerable queries, including topic-mismatch cases. Recall averages the fraction of labeled relevant documents retrieved per answerable query. MRR uses the rank of the first relevant document. Citation correctness checks that the emitted document, version and section resolve to the current stored chunk and that the offered exact excerpt matches it.

| K | Recall@K | MRR@K | Citation correctness | Negatives returning no results |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 0.9545 | 1.0000 | 22/22 | 4/4 |
| 3 | 1.0000 | 1.0000 | 40/40 | 4/4 |
| 5 | 1.0000 | 1.0000 | 41/41 | 4/4 |

```powershell
docker compose --profile test run --build --rm test python -m pytest backend/tests/test_knowledge.py -q
docker compose exec -T api python manage.py evaluate_knowledge --k 3
```

The pytest command seeds an isolated database. The management command measures the current live corpus and may produce different results if additional sources are active. `--dataset` accepts a local JSON file in the bundled format. Use only public test queries when evaluating hosted embeddings. [Labeled queries](../backend/apps/knowledge/corpus/evaluation.json)

The starter queries were authored against the starter catalog. These scores measure retrieval and citation integrity on that corpus. They do not measure semantic relevance on unseen documents, whether a source entails a model score, or the quality of a hosted assessment. The hosted embedding and generation contracts are tested with fixtures. A deployment benchmark still needs held-out queries, cross-topic distractors, provider latency and cost measurements, and human review of scoring.
