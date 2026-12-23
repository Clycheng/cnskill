"""把文档切成适合送进模型的块，并按和需求的相关度挑选。"""
from __future__ import annotations

import re
from collections import Counter

from .models import Chunk, Source

CHUNK_CHARS = 1800


def chunk_source(source: Source, size: int = CHUNK_CHARS) -> list[Chunk]:
    assert source.document is not None
    chunks: list[Chunk] = []
    n = 0
    for section in source.document.sections:
        paras = [p.strip() for p in re.split(r"\n\s*\n|\n", section.text) if p.strip()]
        buf = ""
        for p in paras:
            while len(p) > size:  # 超长段落硬切
                head, p = p[:size], p[size:]
                if buf:
                    n += 1
                    chunks.append(Chunk(id=f"{source.id}-c{n:03d}", source_id=source.id, section=section.title, text=buf))
                    buf = ""
                n += 1
                chunks.append(Chunk(id=f"{source.id}-c{n:03d}", source_id=source.id, section=section.title, text=head))
            if len(buf) + len(p) + 1 > size and buf:
                n += 1
                chunks.append(Chunk(id=f"{source.id}-c{n:03d}", source_id=source.id, section=section.title, text=buf))
                buf = ""
            buf = f"{buf}\n{p}" if buf else p
        if buf:
            n += 1
            chunks.append(Chunk(id=f"{source.id}-c{n:03d}", source_id=source.id, section=section.title, text=buf))
    return chunks


def _terms(text: str) -> Counter:
    text = text.lower()
    cjk = re.findall(r"[\u4e00-\u9fff]", text)
    bigrams = ["".join(cjk[i : i + 2]) for i in range(len(cjk) - 1)]
    words = re.findall(r"[a-z][a-z0-9]{2,}", text)
    return Counter(bigrams + words)


def with_neighbors(picked: list[Chunk], chunks: list[Chunk]) -> list[Chunk]:
    """补上每块前后相邻的同来源块，避免断章取义；结果按原顺序、不重复。"""
    index = {c.id: i for i, c in enumerate(chunks)}
    keep: set[int] = set()
    for c in picked:
        i = index[c.id]
        keep.update(j for j in (i - 1, i, i + 1) if 0 <= j < len(chunks) and chunks[j].source_id == c.source_id)
    return [chunks[i] for i in sorted(keep)]


def search_chunks(chunks: list[Chunk], query: str, limit: int) -> list[Chunk]:
    """只按相关度取前几块，不保证每个来源都有；没有任何重合就返回空。"""
    q = _terms(query)
    scored = []
    for i, c in enumerate(chunks):
        t = _terms(c.text)
        overlap = sum(min(v, t[k]) for k, v in q.items())
        if overlap:
            scored.append((overlap / (1 + len(c.text) / 2000), -i))
    return [chunks[-i] for _, i in sorted(scored, reverse=True)[:limit]]


def select_chunks(chunks: list[Chunk], query: str, limit: int) -> list[Chunk]:
    """按与需求的词项重合度挑前 limit 块；保证每个来源至少有一块，结果按原顺序排列。"""
    if len(chunks) <= limit:
        return chunks
    q = _terms(query)
    scored = []
    for idx, c in enumerate(chunks):
        t = _terms(c.text)
        overlap = sum(min(v, t[k]) for k, v in q.items())
        scored.append((overlap / (1 + len(c.text) / 2000), idx))
    picked: set[int] = set()
    for sid in dict.fromkeys(c.source_id for c in chunks):
        best = max((s for s in scored if chunks[s[1]].source_id == sid), default=None)
        if best:
            picked.add(best[1])
    for _, idx in sorted(scored, reverse=True):
        if len(picked) >= limit:
            break
        picked.add(idx)
    return [chunks[i] for i in sorted(picked)]
