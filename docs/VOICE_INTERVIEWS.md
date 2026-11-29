# Phase 7 turn-based voice interviews

Open the [voice practice room](http://127.0.0.1:8001/voice/) on the same origin as Django. A verified candidate can create or select an interview, hear each question, record an answer, review the transcript, and explicitly submit it for the existing evaluation. The browser can also submit a typed answer at any active turn.

## Run locally

```powershell
Set-Location C:\interview-plat
docker compose up --build --wait --wait-timeout 300 api worker
```

Docker installs FFmpeg and applies the voice migration. Beat schedules transcription and retention tasks. Use the configured `API_PORT` if it differs from 8001. Capture needs a secure browser origin such as HTTPS or loopback. Use a verified account. Local registration and Mailpit verification instructions are available in the authentication guide. [Authentication and verification](AUTHENTICATION.md#manual-testing-in-swagger-ui) · [Microphone secure contexts](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia)

The default configuration supports text answers and browser question playback. Enable transcription in your local `.env` with one of the following options and recreate the containers.

| Provider | Configuration |
| --- | --- |
| `openai` | `VOICE_STT_PROVIDER=openai`, `VOICE_STT_MODEL=whisper-1`, and an existing server-side `OPENAI_API_KEY` |
| `whisper` | `VOICE_STT_PROVIDER=whisper`, full `VOICE_STT_ENDPOINT` through `/audio/transcriptions`, and the model identifier accepted by that service. Set `VOICE_STT_API_KEY` if required and `VOICE_STT_LABEL` and `VOICE_STT_PRIVACY_URL` to identify the processor. |
| `disabled` | Default. Browser recording is unavailable and the text path remains available. |

An independently running Whisper-compatible server must accept multipart `file`, `model`, `response_format=json` and optionally `language`, and return `{"text":"..."}`. For a service on the Windows host, Docker Desktop containers can reach a listening port through `host.docker.internal`. The endpoint is set by the operator and is never accepted from an interview request. Use HTTPS for external endpoints. HTTP is intended for a trusted local or private deployment network. [OpenAI transcription contract](https://platform.openai.com/docs/api-reference/audio/createTranscription)

```dotenv
VOICE_STT_PROVIDER=whisper
VOICE_STT_ENDPOINT=http://host.docker.internal:8002/v1/audio/transcriptions
VOICE_STT_LABEL=Local Whisper
VOICE_STT_MODEL=whisper-1
VOICE_STT_LANGUAGE=en
```

```powershell
docker compose up --build --wait --wait-timeout 300 api worker
```

Browser synthesis uses voices the browser identifies as on-device and plays on request. Availability depends on the device. Optional hosted playback uses `VOICE_TTS_PROVIDER=openai`, `OPENAI_API_KEY`, `VOICE_TTS_MODEL` and `VOICE_TTS_VOICE`. It sends stored question text only after a separate playback consent. The browser can always display the question as text. [Browser speech synthesis](https://developer.mozilla.org/en-US/docs/Web/API/SpeechSynthesis)

## Browser test checklist

1. Open the voice practice room. Sign in, select an existing interview or create one, and press **Start interview**. Choose one question for a short smoke test.
2. Press **Read aloud**, then **Stop playback**. Expect no autoplay. Check that the question stays visible if the browser has no on-device voice. If hosted playback is configured, accept its disclosure and try **Play hosted audio**.
3. With transcription configured, check that **Start recording** requires the recording consent box. Read the processor name and retention notice, select a language, and grant microphone permission.
4. Speak for several seconds. Pause and verify the timer stops, then resume and stop. Play back the recording. Discard a take and record again to verify the browser releases access to the microphone after each stop.
5. In developer tools, set the network offline before **Upload for transcription**. Retry after reconnecting in the same tab. Expect one recording. Repeat with network throttling and inspect the recording ID in the upload and polling responses. A committed upload can be recovered by revisiting the same active question.
6. Expect queued, transcribing, then a reviewable transcript. Try confirming while a correction is unsaved. Save the correction, then explicitly confirm. Interview history and feedback should use the edited text. Check that no answer appears in history before confirmation.
7. Deny microphone access on a fresh recording attempt and submit a typed answer. Repeat with a short empty take and with the transcription service stopped. The typed answer is available throughout the active turn. The API rejects unsupported formats and over-limit decoded audio.
8. In a second browser profile, verify that another account cannot open the recording playback URL, fetch the draft, or confirm it. Use **Cancel and delete recording** during processing to remove a take. After submission, the API can delete the audio and draft without deleting the confirmed answer.

The interview clock keeps running during recording, upload and review. If time expires, copy any visible draft you want to reuse. A closed turn cannot accept a new voice or text answer. An unsent browser recording and unsaved edits are held in the current tab. Closing or refreshing the tab clears them. Server-accepted recordings and saved edits remain available within their retention windows.

## Voice API

The prefix below is `/api/v1/interviews/{id}/questions/{question_id}/`. The endpoints use verified sessions, CSRF on mutations, and owner checks. They return private responses with `Cache-Control: no-store`.

| Operation | Request and result |
| --- | --- |
| `GET /api/v1/voice/options/` | Provider availability, disclosure version, language, and limits |
| `POST {prefix}voice/` | Multipart `audio`, client UUID `upload_id`, `consent=true`, matching `policy_version`, and optional lowercase `language`. Returns 202 for a new recording or 200 for a replay of the same recording. |
| `GET {prefix}voice/` | Poll the current recording, transcript revision and playback URL. Missing recordings return 404. |
| `PATCH {prefix}voice/{recording_id}/` | Save `{"revision":1,"text":"Corrected answer"}`. A stale revision returns 409. |
| `POST {prefix}voice/{recording_id}/confirm/` | Send the saved revision in `{"revision":2}`. Returns 202 for a new answer or 200 for a replay. The confirmed text is immutable in interview history. |
| `GET {prefix}voice/{recording_id}/audio/` | Private audio after successful decode. Single byte ranges support browser playback. Expired, discarded or foreign recordings return 404. |
| `DELETE {prefix}voice/{recording_id}/` | Cancel pending work and erase raw audio and draft transcripts. A previously confirmed answer remains in interview history. |
| `POST {prefix}speech/` | Optional hosted MP3 for the stored current question. Sends consent and matching policy version. No client-provided synthesis text. |

Expected recording states are `queued`, `transcribing`, `review`, `failed`, `confirmed` and `discarded`. Only confirmation creates an answer. A concurrent typed answer and confirmed transcript use the same session lock and question-unique answer relation. The audio fingerprint and upload ID make retries idempotent. The server allows one current recording and up to six distinct takes per question.

## Limits, processing, and privacy

| Setting | Default |
| --- | --- |
| `VOICE_MAX_BYTES` | 8 MiB, configurable up to 10 MiB |
| `VOICE_MAX_SECONDS` | 120 decoded seconds, configurable from 10 to 300 |
| `VOICE_AUDIO_RETENTION_HOURS` | 24 hours from upload, configurable from 1 to 24 |
| `VOICE_DRAFT_RETENTION_HOURS` | 48 hours from upload, configurable from 24 to 168 |
| `VOICE_PROVIDER_TIMEOUT` | 25 seconds per transcription request, configurable from 1 to 35 |
| `VOICE_STT_LANGUAGE` | Auto-detect when blank. Use a lowercase language code such as `en` or `es`. |
| `VOICE_SPEECH_METRICS` | True. Turn off to hide descriptive speed and filler metrics. |

The API rejects unsupported container signatures and oversized uploads. The worker verifies an audio-only stream and decodes WebM/Opus, Ogg/Opus, MP4/AAC, or signed 16-bit PCM WAV. It rejects malformed files, very short recordings, digital silence, and audio exceeding the decoded limit. The worker sends normalized mono 16 kHz WAV to the configured provider. Transient failures back off, with at most three attempts. Blank provider text fails and returns to the recording or typed workflow. Bound request bodies at the production ingress to the configured upload size plus multipart overhead. [FFprobe](https://ffmpeg.org/ffprobe.html) · [MediaRecorder MIME negotiation](https://developer.mozilla.org/en-US/docs/Web/API/MediaRecorder/isTypeSupported_static)

Audio and drafts are stored privately in PostgreSQL. Expired content becomes unreadable through the API immediately, then Beat purges it in batches. Session and account erasure cascade to voice records. The confirmed answer follows interview retention and erasure. Backups and database recovery logs follow the deployment's backup policy. Deleting a recording fences queued or returning work. An already transmitted request follows the provider's retention terms.

The only descriptive metrics are duration, estimated words per minute, and recognized filler words per 100 words for English-language transcripts. Silence and transcription errors can affect the estimates. Evaluation receives the confirmed text through the standard interview answer flow. It never receives audio or speech metrics. Hosted answer evaluation still requires its existing interview-level consent. Speech is used for transcription and playback, with no inference about personality, emotional state, honesty, intelligence, or employability.

## Automated verification

```powershell
docker compose --profile test run --build --rm test python -m pytest -q backend/tests/test_voice.py
node --test backend/tests/voice_browser.test.mjs
```

The backend suite covers API permissions, consent, upload deduplication, review revisions, confirmation, retention, provider errors, and real FFmpeg format and duration checks. Browser-control tests simulate permission denial, unsupported browser formats, empty and long captures, and network retries. Device behavior and hosted speech quality depend on the configured browser and provider.
