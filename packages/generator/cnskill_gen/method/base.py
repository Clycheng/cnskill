from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cached_property
from itertools import groupby
from pathlib import Path
from typing import Iterable, Literal

from ..distill import batches, normalize
from ..engine.runner import Context
from ..engine.store import Artifact, Violation, digest
from ..models import Chunk
from ..validate.copyright import shingles_of

CANGJIE = Path(__file__).parent.parent / "cangjie"
HIGH = ("critical", "high")
STYLE = "全部用简体中文写，句子短，用普通人看得懂的话；术语保留原文并附中文。引用编号只能用给出的编号，不要自己编。"


@dataclass
class Corpus:
    """全部资料。节编号由代码按原顺序生成，例如 S01#03。"""

    chunks: list[Chunk]

    @cached_property
    def by_id(self) -> dict[str, Chunk]:
        return {c.id: c for c in self.chunks}

    @cached_property
    def section_of(self) -> dict[str, str]:
        out, last, n = {}, None, 0
        for c in self.chunks:
            if last is None or c.source_id != last.source_id:
                n = 1
            elif c.section != last.section:
                n += 1
            out[c.id], last = f"{c.source_id}#{n:02d}", c
        return out

    @cached_property
    def titles(self) -> dict[str, str]:
        return {self.section_of[c.id]: c.section for c in self.chunks}

    @cached_property
    def shingles(self) -> set[str]:
        return shingles_of(self.chunks)

    def render(self, chunks: Iterable[Chunk]) -> str:
        parts, last = [], None
        for c in chunks:
            sec = self.section_of[c.id]
            head = f"=== 节 {sec}《{c.section}》===\n" if sec != last else ""
            parts.append(f"{head}[{c.id}]\n{c.text}")
            last = sec
        return "\n\n".join(parts)

    def locate(self, quote: str, near: Iterable[str] = ()) -> str | None:
        """找引文真正所在的块：先看指定的，再看全部。太短的引文只认指定的块。"""
        q = normalize(quote)
        if not q:
            return None
        hit = next((i for i in near if i in self.by_id and q in normalize(self.by_id[i].text)), None)
        return hit or (next((c.id for c in self.chunks if q in normalize(c.text)), None) if len(q) >= 12 else None)


def split(chunks: list[Chunk], limit: int) -> list[list[Chunk]]:
    """分批，一批只放一份资料。混在一起时，模型常在换资料的地方停笔，后面的就漏读了。"""
    return [b for _, group in groupby(chunks, key=lambda c: c.source_id) for b in batches(list(group), limit)]


def corpus(ctx: Context) -> Corpus:
    return ctx.config["corpus"]


def text_hash(chunks: Iterable[Chunk]) -> str:
    return digest([(c.id, c.text) for c in chunks])


def source_of(chunk_id: str) -> str:
    return chunk_id.split("-")[0]


def data(artifacts: dict[str, Artifact]) -> dict[str, dict]:
    return {k: a.data for k, a in artifacts.items()}


def slim(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[:limit] + "…"


class MethodStage:
    """各阶段的公共默认值。exhausted 是退回次数用完后怎么办。"""

    name = ""
    version = "1"
    needs: tuple[str, ...] = ()
    max_redo = 2
    exhausted: Literal["low", "high", "stop"] = "stop"

    def severity(self, ctx: Context, violation: Violation) -> Literal["low", "high", "stop"]:
        return self.exhausted
