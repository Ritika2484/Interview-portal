# Phase 3 resume and job description analysis

The API accepts PDF and DOCX resumes and pasted job descriptions from verified accounts. Celery analyzes both inputs. Users can replace the findings used for comparison and see the evidence behind each match. The local rules run without an API key.

## Run and configure

```powershell
Set-Location C:\interview-plat
docker compose up --build --wait --wait-timeout 240 api worker
```

Compose applies the new migrations and starts the worker and periodic dispatcher. Open [Swagger](http://127.0.0.1:8001/api/v1/docs/) on the configured `API_PORT`. Establish your verified browser session with the [authentication guide](AUTHENTICATION.md#manual-testing-in-swagger-ui).

For hosted extraction set `ANALYSIS_PROVIDER=openai` or `ANALYSIS_PROVIDER=gemini` and `ANALYSIS_MODEL` to a model enabled for structured outputs in the chosen account. Set only the corresponding `OPENAI_API_KEY` or `GEMINI_API_KEY` in the local `.env` or your deployment secret manager. Optional `ANALYSIS_USD_PER_MILLION` is a comma-separated pair of input and output rates for that model. Recreate the API, worker and scheduler after changing configuration. Use `allow_external_ai: true` when submitting a document for hosted analysis. If hosted analysis is unavailable, an opted-in submission returns `503 AI_NOT_CONFIGURED`. The default submission continues to use local rules. [OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs?api-mode=chat) · [Gemini structured outputs](https://ai.google.dev/gemini-api/docs/structured-output)

## API examples

After login, Swagger sends the current CSRF cookie value for writes. In a script keep the session cookie and send `X-CSRFToken` using the value returned by `GET /api/v1/auth/csrf/`. Refresh that value after login.

1. Use `POST /api/v1/resumes/` as multipart with `file` set to a PDF or DOCX, `label` set to `Backend resume`, and optional `allow_external_ai`. Use `GET /api/v1/resumes/{id}/` to poll the result. Example using PowerShell 7 after creating `$web` and `$base` with the authentication guide:

   ```powershell
   $csrf = (Invoke-RestMethod "$base/auth/csrf/" -WebSession $web).csrf_token
   $resume = Invoke-RestMethod "$base/resumes/" -Method Post -WebSession $web `
       -Headers @{ 'X-CSRFToken' = $csrf } `
       -Form @{ file = (Get-Item '.\resume.docx'); label = 'Backend resume' }
   ```

2. Send this body to `POST /api/v1/job-descriptions/` and poll `GET /api/v1/job-descriptions/{id}/`.

   ```json
   {
     "text": "Title: Backend Engineer\nResponsibilities: Build REST APIs\nRequired: Python, PostgreSQL\nPreferred: Kubernetes\nExperience: 3 years with backend systems",
     "allow_external_ai": false
   }
   ```

3. On a completed resume, copy the `ETag` from the detail response and send it as `If-Match` on `PATCH /api/v1/resumes/{id}/review/`. The `items` array is the complete reviewed set. Include all findings you want the comparison to use. The original extraction remains available in `extracted`. Each supplied `quote` must be exact source text that contains the stated `value`. Omit `quote` to record a self-reported claim.

   ```json
   {
     "items": [
       {"category":"technical_skills","value":"Python","quote":"Built an API in Python"},
       {"category":"tools_and_technologies","value":"Docker"}
     ]
   }
   ```

4. After both inputs complete, send their UUIDs to `POST /api/v1/gap-analyses/`. The same pair and review revision returns its existing comparison. List results at `/api/v1/gap-analyses/` and retrieve one at `/api/v1/gap-analyses/{id}/`.

   ```json
   {
     "resume_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
     "job_description_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
   }
   ```

New submissions return `202` and `Location`. An identical file or normalized JD text within the same owner and provider/model configuration returns `200` with the existing ID. New comparisons return `201`, and replays return `200`. Incomplete inputs return `409`. Stale reviews return `412` and missing preconditions return `428`. Detail, delete and comparison routes scope lookup to the authenticated owner. A foreign ID returns `404`. To recover from a terminal failure after correcting the underlying issue, delete the failed record and resubmit. Clients can delete each resume, JD, and comparison through its detail URL. The personal-data and account erasure flows also clear these Phase 3 records.

## What the analysis can establish

The worker records `pending`, `processing`, `completed`, or `failed`. Invalid extensions and signatures fail at upload. The worker validates structure and extracts text from at most 50 PDF pages or a bounded DOCX archive. Uploads are limited to 10 MiB and extracted text to 50,000 characters. An image-only PDF returns `SCANNED_DOCUMENT`. Empty text, encrypted files, corrupted files and unsupported archive structures have distinct error codes. Export scans as searchable PDFs before submitting. DOCX extraction covers document paragraphs and tables.

Findings contain a category, literal value, provenance and optional evidence. Evidence uses zero-based character offsets into the returned resume `source_text` or the normalized job `text`, with an exclusive end. Local extraction is English-first, using section recognition, a small skill vocabulary and literal rules. It can miss unstructured descriptions, uncommon skills and context. Hosted providers return Pydantic-validated JSON. The worker checks each published model finding against the source and only accepts verbatim quotes containing the stated value. Neither extraction method establishes independently verified job history or qualifications. Review remains important for ambiguities such as skill scope and negation.

Comparison normalizes case and a short list of aliases such as Postgres/PostgreSQL. Each identified requirement is `matched`, `self_reported`, or `not_evidenced`. Required skills have weight 2 and preferred skills weight 1. Coverage reports the weighted share with resume evidence and is `null` when no skills were identified. Self-reported claims without evidence are shown separately. Preparation suggestions ask the candidate to review a requirement and prepare an example. Experience requirements remain visible separately without an inferred number of years. Missing evidence means the submitted resume didn’t establish the skill.

## Storage, privacy and operational bounds

Original files live in the private PostgreSQL record. There is no public media URL or original-file download endpoint. Detail APIs expose validated text to the owner and use `Cache-Control: no-store`. Delete a source to cascade its comparisons. Celery receives a record ID and type. The database retains pending work through broker interruptions. Worker claims use a lease and fencing ID, and completion writes are conditional on that claim. After interrupted work the dispatcher can reclaim it within the configured attempt limit. A provider may bill a request that times out or finishes after a worker crash.

The hosted flow sends selected text rather than file bytes, filename, user ID, or account email. It excludes resume header content, recognizable contact lines and direct identifiers such as emails, phone numbers and URLs. Free text can still contain identifying information, including in work history. The provider gets untrusted source content as data in a separate message, with a fixed instruction, a fixed JSON schema and no tool access. The worker suppresses recognizable instruction-like lines and rejects unsupported findings. These measures constrain impact and do not guarantee semantic accuracy. Hosted processing is opt-in and deleting an in-flight record fences later writes. Data already sent follows the provider's retention policy.

Each hosted call has a 15-second socket timeout and a maximum of one retry for a transient error. The provider output cap is 3,200 tokens and the worker has a hard task time limit. Source text sent to the provider is bounded to 12,000 UTF-8 bytes before serialization. Response size is bounded before parsing. Usage records include per-attempt latency, provider-reported input/output tokens and an estimated dollar cost when rates and token counts are available. The owner can see the usage on document detail responses. Records have no raw prompts or provider error bodies.

This pilot permits ten resumes, fifty JDs, one hundred comparisons, and four pending or processing analyses per account. An internet-facing deployment still needs parser isolation, malware scanning, ingress upload limits and review of provider retention terms. The current worker validates archive structure, uses non-network XML parsing and bounds task duration. PyMuPDF is distributed under AGPL or a commercial license. Review the choice for your deployment. [PyMuPDF package and license](https://pypi.org/project/PyMuPDF/)
