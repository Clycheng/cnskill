from __future__ import annotations

import re

from ..models import Document, Section

_HEADING = re.compile(r"^(#{1,3})\s+(.+?)\s*#*\s*$")
_CN_HEADING = re.compile(r"^\s*(第[一二三四五六七八九十百零〇\d]+[章节讲部篇回]|[一二三四五六七八九十]+、|\d+(\.\d+)*[\s、.])\s*\S.{0,40}$")


def parse_markdown(text: str, title: str) -> Document:
    sections: list[Section] = []
    current_title, buf = "开头", []
    doc_title = title
    for line in text.splitlines():
        m = _HEADING.match(line)
        if m:
            if buf:
                sections.append(Section(title=current_title, text="\n".join(buf).strip()))
            current_title, buf = m.group(2).strip(), []
            if m.group(1) == "#" and doc_title == title and not sections:
                doc_title = current_title
            continue
        buf.append(line)
    if buf:
        sections.append(Section(title=current_title, text="\n".join(buf).strip()))
    return Document(title=doc_title, sections=sections)


def parse_text(text: str, title: str) -> Document:
    """纯文本：识别“第 X 章”“一、”这类标题；识别不到就整篇作为一节。"""
    sections: list[Section] = []
    current_title, buf = "正文", []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and len(stripped) <= 40 and _CN_HEADING.match(stripped):
            if "".join(buf).strip():
                sections.append(Section(title=current_title, text="\n".join(buf).strip()))
            current_title, buf = stripped, []
            continue
        buf.append(line)
    if "".join(buf).strip():
        sections.append(Section(title=current_title, text="\n".join(buf).strip()))
    return Document(title=title, sections=sections)
