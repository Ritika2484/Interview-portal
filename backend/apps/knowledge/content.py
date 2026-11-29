import re
import unicodedata
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from langchain_text_splitters import RecursiveCharacterTextSplitter

from apps.resumes.documents import DocumentError, extract_text, identify

MAX_SOURCE_BYTES = 96_000
HEADING = re.compile(r"^ {0,3}#{1,6}\s+(.{1,160}?)\s*#*\s*$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def token_bound(text):
    """Conservative Byte-level BPE token upper bound, without network assets."""
    return len(text.encode("utf-8"))


def chunk_config():
    size, overlap = settings.RAG_CHUNK_TOKENS, settings.RAG_CHUNK_OVERLAP
    if not 256 <= size <= 4096 or not 0 <= overlap <= size // 3:
        raise ImproperlyConfigured("Invalid RAG chunk size or overlap.")
    return size, overlap


def normalize(text):
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))
    text = "".join(
        character
        for character in text
        if character in "\n\t" or unicodedata.category(character) not in {"Cc", "Cf", "Cs"}
    )
    text = "\n".join(line.rstrip() for line in text.splitlines()).strip()
    if not text or token_bound(text) > MAX_SOURCE_BYTES:
        raise DocumentError("EMPTY_OR_OVERSIZED_KNOWLEDGE")
    return re.sub(r"\n{3,}", "\n\n", text)


def read_source(path):
    path = Path(path)
    with path.open("rb") as source:
        raw = source.read(10 * 1024 * 1024 + 1)
    if path.suffix.lower() in {".txt", ".md"}:
        try:
            return normalize(raw.decode("utf-8-sig"))
        except UnicodeError:
            raise DocumentError("INVALID_KNOWLEDGE_ENCODING") from None
    return normalize(extract_text(raw, identify(raw, path.name)))


def sections(text):
    heading, lines, fence = "Overview", [], ""
    for line in text.splitlines():
        marker = FENCE.match(line)
        if marker:
            token = marker[1]
            if not fence:
                fence = token
            elif token.startswith(fence) and not line[marker.end() :].strip():
                fence = ""
        match = HEADING.match(line) if not fence else None
        if match:
            yield heading, "\n".join(lines)
            heading, lines = match[1], []
        else:
            lines.append(line)
    yield heading, "\n".join(lines)


def split_source(text):
    size, overlap = chunk_config()
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=size,
        chunk_overlap=overlap,
        length_function=token_bound,
        separators=["\n\n", "\n", " ", ""],
    )
    for heading, body in sections(text):
        for part in splitter.split_text(body):
            yield heading, part
