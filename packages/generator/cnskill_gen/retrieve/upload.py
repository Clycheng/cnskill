from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from . import RawDoc


def load_upload(path: Path, original_name: str) -> RawDoc:
    return RawDoc(
        data=path.read_bytes(),
        kind="upload",
        filename=original_name,
        fetched_at=datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds"),
    )
