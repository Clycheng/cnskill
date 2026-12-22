"""检查生成内容是否大段照抄资料原文：连续重合超过 150 个汉字（或约 100 个英文词）即不通过。"""
from __future__ import annotations

import re
from pathlib import Path

from ..models import Chunk

WINDOW = 20
MAX_RUN_CHARS = 150


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text)


def longest_overlap(generated: str, shingles: set[str]) -> int:
    g = _norm(generated)
    best = run = 0
    i = 0
    while i + WINDOW <= len(g):
        if g[i : i + WINDOW] in shingles:
            run = run + 1 if run else WINDOW
            best = max(best, run)
        else:
            run = 0
        i += 1
    return best


def check_copying(pkg: Path, chunks: list[Chunk]) -> list[str]:
    shingles: set[str] = set()
    for c in chunks:
        t = _norm(c.text)
        shingles.update(t[i : i + WINDOW] for i in range(0, max(0, len(t) - WINDOW + 1)))
    if not shingles:
        return []
    errors = []
    for md in sorted(pkg.rglob("*.md")):
        n = longest_overlap(md.read_text(encoding="utf-8"), shingles)
        if n > MAX_RUN_CHARS:
            errors.append(f"{md.relative_to(pkg)} 有一段连续 {n} 个字符与资料原文相同，超过 {MAX_RUN_CHARS} 字的上限")
    return errors
