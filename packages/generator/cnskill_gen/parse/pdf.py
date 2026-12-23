from __future__ import annotations

import io
import logging

from pypdf import PdfReader

from ..models import Document, Section

logging.getLogger("pypdf").setLevel(logging.CRITICAL)  # 字体警告逐字刷屏，对取文字没有影响
PAGES_PER_SECTION = 5


def parse_pdf(data: bytes, title: str) -> Document:
    reader = PdfReader(io.BytesIO(data))
    meta = reader.metadata or {}
    doc_title = (getattr(meta, "title", None) or "").strip() or title
    author = (getattr(meta, "author", None) or "").strip() or None
    pages = [(page.extract_text() or "").strip() for page in reader.pages]
    # 优先用书签做章节；没有书签就每 5 页一节
    sections: list[Section] = []
    try:
        outline = [(item.title, reader.get_destination_page_number(item)) for item in reader.outline if hasattr(item, "title")]
    except Exception:  # 书签结构异常时退回按页切分
        outline = []
    if len(outline) >= 2:
        outline.sort(key=lambda x: x[1])
        for i, (name, start) in enumerate(outline):
            end = outline[i + 1][1] if i + 1 < len(outline) else len(pages)
            sections.append(Section(title=name.strip() or f"第 {start + 1} 页起", text="\n".join(pages[start:end])))
    else:
        for start in range(0, len(pages), PAGES_PER_SECTION):
            end = min(start + PAGES_PER_SECTION, len(pages))
            sections.append(Section(title=f"第 {start + 1}–{end} 页", text="\n".join(pages[start:end])))
    return Document(title=doc_title, author=author, sections=sections)
