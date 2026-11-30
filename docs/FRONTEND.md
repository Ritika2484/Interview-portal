# React frontend

The candidate workspace uses React, TypeScript, Vite, Tailwind CSS, TanStack Query, React Router, and Recharts. Django stays responsible for sessions, permissions, document processing, interview state, and evaluations.

## Run locally on Windows

Use Node.js 24 LTS and start Docker Desktop in Linux container mode. From PowerShell, start the existing backend with the repository’s development `.env`.

```powershell
Set-Location C:\interview-plat
docker compose up --build --wait --wait-timeout 240 api worker
Invoke-RestMethod http://127.0.0.1:8001/health/ready/
```

The command above assumes `API_PORT=8001` in the backend `.env`. If the stack uses port 8000, point the frontend proxy at that port before starting it.

```powershell
Set-Location C:\interview-plat\frontend
npm.cmd ci
# Set this only if Django listens somewhere other than 127.0.0.1:8001.
# $env:FRONTEND_API_TARGET = 'http://127.0.0.1:8000'
npm.cmd run dev
```

Open [Interview Studio](http://localhost:5173), [Mailpit](http://127.0.0.1:8025), and [Swagger](http://127.0.0.1:8001/api/v1/docs/). Set `AUTH_PUBLIC_BASE_URL=http://localhost:5173` in the backend `.env` if your development email links use a different origin. Recreate the API and worker through Compose after changing that value. Use the same browser hostname throughout each sign-in so that its cookies stay in scope.

If sign-in is rejected before your first successful login, use **Resend verification email** and open the newest verification message in Mailpit. Follow its link, click **Verify your email**, then sign in. If you already verified the email and forgot your password, use **Forgot password?** and open the reset message in the same inbox. Django deliberately returns a generic sign-in error. A `401` on the initial `/api/v1/me/` request is expected without a session.

## Browser verification

1. **Account and onboarding.** Register a development email with a strong password, open the verification email in Mailpit, and click **Verify your email** on the frontend. Sign in, set the target role and preferences, and save. Use **Forgot password?** to check the reset flow. Open a protected URL in a private window to check login redirection.
2. **Responsive workspace.** Open the dashboard on desktop and at 390 px wide in browser device mode. Tab to **Skip to content**, switch themes, and open and close the mobile navigation. Check focus indicators and form labels in both themes.
3. **Documents and skills.** Upload a PDF or DOCX with selectable text. Wait for completion, review the findings and their quotes, then save the review. Paste and analyze a job description, then compare both at **Skill gaps**. Check that unsupported requirements appear as unverified evidence. A scanned or unreadable resume should display a processing error.
4. **Text interview.** Select **Start interview**, choose a role and an interview type, and create a one-question text session. Start, pause, resume, and enter an answer. With DevTools set to Offline, submit and confirm that the answer remains in the form. Go online and resubmit. Open feedback and verify that the stored answer appears once in history. Try adaptive topic planning from the same setup form.
5. **Voice interview.** Switch to the voice room. Try **Play question** with an installed on-device language voice. If the configured Whisper-compatible provider is enabled, give consent, record, pause, resume, stop, and play the recording. Transcribe it, edit the transcript, and confirm submission. Deny browser microphone permission and verify that the text answer remains available. With transcription disabled in the default stack, the page shows a text fallback. [Configure voice processing](VOICE_INTERVIEWS.md)
6. **Feedback and progress.** Open the saved interview report and inspect rubric ratings, answer excerpts, citations, and limitations where supplied. Use **Performance** to compare scores within one interview type, difficulty, and rubric version. Check the table alternative to the chart and the separate topic assessment section.
7. **Learning.** Create a 7-, 14-, or 30-day plan. Filter by study day, complete a task, and check the updated count. Inspect the recommendation evidence and refresh the plan after a subsequent interview.
8. **Privacy.** With a disposable account, request preparation-data or account deletion. Re-enter the password, confirm the operation, and save the status-page URL and receipt from the resulting page. Check that protected routes require sign-in and that the receipt can check status in a new tab.
9. **Administration.** Sign into a verified administrator account with Django staff access. Go to **Knowledge base**, paste approved, appropriately licensed content with its source metadata, and wait for indexing. Open it, request re-indexing, and delete the test source if it was created for this check. A candidate who opens `/admin/knowledge` is redirected to the dashboard. [Knowledge ingestion and permissions](RAG.md)

## Automated checks

```powershell
Set-Location C:\interview-plat\frontend
npm.cmd run lint
npm.cmd run typecheck
npm.cmd run build
npm.cmd test
npx.cmd playwright install chromium
npm.cmd run test:e2e
```

If Chrome is already installed, set `$env:PLAYWRIGHT_CHANNEL = 'chrome'` to use it for Playwright. The default browser tests stub Django responses at the HTTP boundary, so they run without a backend or provider credentials. To also run the browser test against Django and Mailpit, start a local development stack and run:

```powershell
$env:PLAYWRIGHT_LIVE = '1'
npm.cmd run test:e2e
Remove-Item Env:PLAYWRIGHT_LIVE
```

The live test creates a disposable account in the development database and uses its verification email. Playwright starts its own Vite server on port 5174. Set `PLAYWRIGHT_MAILPIT` when the development inbox uses a different origin.

Regenerate the frontend contracts after API changes, using the backend virtual environment from the repository root:

```powershell
New-Item -ItemType Directory -Force .runtime | Out-Null
.venv\Scripts\python.exe backend/manage.py spectacular --validate --fail-on-warn --file .runtime/phase10-schema.yaml
Set-Location frontend
npm.cmd run api:types
npm.cmd run typecheck
```

## Architecture and operating limits

- Vite proxies `/api` without changing the browser-facing host. The request client sends only Django’s same-origin cookies and fetches a fresh CSRF token for each write. It neither stores session credentials in browser storage nor retries writes automatically. Private query data is cleared on sign-out and when the server reports an expired session. Query reads use abort signals.
- The client polls while a visible record is processing and stops when the operation settles. The timer and question progression use Django’s state. Draft text and transcript edits are scoped to the account, interview and question in tab session storage and cleared on confirmed submission or explicit sign-out. The audio blob stays in memory, so keep the voice tab open while retrying a failed upload.
- The performance page uses stored session feedback and topic progress APIs. The score chart samples up to 12 completed interviews from the latest history page, groups comparable scores by interview type, difficulty and rubric version, and excludes unscored sessions. Local practice can yield qualitative feedback without rubric scores. Hosted AI and transcription require explicit candidate consent and backend provider configuration.
- Build with `npm.cmd run build`. In production serve `frontend/dist` and proxy `/api/` to Django through the same HTTPS origin. Route other application URLs to the SPA entry point. Preserve the original host and configure Django’s existing forwarded-protocol settings for the trusted proxy. Set `AUTH_PUBLIC_BASE_URL` to that public HTTPS origin so verification and reset emails lead to the SPA.
- In development, a failed request to `/api/v1/auth/csrf/` from the frontend usually indicates an API target or Docker issue. Verify `/health/ready/` against Django first. If a browser rejects microphone access, use loopback or HTTPS and grant permission in site settings. If indexing or analysis appears stuck, check the API, worker, and beat logs before retrying the operation.
