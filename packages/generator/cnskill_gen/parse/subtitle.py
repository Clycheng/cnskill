"""字幕（SRT / VTT）：去掉序号和重复行，按时间切成小节，节名就是起始时间点。"""
from __future__ import annotations

import re

from ..models import Document, Section

_CUE = re.compile(r"^\s*(?:(\d+):)?(\d{1,2}):(\d{2})[.,]\d{1,3}\s*-->")
_TAG = re.compile(r"<[^>]+>|\{\\[^}]*\}")
SPAN_SECONDS = 120


def _stamp(seconds: int) -> str:
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def parse_subtitle(text: str, title: str) -> Document:
    cues: list[tuple[int, str]] = []
    # 每条字幕以空行分隔；时间行之前的内容（序号、WEBVTT 头、NOTE）都不要
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
        lines = block.split("\n")
        at = next((i for i, line in enumerate(lines) if _CUE.match(line)), None)
        if at is None:
            continue
        h, m, s = _CUE.match(lines[at]).groups()
        start = int(h or 0) * 3600 + int(m) * 60 + int(s)
        for line in lines[at + 1 :]:
            line = _TAG.sub("", line).strip()
            # 自动字幕常把上一行原样滚动重复一遍
            if line and not (cues and cues[-1][1] == line):
                cues.append((start, line))
    sections: list[Section] = []
    begin, buf = 0, []
    for start, line in cues:
        if buf and start - begin >= SPAN_SECONDS:
            sections.append(Section(title=_stamp(begin), text="\n".join(buf)))
            buf = []
        if not buf:
            begin = start
        buf.append(line)
    if buf:
        sections.append(Section(title=_stamp(begin), text="\n".join(buf)))
    return Document(title=title, sections=sections)
