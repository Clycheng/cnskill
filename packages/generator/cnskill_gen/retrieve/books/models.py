from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from ...models import Document


class BookLead(BaseModel):
    """模型提出的候选书。只是线索，书目库里查不到就不算数。"""

    title: str
    author: str
    why: str = ""


class Rights(BaseModel):
    ok: bool
    basis: Literal["public_domain", "open_license", "author_published", "unknown"]
    evidence: str


class BookHit(BaseModel):
    """书目库里真实存在的一本书。parts 是全文地址，没有合法全文时为空。"""

    catalog: str
    title: str
    author: str = ""
    year: int | None = None
    page: str
    parts: list[str] = []
    subpages: str | None = None  # 列出分页的地址，选中后才查，免得给对方造成负担
    rights: Rights


class Found(BaseModel):
    title: str
    author: str
    page: str
    rights: Rights
    full_text: bool  # False 表示只是作者的公开材料，不是原书全文
    why: str = ""
    fetched_at: str
    content_hash: str
    document: Document

    @property
    def chars(self) -> int:
        return sum(len(s.text) for s in self.document.sections)


class Tried(BaseModel):
    title: str
    where: str
    reason: str
