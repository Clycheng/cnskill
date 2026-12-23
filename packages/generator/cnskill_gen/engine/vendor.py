"""随附的仓颉文件：锁定版本，任何改动都能发现。
更新仓颉后先复核 rules.yaml，再运行 python -m cnskill_gen.engine.vendor 重写 VERSION.json。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).parent.parent / "cangjie"
VERSION = "2.5.0"


def digests() -> dict[str, str]:
    files = (p for p in ROOT.rglob("*") if p.is_file() and p.name not in ("VERSION.json", "README.md") and "__pycache__" not in p.parts)
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(files)}


def recorded() -> dict:
    return json.loads((ROOT / "VERSION.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    (ROOT / "VERSION.json").write_text(json.dumps({"version": VERSION, "files": digests()}, indent=2) + "\n", encoding="utf-8")
