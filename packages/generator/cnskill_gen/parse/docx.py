from __future__ import annotations

import io
import zipfile
import xml.etree.ElementTree as ET

from ..models import Document, Section

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def parse_docx(data: bytes, title: str) -> Document:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    sections: list[Section] = []
    current, buf = "正文", []
    for para in root.iter(f"{W}p"):
        text = "".join(t.text or "" for t in para.iter(f"{W}t")).strip()
        if not text:
            continue
        style = para.find(f"{W}pPr/{W}pStyle")
        style_name = (style.attrib.get(f"{W}val", "") if style is not None else "").lower()
        if style_name.startswith("heading") or style_name.startswith("title") or style_name in {"1", "2", "3"}:
            if buf:
                sections.append(Section(title=current, text="\n".join(buf)))
            current, buf = text[:60], []
        else:
            buf.append(text)
    if buf:
        sections.append(Section(title=current, text="\n".join(buf)))
    return Document(title=title, sections=sections)
