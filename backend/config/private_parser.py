"""A bounded Unix socket protocol for isolated candidate file parsing."""

import json
import os
import re
import socket
import socketserver
import struct
import sys
from pathlib import Path

from apps.resumes.documents import DocumentError, extract_text
from apps.voice.audio import FORMATS, AudioError, decode_audio

SOCKET_PATH = "/run/private-parser/parser.sock"
MAX_INPUT = 10 * 1024 * 1024
MAX_OUTPUT = 10 * 1024 * 1024
MAX_HEADER = 512
LENGTH = struct.Struct("!II")
ERROR_CODE = re.compile(r"[A-Z][A-Z0-9_]{2,63}")


class ParserUnavailable(Exception):
    pass


def read_packet(stream, limit):
    try:
        header_size, body_size = LENGTH.unpack(stream.read(LENGTH.size))
    except struct.error as exc:
        raise ParserUnavailable from exc
    if not 0 < header_size <= MAX_HEADER or body_size > limit:
        raise ParserUnavailable
    header = json.loads(stream.read(header_size))
    body = stream.read(body_size)
    if not isinstance(header, dict) or len(body) != body_size:
        raise ParserUnavailable
    return header, body


def write_packet(stream, header, body):
    encoded = json.dumps(header).encode("ascii")
    stream.write(LENGTH.pack(len(encoded), len(body)))
    stream.write(encoded)
    stream.write(body)
    stream.flush()


def parse_at(path, data, *, kind, format_name, max_seconds=None):
    if len(data) > MAX_INPUT:
        raise ParserUnavailable
    try:
        with socket.socket(socket.AF_UNIX) as channel:
            channel.settimeout(35)
            channel.connect(path)
            with channel.makefile("rwb") as stream:
                write_packet(
                    stream,
                    {"kind": kind, "format_name": format_name, "max_seconds": max_seconds},
                    data,
                )
                header, body = read_packet(stream, MAX_OUTPUT)
        if code := header.get("error"):
            if not isinstance(code, str) or not ERROR_CODE.fullmatch(code):
                raise ParserUnavailable
            raise (DocumentError if kind == "resume" else AudioError)(code)
        if kind == "resume":
            return body.decode("utf-8")
        duration_ms = header.get("duration_ms")
        if type(duration_ms) is not int or not 0 < duration_ms <= max_seconds * 1000:
            raise ParserUnavailable
        return body, duration_ms
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ParserUnavailable from exc


class RequestHandler(socketserver.StreamRequestHandler):
    timeout = 25

    def handle(self):
        try:
            header, body = read_packet(self.rfile, MAX_INPUT)
            kind, format_name = header.get("kind"), header.get("format_name")
            max_seconds = header.get("max_seconds")
            if kind == "resume" and format_name in ("pdf", "docx") and max_seconds is None:
                write_packet(self.wfile, {}, extract_text(body, format_name).encode())
            elif (
                kind == "audio"
                and isinstance(format_name, str)
                and format_name in FORMATS
                and type(max_seconds) is int
                and 1 <= max_seconds <= 300
            ):
                audio, duration = decode_audio(body, format_name, max_seconds)
                write_packet(self.wfile, {"duration_ms": duration}, audio)
        except (DocumentError, AudioError) as exc:
            if ERROR_CODE.fullmatch(str(exc)):
                write_packet(self.wfile, {"error": str(exc)}, b"")
        except (ParserUnavailable, ValueError, OSError):
            return


def serve():
    import resource
    import signal

    class ParserServer(socketserver.ForkingMixIn, socketserver.UnixStreamServer):
        max_children = 2
        request_queue_size = 2

        def finish_request(self, request, client_address):
            # A crash or timeout closes only the connection associated with this child.
            signal.alarm(30)
            resource.setrlimit(resource.RLIMIT_CPU, (22, 25))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            super().finish_request(request, client_address)

    Path(SOCKET_PATH).unlink(missing_ok=True)
    os.umask(0o177)
    with ParserServer(SOCKET_PATH, RequestHandler) as server:
        server.serve_forever()


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(2)
            client.connect(SOCKET_PATH)
    else:
        serve()
