const FORMATS = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"];

export function supportedFormat(Recorder) {
    return FORMATS.find((format) => Recorder?.isTypeSupported?.(format)) || "";
}

export function newDraft(blob, policyVersion, language, uploadId = crypto.randomUUID()) {
    return { blob, policyVersion, language, uploadId };
}

export function uploadForm(draft) {
    const extension = { "audio/webm": "webm", "audio/mp4": "m4a", "audio/ogg": "ogg" };
    const form = new FormData();
    form.append("audio", draft.blob, `recording.${extension[draft.blob.type.split(";")[0]]}`);
    form.append("upload_id", draft.uploadId);
    form.append("policy_version", draft.policyVersion);
    form.append("language", draft.language);
    form.append("consent", "true");
    return form;
}

export class RecorderControl {
    constructor({ mediaDevices, Recorder, clock, onChange, onDone, onError }) {
        Object.assign(this, { mediaDevices, Recorder, clock, onChange, onDone, onError });
        this.format = supportedFormat(Recorder);
        this.state = "idle";
        this.generation = 0;
        this.elapsed = 0;
    }

    setState(state) {
        this.state = state;
        this.onChange();
    }

    get activeMilliseconds() {
        return this.elapsed + (this.state === "recording" ? this.clock() - this.started : 0);
    }

    get supported() {
        return Boolean(this.format && this.mediaDevices?.getUserMedia);
    }

    async start(consent, limits) {
        if (!consent) {
            this.onError("Accept the recording policy before using your microphone.");
            return;
        }
        if (this.state !== "idle") return;
        if (!this.supported) {
            this.onError("Microphone recording is unavailable in this browser. You can type your answer.");
            return;
        }
        const generation = ++this.generation;
        this.elapsed = 0;
        this.setState("requesting");
        try {
            const stream = await this.mediaDevices.getUserMedia({ audio: true, video: false });
            if (generation !== this.generation) {
                stream.getTracks().forEach((track) => track.stop());
                return;
            }
            this.stream = stream;
            const recorder = new this.Recorder(stream, { mimeType: this.format });
            this.recorder = recorder;
            this.limits = limits;
            const chunks = [];
            let size = 0;
            let overflow = false;
            recorder.ondataavailable = ({ data }) => {
                if (generation !== this.generation || !data?.size) return;
                size += data.size;
                if (size > limits.maxBytes) {
                    overflow = true;
                    this.stop();
                } else {
                    chunks.push(data);
                }
            };
            recorder.onerror = () => {
                if (generation !== this.generation) return;
                this.release();
                this.onError("The microphone stopped unexpectedly. Record again or type your answer.");
            };
            recorder.onstop = () => {
                if (generation !== this.generation) return;
                this.elapsed = this.activeMilliseconds;
                this.stopTracks();
                this.recorder = null;
                const blob = new Blob(chunks, { type: recorder.mimeType || this.format });
                this.setState("idle");
                if (overflow) {
                    this.onError("The recording reached the upload limit. Record a shorter answer or type it.");
                } else if (!blob.size || this.elapsed < 250) {
                    this.onError("No usable audio was captured. Record again or type your answer.");
                } else {
                    this.onDone(blob);
                }
            };
            recorder.start(500);
            this.started = this.clock();
            this.setState("recording");
        } catch (error) {
            if (generation !== this.generation) return;
            this.stopTracks();
            this.recorder = null;
            this.setState("idle");
            const denied = ["NotAllowedError", "PermissionDeniedError", "SecurityError"].includes(error.name);
            this.onError(denied
                ? "Microphone access was denied. Change the site permission or type your answer."
                : "The microphone could not start. Check the device or type your answer.");
        }
    }

    togglePause() {
        if (this.state === "recording") {
            this.recorder.pause();
            this.elapsed = this.activeMilliseconds;
            this.setState("paused");
        } else if (this.state === "paused") {
            this.recorder.resume();
            this.started = this.clock();
            this.setState("recording");
        }
    }

    checkLimit() {
        if (this.state === "recording" && this.activeMilliseconds >= this.limits.maxSeconds * 1000 - 250) {
            this.stop();
        }
    }

    stop() {
        if (!["recording", "paused"].includes(this.state)) return;
        this.elapsed = this.activeMilliseconds;
        this.setState("stopping");
        if (this.recorder.state !== "inactive") this.recorder.stop();
    }

    stopTracks() {
        this.stream?.getTracks().forEach((track) => track.stop());
        this.stream = null;
    }

    release() {
        this.generation += 1;
        if (this.recorder && this.recorder.state !== "inactive") this.recorder.stop();
        this.recorder = null;
        this.stopTracks();
        this.elapsed = 0;
        this.setState("idle");
    }
}
