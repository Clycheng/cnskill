"""知识源获取：上传文件、指定网址、Web 搜索。"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class RawDoc:
    """抓取或上传得到的原始文件，尚未解析。"""

    data: bytes
    kind: str  # upload / url / search
    filename: str | None = None
    content_type: str | None = None
    url: str | None = None
    title_hint: str | None = None
    fetched_at: str = ""
