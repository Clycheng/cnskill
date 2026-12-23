"""检查生成内容是否大段照抄资料原文：连续重合超过 150 个汉字（或约 100 个英文词）即不通过。"""
from __future__ import annotations

import re
from pathlib import Path

from ..models import Chunk

WINDOW = 20
MAX_RUN_CHARS = 150


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text)


def shingles_of(chunks: list[Chunk]) -> set[str]:
    found: set[str] = set()
    for c in chunks:
        t = _norm(c.text)
        found.update(t[i : i + WINDOW] for i in range(0, max(0, len(t) - WINDOW + 1)))
    return found


def cut_copies(text: str, shingles: set[str], limit: int = MAX_RUN_CHARS - 10) -> str:
    """连续照抄超过上限的部分截掉，用省略号代替；其余文字不动。"""
    at = [i for i, ch in enumerate(text) if not ch.isspace()]
    g = "".join(text[i] for i in at)
    copied = [False] * len(g)
    for i in range(len(g) - WINDOW + 1):
        if g[i : i + WINDOW] in shingles:
            copied[i : i + WINDOW] = [True] * WINDOW
    drop: list[tuple[int, int]] = []
    start = None
    for i, on in enumerate([*copied, False]):
        if on and start is None:
            start = i
        elif not on and start is not None:
            if i - start > limit:
                drop.append((at[start + limit], at[i - 1] + 1))
            start = None
    for a, b in reversed(drop):
        text = f"{text[:a].rstrip()}……{text[b:]}"
    return text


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
    shingles = shingles_of(chunks)
    if not shingles:
        return []
    errors = []
    for md in sorted(pkg.rglob("*.md")):
        n = longest_overlap(md.read_text(encoding="utf-8"), shingles)
        if n > MAX_RUN_CHARS:
            errors.append(f"{md.relative_to(pkg)} 有一段连续 {n} 个字符与资料原文相同，超过 {MAX_RUN_CHARS} 字的上限")
    return errors
