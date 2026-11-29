import io
import json
import re
import subprocess
import sys
import wave
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

import numpy as np

FORMATS = {
    "audio/webm": ("matroska", "opus", "webm"),
    "audio/ogg": ("ogg", "opus", "ogg"),
    "audio/mp4": ("mov", "aac", "m4a"),
    "audio/wav": ("wav", "pcm_s16le", "wav"),
}
SAMPLE_RATE = 16_000


class AudioError(ValueError):
    pass


def identify(data, declared):
    mime = declared.partition(";")[0].strip().lower()
    mime = {"audio/x-wav": "audio/wav", "audio/wave": "audio/wav"}.get(mime, mime)
    if not data:
        raise AudioError("AUDIO_EMPTY")
    detected = ""
    if data.startswith(b"\x1a\x45\xdf\xa3") and b"\x42\x82\x84webm" in data[:128]:
        detected = "audio/webm"
    elif data.startswith(b"OggS"):
        detected = "audio/ogg"
    elif data[4:8] == b"ftyp":
        detected = "audio/mp4"
    elif data.startswith(b"RIFF") and data[8:12] == b"WAVE":
        detected = "audio/wav"
    if not detected or detected != mime:
        raise AudioError("AUDIO_FORMAT_UNSUPPORTED")
    return detected


def run_binary(program, arguments, timeout, **process_options):
    try:
        result = subprocess.run(
            [program, "-v", "error", "-max_alloc", "33554432", *arguments],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=timeout,
            **process_options,
        )
    except FileNotFoundError:
        raise AudioError("AUDIO_DECODER_UNAVAILABLE") from None
    except subprocess.TimeoutExpired:
        raise AudioError("AUDIO_DECODE_TIMEOUT") from None
    if result.returncode:
        raise AudioError("AUDIO_MALFORMED")
    return result.stdout


@contextmanager
def media_input(data, extension):
    if sys.platform == "linux":
        # FFmpeg can seek MP4 without creating a named file that survives a worker kill.
        with TemporaryFile() as source:
            source.write(data)
            source.flush()
            source.seek(0)
            yield f"/proc/self/fd/{source.fileno()}", {"pass_fds": (source.fileno(),)}
        return
    with TemporaryDirectory(prefix="interview-audio-") as directory:
        path = Path(directory) / f"recording.{extension}"
        path.write_bytes(data)
        yield str(path), {}


def decode_audio(data, mime, max_seconds):
    demuxer, codec, extension = FORMATS[mime]
    with media_input(data, extension) as (path, process_options):
        # Force an audio container and disable remote protocols and external MP4 track references.
        arguments = [
            "-protocol_whitelist",
            "file,pipe",
            "-max_streams",
            "2",
            "-probesize",
            "1048576",
            "-analyzeduration",
            "3000000",
            "-f",
            demuxer,
        ]
        if mime == "audio/mp4":
            arguments += ["-enable_drefs", "0"]
        streams = run_binary(
            "ffprobe",
            [
                *arguments,
                "-show_entries",
                "stream=codec_type,codec_name,channels,sample_rate",
                "-of",
                "json",
                path,
            ],
            8,
            **process_options,
        )
        try:
            rows = json.loads(streams)["streams"]
            compatible = (
                len(rows) == 1
                and rows[0]["codec_type"] == "audio"
                and rows[0]["codec_name"] == codec
                and 1 <= rows[0]["channels"] <= 2
                and 8_000 <= int(rows[0]["sample_rate"]) <= 96_000
            )
        except (ValueError, TypeError, KeyError):
            compatible = False
        if not compatible:
            raise AudioError("AUDIO_CODEC_UNSUPPORTED")
        pcm = run_binary(
            "ffmpeg",
            [
                "-nostdin",
                "-xerror",
                "-err_detect",
                "explode",
                "-threads",
                "1",
                "-filter_threads",
                "1",
                *arguments,
                "-i",
                path,
                "-map",
                "0:a:0",
                "-t",
                str(max_seconds + 1),
                "-ac",
                "1",
                "-ar",
                str(SAMPLE_RATE),
                "-f",
                "s16le",
                "pipe:1",
            ],
            12,
            **process_options,
        )
    samples = np.frombuffer(pcm, dtype="<i2")
    if len(samples) > max_seconds * SAMPLE_RATE:
        raise AudioError("AUDIO_TOO_LONG")
    if len(samples) < SAMPLE_RATE // 4 or not np.any(samples):
        raise AudioError("AUDIO_EMPTY")
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        audio.writeframes(pcm)
    return output.getvalue(), round(len(samples) * 1000 / SAMPLE_RATE)


WORDS = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*", re.UNICODE)
FILLERS = {"um", "umm", "uh", "uhh", "erm"}


def speech_metrics(transcript, duration_ms, language):
    words = WORDS.findall(transcript.lower())
    if not words or not duration_ms:
        return None
    fillers = sum(word in FILLERS for word in words) if language == "en" else None
    return {
        "duration_seconds": round(duration_ms / 1000, 2),
        "approximate_words_per_minute": round(len(words) * 60_000 / duration_ms),
        "filler_words_per_100": round(100 * fillers / len(words), 1)
        if fillers is not None
        else None,
    }
