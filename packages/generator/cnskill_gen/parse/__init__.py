"""把各种格式的原始文件解析成按章节组织的 Document。"""
from __future__ import annotations

from pathlib import PurePosixPath

from ..models import Document
from .docx import parse_docx
from .epub import parse_epub
from .html import parse_html
from .pdf import parse_pdf
from .subtitle import parse_subtitle
from .text import parse_markdown, parse_text

SUPPORTED = (".pdf", ".epub", ".docx", ".html", ".htm", ".md", ".markdown", ".txt", ".srt", ".vtt")


class ParseError(ValueError):
    pass


def detect_kind(filename: str | None, content_type: str | None, data: bytes) -> str:
    ext = PurePosixPath(filename or "").suffix.lower()
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ext == ".pdf" or ctype == "application/pdf" or data[:5] == b"%PDF-":
        return "pdf"
    if ext == ".epub" or ctype == "application/epub+zip":
        return "epub"
    if ext == ".docx" or ctype.endswith("wordprocessingml.document"):
        return "docx"
    if ext in (".html", ".htm") or ctype in ("text/html", "application/xhtml+xml"):
        return "html"
    if ext in (".md", ".markdown") or ctype == "text/markdown":
        return "markdown"
    if ext in (".srt", ".vtt") or ctype in ("text/vtt", "application/x-subrip"):
        return "subtitle"
    if ext == ".txt" or ctype.startswith("text/"):
        head = data[:2048].lower()
        return "html" if b"<html" in head or b"<!doctype html" in head else "text"
    raise ParseError(f"不支持的文件类型：{filename or ctype or '未知'}（支持 {'、'.join(SUPPORTED)}）")


def decode_text(data: bytes) -> str:
    for enc in ("utf-8-sig", "gb18030", "big5"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def parse_bytes(data: bytes, *, filename: str | None = None, content_type: str | None = None, fallback_title: str = "未命名资料") -> Document:
    kind = detect_kind(filename, content_type, data)
    title = PurePosixPath(filename).stem if filename else fallback_title
    if kind == "pdf":
        doc = parse_pdf(data, title)
    elif kind == "epub":
        doc = parse_epub(data, title)
    elif kind == "docx":
        doc = parse_docx(data, title)
    elif kind == "html":
        doc = parse_html(decode_text(data), title)
    elif kind == "markdown":
        doc = parse_markdown(decode_text(data), title)
    elif kind == "subtitle":
        doc = parse_subtitle(decode_text(data), title)
    else:
        doc = parse_text(decode_text(data), title)
    doc.sections = [s for s in doc.sections if s.text.strip()]
    if not doc.sections:
        raise ParseError(f"没能从《{doc.title}》里提取到文字（扫描版 PDF 需要先做文字识别）")
    return doc
