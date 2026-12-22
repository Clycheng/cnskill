"""按网址或内容哈希缓存抓取结果，避免重复下载。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FetchCache:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _key(self, url: str) -> Path:
        return self.root / hashlib.sha256(url.encode()).hexdigest()

    def get(self, url: str) -> tuple[bytes, dict] | None:
        base = self._key(url)
        body, meta = base.with_suffix(".bin"), base.with_suffix(".json")
        if body.is_file() and meta.is_file():
            return body.read_bytes(), json.loads(meta.read_text(encoding="utf-8"))
        return None

    def put(self, url: str, data: bytes, meta: dict) -> None:
        base = self._key(url)
        base.with_suffix(".bin").write_bytes(data)
        base.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
