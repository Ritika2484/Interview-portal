from io import BytesIO
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile

import pymupdf
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from lxml import etree

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_TEXT = 50_000
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"


class DocumentError(ValueError):
    pass


def identify(data, name):
    if not data:
        raise DocumentError("EMPTY_FILE")
    if len(data) > MAX_FILE_BYTES:
        raise DocumentError("FILE_TOO_LARGE")
    if data.startswith(b"%PDF-") and name.lower().endswith(".pdf"):
        return "pdf"
    if data.startswith(b"PK\x03\x04") and name.lower().endswith(".docx"):
        return "docx"
    raise DocumentError("UNSUPPORTED_FILE_TYPE")


def pdf_lines(data):
    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        if pdf.needs_pass or pdf.is_encrypted:
            raise DocumentError("ENCRYPTED_DOCUMENT")
        if pdf.is_repaired or not pdf.page_count:
            raise DocumentError("CORRUPT_DOCUMENT")
        if pdf.page_count > 50:
            raise DocumentError("DOCUMENT_LIMIT_EXCEEDED")
        images = False
        found_text = False
        for page in pdf:
            text = page.get_text(sort=True)
            found_text |= bool(text.strip())
            images |= bool(page.get_images()) or bool(
                page.get_image_info() if not text.strip() else []
            )
            yield text
        if images and not found_text:
            raise DocumentError("SCANNED_DOCUMENT")


def validate_docx(data):
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        names = [entry.filename for entry in entries]
        if len(entries) > 512 or sum(item.file_size for item in entries) > 32 * 1024 * 1024:
            raise DocumentError("DOCUMENT_LIMIT_EXCEEDED")
        if len(names) != len(set(names)) or not {
            "[Content_Types].xml",
            "word/document.xml",
        }.issubset(names):
            raise DocumentError("CORRUPT_DOCUMENT")
        for entry in entries:
            name = entry.filename.lower()
            path = PurePosixPath(name)
            if (
                path.is_absolute()
                or ".." in path.parts
                or "\\" in name
                or entry.flag_bits & 1
                or "vbaproject" in name
                or name.startswith(("word/embeddings/", "word/activex/"))
            ):
                raise DocumentError("UNSUPPORTED_DOCUMENT_STRUCTURE")
            if name.endswith((".xml", ".rels")):
                if entry.file_size > 4 * 1024 * 1024:
                    raise DocumentError("DOCUMENT_LIMIT_EXCEEDED")
                xml = etree.fromstring(
                    archive.read(entry),
                    parser=etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False),
                )
                if xml.getroottree().docinfo.doctype:
                    raise DocumentError("UNSUPPORTED_DOCUMENT_STRUCTURE")
                if name == "[content_types].xml" and not any(
                    child.get("PartName") == "/word/document.xml"
                    and child.get("ContentType") == DOCX_TYPE
                    for child in xml
                ):
                    raise DocumentError("UNSUPPORTED_FILE_TYPE")


def docx_lines(data):
    validate_docx(data)
    document = Document(BytesIO(data))
    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            yield block.text
        elif isinstance(block, Table):
            for row in block.rows:
                for cell in row.cells:
                    yield cell.text


def extract_text(data, file_type):
    try:
        blocks = pdf_lines(data) if file_type == "pdf" else docx_lines(data)
        lines, length = [], 0
        for block in blocks:
            for line in block.splitlines():
                cleaned = " ".join(line.replace("\x00", " ").split())
                if not cleaned:
                    continue
                length += len(cleaned) + 1
                if length > MAX_TEXT:
                    raise DocumentError("DOCUMENT_LIMIT_EXCEEDED")
                lines.append(cleaned)
        if not lines:
            raise DocumentError("EMPTY_DOCUMENT")
        return "\n".join(lines)
    except DocumentError:
        raise
    except (
        ValueError,
        RuntimeError,
        BadZipFile,
        OSError,
        etree.XMLSyntaxError,
        KeyError,
        NotImplementedError,
        AssertionError,
    ) as exc:
        raise DocumentError("CORRUPT_DOCUMENT") from exc
