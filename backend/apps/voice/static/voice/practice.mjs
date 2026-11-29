import { RecorderControl, newDraft, uploadForm } from "./recorder.mjs";

const $ = (id) => document.getElementById(id);
const API = "/api/v1/";
const TERMINAL = new Set(["completed", "cancelled", "failed"]);
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const state = {
    session: "", detail: null, question: null, voice: null, draft: null,
    policy: null, capture: null, dirty: false, editRevision: 0,
    busy: false, signedIn: false, polling: false, endTime: 0,
};

class APIError extends Error {
    constructor(response, problem) {
        super(problem?.detail || `Request failed (${response.status}).`);
        this.status = response.status;
        this.code = problem?.code;
    }
}

async function request(path, { method = "GET", body, audio = false } = {}) {
    const headers = {};
    if (method !== "GET") {
        const response = await fetch(`${API}auth/csrf/`, { credentials: "same-origin", cache: "no-store" });
        if (!response.ok) throw new APIError(response);
        headers["X-CSRFToken"] = (await response.json()).csrf_token;
        if (!(body instanceof FormData)) {
            headers["Content-Type"] = "application/json";
            body = JSON.stringify(body ?? {});
        }
    }
    const response = await fetch(`${API}${path}`, {
        method, body, headers, credentials: "same-origin", cache: "no-store",
    });
    if (!response.ok) throw new APIError(response, await response.json().catch(() => null));
    if (response.status === 204) return null;
    return audio ? response.blob() : response.json();
}

const current = () => state.question && state.detail?.current_question?.id === state.question.id
    && state.detail.remaining_seconds > 0;
const sessionPath = () => `interviews/${state.session}/`;
const questionPath = () => `${sessionPath()}questions/${state.question.id}/`;
const voicePath = () => `${questionPath()}voice/${state.voice.id}/`;
const show = (id, visible) => { $(id).hidden = !visible; };

function notice(text) {
    $("notice").textContent = text;
    show("notice", Boolean(text));
}

function recordingError(text) {
    $("recording-error").textContent = text;
    show("recording-error", Boolean(text));
}

function message(error) {
    return error instanceof APIError ? error.message
        : state.draft || state.dirty ? "The connection was interrupted. Your draft stays in this tab."
        : "The connection was interrupted. Try again after reconnecting.";
}

function setPlayer(id, source) {
    const player = $(id);
    const previous = player.getAttribute("src") || "";
    if (previous === source) return;
    player.pause();
    if (previous.startsWith("blob:")) URL.revokeObjectURL(previous);
    if (source) player.src = source;
    else player.removeAttribute("src");
    player.load();
    show(id, Boolean(source));
}

function stopPrompt() {
    window.speechSynthesis?.cancel();
    setPlayer("hosted-player", "");
}

const recorder = new RecorderControl({
    mediaDevices: navigator.mediaDevices,
    Recorder: window.MediaRecorder,
    clock: () => performance.now(),
    onChange() {
        if (!state.voice && !state.draft) {
            $("transcription-status").textContent = {
                requesting: "Waiting for microphone permission…", recording: "Recording…",
                paused: "Recording paused.", stopping: "Finishing the recording…",
            }[recorder.state] || "";
        }
        controls();
    },
    onError: recordingError,
    onDone(blob) {
        state.draft = newDraft(blob, state.capture.policyVersion, state.capture.language);
        setPlayer("recorded-player", URL.createObjectURL(blob));
        $("transcription-status").textContent = "Recording ready for playback or upload.";
        controls();
    },
});

function clockText(seconds) {
    const value = Math.max(0, Math.floor(seconds));
    return `${Math.floor(value / 60)}:${String(value % 60).padStart(2, "0")}`;
}

function controls() {
    const inTurn = Boolean(current());
    const idle = recorder.state === "idle";
    const capturing = ["recording", "paused"].includes(recorder.state);
    const available = state.policy?.transcription_enabled === true;
    const review = state.voice?.status === "review" && Boolean(state.voice.transcript);
    const removable = state.voice && (state.voice.status !== "confirmed" ||
        state.voice.audio_url || state.voice.transcript);
    show("response-panel", Boolean(state.question));
    show("text-panel", Boolean(state.question));
    show("recording-consent-label", available);
    show("language-label", available);
    show("language", available);
    show("record-start", available && idle && !state.draft && !state.voice);
    $("record-start").disabled = !inTurn || !$("recording-consent").checked || state.busy;
    $("recording-consent").disabled = !idle || state.busy;
    $("language").disabled = !idle || state.busy;
    show("record-pause", capturing);
    $("record-pause").textContent = recorder.state === "paused" ? "Resume recording" : "Pause";
    show("record-stop", capturing);
    show("record-retry", idle && Boolean(state.draft || removable));
    $("record-retry").textContent = state.voice?.status === "confirmed" ? "Delete audio and draft"
        : ["queued", "transcribing"].includes(state.voice?.status) ? "Cancel and delete recording"
        : "Discard and record again";
    $("record-retry").disabled = state.busy;
    show("upload-audio", idle && Boolean(state.draft));
    $("upload-audio").disabled = state.busy || !inTurn || !$("recording-consent").checked;
    show("review", review);
    $("transcript").readOnly = state.busy || !inTurn;
    $("save-transcript").disabled = state.busy || !inTurn || !state.dirty || !$("transcript").value.trim();
    $("confirm-transcript").disabled = state.busy || !inTurn || state.dirty;
    $("submit-text").disabled = state.busy || !inTurn || !idle;
    show("question-controls", Boolean(state.question));
    show("hosted-speech-label", inTurn && state.policy?.hosted_tts_enabled);
    show("hosted-speech", inTurn && state.policy?.hosted_tts_enabled);
    $("hosted-speech").disabled = state.busy || !$("hosted-speech-consent").checked;
    $("sessions").disabled = state.busy || !idle;
}

function clearTurn() {
    state.question = state.voice = state.draft = null;
    state.dirty = false;
    state.editRevision = 0;
    recorder.release();
    stopPrompt();
    setPlayer("recorded-player", "");
    $("recording-consent").checked = false;
    $("hosted-speech-consent").checked = false;
    for (const id of ["transcript", "typed-answer"]) $(id).value = "";
    $("transcription-status").textContent = "";
    recordingError("");
}

function showPolicy(policy) {
    state.policy = policy;
    $("voice-policy").textContent = policy.transcription_enabled
        ? `This site sends your recording to ${policy.provider_label} (${policy.provider_host}) for transcription. Server audio expires within ${policy.audio_retention_hours} hours and transcript drafts within ${policy.draft_retention_hours} hours. Confirmed answers stay in interview history. The provider handles sent audio under its own privacy policy. Unsent recordings stay in this tab until uploaded, discarded, or closed. Each take is limited to ${policy.max_audio_seconds} seconds.`
        : "Transcription is disabled on this server. You can hear the question and type your answer.";
    for (const [id, value] of [["stt-privacy", policy.stt_privacy_url], ["tts-privacy", policy.tts_privacy_url]]) {
        show(id, Boolean(value));
        if (value) $(id).href = value;
        else $(id).removeAttribute("href");
    }
    if (policy.default_language && !Array.from($("language").options).some(
        (option) => option.value === policy.default_language,
    )) {
        $("language").add(new Option(policy.default_language, policy.default_language));
    }
    $("language").value = policy.default_language;
}

const VOICE_ERRORS = {
    AUDIO_EMPTY: "No usable audio was detected. Record again or type your answer.",
    AUDIO_TOO_LONG: "The recording exceeded the time limit. Record a shorter answer or type it.",
    AUDIO_FORMAT_UNSUPPORTED: "This audio format is unsupported. Try another browser or type your answer.",
    AUDIO_CODEC_UNSUPPORTED: "This sound encoding is unsupported. Record again in a supported browser.",
    AUDIO_MALFORMED: "The recording could not be decoded. Record again or type your answer.",
    AUDIO_EXPIRED: "This audio has expired. Record again or type your answer.",
    TRANSCRIPT_EMPTY: "The transcription provider returned no text. Try again or type your answer.",
    TRANSCRIPT_EXPIRED: "This transcript draft has expired. Record again or type your answer.",
    VOICE_CONSENT_CHANGED: "The provider policy changed. Refresh and review the policy before recording again.",
    VOICE_PROVIDER_TIMEOUT: "Transcription timed out. Record again or type your answer.",
};

function showVoice(voice) {
    state.voice = voice;
    if (state.draft?.uploadId === voice.upload_id) state.draft = null;
    if (!state.draft) setPlayer("recorded-player", voice.audio_url || "");
    const labels = {
        queued: voice.error_code ? "Waiting to retry transcription…" : "Recording queued for transcription…",
        transcribing: "Transcribing…",
        review: "Transcript ready. Check the text before submitting.",
        confirmed: "Transcript submitted for evaluation.",
        failed: VOICE_ERRORS[voice.error_code] || "Transcription could not complete. Retry with a new recording or type your answer.",
    };
    $("transcription-status").textContent = labels[voice.status] || "";
    if (voice.status === "review") {
        if (!state.dirty || $("transcript").value === voice.transcript) {
            $("transcript").value = voice.transcript;
            state.editRevision = voice.revision;
            state.dirty = false;
        }
        const metrics = voice.speech_metrics;
        show("speech-metrics", Boolean(metrics));
        const fillers = metrics?.filler_words_per_100;
        $("speech-metrics").textContent = metrics
            ? `Recorded duration ${metrics.duration_seconds}s · Approx. ${metrics.approximate_words_per_minute} words/min${fillers == null ? "" : ` · ${fillers} recognized fillers per 100 words`}`
            : "";
    }
    controls();
}

async function loadSessions() {
    const data = await request("interviews/");
    $("sessions").replaceChildren(new Option("Select an interview", ""));
    for (const session of data.results ?? data) {
        const option = new Option(`${session.configuration.job_role} · ${session.status.replace("_", " ")}`, session.id);
        $("sessions").add(option);
    }
    if (state.session && !Array.from($("sessions").options).some((item) => item.value === state.session)) {
        $("sessions").add(new Option("Selected interview", state.session));
    }
    $("sessions").value = state.session;
}

async function poll() {
    if (!state.signedIn || !state.session || state.polling || state.busy) return;
    const id = state.session;
    state.polling = true;
    try {
        const detail = await request(sessionPath());
        if (id !== state.session || state.busy) return;
        state.detail = detail;
        state.endTime = performance.now() + detail.remaining_seconds * 1000;
        $("session-status").textContent = detail.status.replace("_", " ");
        const action = { created: "Start interview", paused: "Resume interview" }[detail.status];
        show("session-action", Boolean(action));
        $("session-action").textContent = action || "";
        show("interview-clock", detail.status === "in_progress" || detail.status === "paused");
        if (detail.current_question && detail.current_question.id !== state.question?.id) {
            clearTurn();
            state.question = detail.current_question;
        }
        $("question-label").textContent = state.question ? `Question ${state.question.position}` : "Question";
        $("question-text").textContent = state.question?.prompt || (
            detail.processing ? "Preparing the next question…" : "Start or resume this interview to see a question."
        );
        if (!current()) {
            if (recorder.state === "requesting") recorder.release();
            if (["recording", "paused"].includes(recorder.state)) recorder.stop();
        }
        const terminal = TERMINAL.has(detail.status);
        show("finished", terminal);
        if (terminal) {
            const feedback = await request(`${sessionPath()}feedback/`);
            if (id === state.session) $("feedback-summary").textContent =
                `${feedback.evaluated_answers} of ${feedback.total_answers} answers evaluated.`;
        }
        if (state.question) {
            const target = state.question.id;
            try {
                const voice = await request(`${questionPath()}voice/`);
                if (id === state.session && target === state.question?.id && !state.busy) showVoice(voice);
            } catch (error) {
                if (error.status !== 404) throw error;
                if (id === state.session && target === state.question?.id && !state.busy && state.voice) {
                    state.voice = null;
                    $("transcription-status").textContent = "";
                    if (!state.draft) setPlayer("recorded-player", "");
                }
            }
        }
        notice("");
        controls();
    } catch (error) {
        if (error.status === 401) signOut();
        else notice(message(error));
    } finally {
        state.polling = false;
    }
}

function signOut() {
    state.signedIn = false;
    state.detail = null;
    clearTurn();
    show("workspace", false);
    show("sign-in", true);
    notice("");
}

async function loadWorkspace() {
    try {
        await request("me/");
        showPolicy(await request("voice/options/"));
        state.signedIn = true;
        show("sign-in", false);
        show("workspace", true);
        const selected = new URLSearchParams(window.location.search).get("session");
        state.session = UUID.test(selected) ? selected : "";
        await loadSessions();
        await poll();
        if (!state.session) notice("");
    } catch (error) {
        if (error.status === 401) signOut();
        else notice(message(error));
    }
}

function chooseSession(id) {
    clearTurn();
    state.session = id;
    state.detail = null;
    $("sessions").value = id;
    $("session-status").textContent = "";
    $("question-label").textContent = "Question";
    $("question-text").textContent = id ? "Loading the interview…" : "Select or create an interview to begin.";
    for (const element of ["interview-clock", "session-action", "finished"]) show(element, false);
    history.replaceState(null, "", id ? `?session=${id}` : location.pathname);
    controls();
}

async function action(work, { forRecording = false, refresh = true } = {}) {
    if (state.busy) return;
    state.busy = true;
    controls();
    try {
        await work();
        if (forRecording) recordingError("");
        else notice("");
    } catch (error) {
        if (error.status === 401 && state.signedIn) signOut();
        if (forRecording) recordingError(message(error));
        else notice(message(error));
    } finally {
        state.busy = false;
        controls();
        if (refresh) await poll();
    }
}

$("login-form").addEventListener("submit", (event) => {
    event.preventDefault();
    void action(async () => {
        await request("auth/login/", {
            method: "POST", body: { email: $("email").value, password: $("password").value },
        });
        $("password").value = "";
        await loadWorkspace();
    });
});
$("refresh-sessions").onclick = () => void action(loadSessions);
$("sessions").onchange = () => {
    const id = $("sessions").value;
    if ((state.draft || state.dirty || $("typed-answer").value) &&
        !window.confirm("Discard unsent changes in this tab and switch interviews?")) {
        $("sessions").value = state.session;
        return;
    }
    chooseSession(id);
    void poll();
};
$("new-session").addEventListener("submit", (event) => {
    event.preventDefault();
    if (recorder.state !== "idle" || state.draft || state.dirty || $("typed-answer").value) {
        notice("Finish or discard your unsent answer before creating an interview.");
        return;
    }
    void action(async () => {
        const session = await request("interviews/", {
            method: "POST", body: {
                job_role: $("job-role").value, interview_type: $("interview-type").value,
                difficulty: $("difficulty").value, duration_minutes: 15,
                question_count: Number($("question-count").value),
            },
        });
        chooseSession(session.id);
        await loadSessions();
    });
});
$("session-action").onclick = () => void action(() => request(
    `${sessionPath()}${state.detail.status === "paused" ? "resume" : "start"}/`, { method: "POST" },
));
$("read-question").onclick = () => {
    stopPrompt();
    const engine = window.speechSynthesis;
    const utterance = window.SpeechSynthesisUtterance;
    const voices = engine?.getVoices().filter((voice) => voice.localService) || [];
    const voice = voices.find((item) => item.lang.toLowerCase().startsWith("en")) || voices[0];
    if (!voice || !utterance) {
        notice("No on-device voice is available. Read the question or use hosted audio if configured.");
        return;
    }
    const prompt = new utterance(state.question.prompt);
    prompt.voice = voice;
    prompt.onerror = () => notice("Question playback stopped. The question remains available on screen.");
    engine.speak(prompt);
};
$("stop-speech").onclick = stopPrompt;
$("hosted-speech-consent").onchange = controls;
$("hosted-speech").onclick = () => void action(async () => {
    const blob = await request(`${questionPath()}speech/`, {
        method: "POST", audio: true,
        body: { consent: $("hosted-speech-consent").checked, policy_version: state.policy.policy_version },
    });
    stopPrompt();
    setPlayer("hosted-player", URL.createObjectURL(blob));
    await $("hosted-player").play();
}, { refresh: false });
$("recording-consent").onchange = () => {
    if (!$("recording-consent").checked && !state.draft) recordingError("");
    controls();
};
$("record-start").onclick = () => {
    recordingError("");
    stopPrompt();
    state.capture = { policyVersion: state.policy.policy_version, language: $("language").value };
    void recorder.start($("recording-consent").checked, {
        maxSeconds: state.policy.max_audio_seconds, maxBytes: state.policy.max_audio_bytes,
    });
};
$("record-pause").onclick = () => recorder.togglePause();
$("record-stop").onclick = () => recorder.stop();
$("record-retry").onclick = () => void action(async () => {
    const confirmed = state.voice?.status === "confirmed";
    if (state.voice) await request(voicePath(), { method: "DELETE" });
    state.voice = confirmed ? { ...state.voice, audio_url: null, transcript: "" } : null;
    state.draft = null;
    state.dirty = false;
    state.editRevision = 0;
    $("transcript").value = "";
    $("transcription-status").textContent = "";
    setPlayer("recorded-player", "");
    recorder.release();
}, { forRecording: true });
$("upload-audio").onclick = () => void action(async () => {
    const voice = await request(`${questionPath()}voice/`, {
        method: "POST", body: uploadForm(state.draft),
    });
    state.draft = null;
    showVoice(voice);
}, { forRecording: true });
$("transcript").oninput = () => {
    state.dirty = $("transcript").value.trim() !== state.voice?.transcript;
    if (!state.dirty && state.voice) state.editRevision = state.voice.revision;
    controls();
};
$("save-transcript").onclick = () => void action(async () => {
    const voice = await request(voicePath(), {
        method: "PATCH", body: { text: $("transcript").value.trim(), revision: state.editRevision },
    });
    state.dirty = false;
    showVoice(voice);
}, { forRecording: true });
$("confirm-transcript").onclick = () => void action(async () => {
    await request(`${voicePath()}confirm/`, { method: "POST", body: { revision: state.voice.revision } });
    showVoice({ ...state.voice, status: "confirmed" });
}, { forRecording: true });
$("text-form").addEventListener("submit", (event) => {
    event.preventDefault();
    void action(async () => {
        const answer = $("typed-answer").value.trim();
        if (!answer) return;
        await request(`${questionPath()}answers/`, { method: "POST", body: { text: answer } });
        $("typed-answer").value = "";
        notice("Answer submitted.");
    });
});

setInterval(() => {
    recorder.checkLimit();
    $("recording-timer").textContent = clockText(recorder.activeMilliseconds / 1000);
    if (state.detail) $("interview-clock").textContent = clockText(state.detail.status === "paused"
        ? state.detail.remaining_seconds : (state.endTime - performance.now()) / 1000);
}, 200);
setInterval(() => { void poll(); }, 2500);
window.addEventListener("online", () => { void poll(); });
window.addEventListener("pagehide", () => {
    recorder.release();
    stopPrompt();
    setPlayer("recorded-player", "");
});
void loadWorkspace();
