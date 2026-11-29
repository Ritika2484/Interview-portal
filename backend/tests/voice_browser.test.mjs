import assert from "node:assert/strict";
import test from "node:test";

import {
    RecorderControl,
    newDraft,
    supportedFormat,
    uploadForm,
} from "../apps/voice/static/voice/recorder.mjs";

class BrowserRecorder {
    static isTypeSupported(format) {
        return format.startsWith("audio/webm");
    }

    constructor(stream, options) {
        this.mimeType = options.mimeType;
        this.stream = stream;
        this.state = "inactive";
    }

    start() { this.state = "recording"; }
    pause() { this.state = "paused"; }
    resume() { this.state = "recording"; }
    stop() {
        this.state = "inactive";
        this.onstop();
    }

    emit(size) {
        this.ondataavailable({ data: new Blob([new Uint8Array(size)]) });
    }
}

function browser(override = {}) {
    let time = 0;
    let microphoneRequests = 0;
    let microphoneStops = 0;
    const stream = { getTracks: () => [{ stop: () => { microphoneStops += 1; } }] };
    const errors = [];
    const states = [];
    const results = [];
    const recorder = new RecorderControl({
        Recorder: BrowserRecorder,
        mediaDevices: {
            getUserMedia: async () => {
                microphoneRequests += 1;
                return stream;
            },
        },
        clock: () => time,
        onChange: () => { states.push(recorder.state); },
        onDone: (blob) => { results.push(blob); },
        onError: (error) => { errors.push(error); },
        ...override,
    });
    return {
        recorder, states, errors, results, stream,
        setTime: (value) => { time = value; },
        micRequests: () => microphoneRequests, micStops: () => microphoneStops,
    };
}

const LIMITS = { maxSeconds: 120, maxBytes: 1024 };

test("consent is required before requesting any microphone stream", async () => {
    const ctx = browser();
    await ctx.recorder.start(false, LIMITS);
    assert.equal(ctx.micRequests(), 0);
    assert.match(ctx.errors[0], /Accept the recording policy/);
    assert.equal(ctx.recorder.state, "idle");
});

test("microphone denial leaves the recorder idle and exposes the text fallback", async () => {
    const ctx = browser({
        mediaDevices: {
            getUserMedia: async () => { throw new DOMException("denied", "NotAllowedError"); },
        },
    });
    await ctx.recorder.start(true, LIMITS);
    assert.deepEqual(ctx.states, ["requesting", "idle"]);
    assert.match(ctx.errors[0], /denied.*type your answer/);
    assert.equal(ctx.results.length, 0);
});

test("supported format negotiation and missing APIs", async () => {
    assert.equal(supportedFormat(BrowserRecorder), "audio/webm;codecs=opus");
    assert.equal(supportedFormat({ isTypeSupported: (format) => format === "audio/mp4" }), "audio/mp4");
    const ctx = browser({ Recorder: undefined });
    await ctx.recorder.start(true, LIMITS);
    assert.equal(ctx.micRequests(), 0);
    assert.match(ctx.errors[0], /unavailable.*type your answer/);
});

test("pause excludes elapsed time and stop releases the microphone", async () => {
    const ctx = browser();
    await ctx.recorder.start(true, LIMITS);
    ctx.recorder.recorder.emit(60);
    ctx.setTime(900);
    ctx.recorder.togglePause();
    ctx.setTime(5000);
    assert.equal(ctx.recorder.activeMilliseconds, 900);
    ctx.recorder.togglePause();
    ctx.recorder.recorder.emit(25);
    ctx.setTime(5600);
    ctx.recorder.stop();
    assert.equal(ctx.recorder.activeMilliseconds, 1500);
    assert.equal(ctx.results[0].size, 85);
    assert.equal(ctx.micStops(), 1);
});

test("recording timer stops long takes and rejects empty or oversized data", async () => {
    const timed = browser();
    await timed.recorder.start(true, { maxSeconds: 10, maxBytes: 30 });
    timed.recorder.recorder.emit(10);
    timed.setTime(9800);
    timed.recorder.checkLimit();
    assert.equal(timed.recorder.state, "idle");
    assert.equal(timed.results[0].size, 10);

    const empty = browser();
    await empty.recorder.start(true, LIMITS);
    empty.setTime(700);
    empty.recorder.stop();
    assert.match(empty.errors[0], /No usable audio/);

    const large = browser();
    await large.recorder.start(true, { maxSeconds: 10, maxBytes: 20 });
    large.setTime(700);
    large.recorder.recorder.emit(21);
    assert.match(large.errors[0], /upload limit/);
    assert.equal(large.results.length, 0);
});

test("a late microphone permission result stops its stream after leaving the turn", async () => {
    let resolve;
    const ctx = browser({ mediaDevices: { getUserMedia: () => new Promise((done) => { resolve = done; }) } });
    const pending = ctx.recorder.start(true, LIMITS);
    ctx.recorder.release();
    resolve(ctx.stream);
    await pending;
    assert.equal(ctx.micStops(), 1);
    assert.equal(ctx.recorder.state, "idle");
});

test("network retry preserves the recording, upload identity, consent and language", async () => {
    const blob = new Blob(["test audio"], { type: "audio/webm;codecs=opus" });
    const draft = newDraft(blob, "accepted-policy", "en", "stable-upload-id");
    const failedTransport = async () => { throw new TypeError("network interruption"); };
    await assert.rejects(() => failedTransport(uploadForm(draft)), /interruption/);
    const retry = uploadForm(draft);
    assert.equal(await retry.get("audio").text(), "test audio");
    assert.equal(retry.get("audio").name, "recording.webm");
    assert.equal(retry.get("upload_id"), "stable-upload-id");
    assert.equal(retry.get("consent"), "true");
    assert.equal(retry.get("language"), "en");
    assert.equal(retry.get("policy_version"), "accepted-policy");
});
