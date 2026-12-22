"""导出：完整 zip、Claude Code skill 目录、OpenAI tools 定义。"""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

CLAUDE_EXCLUDE = {"manifest.json", "tests/cases.json", "tests/expected.json"}


def _zip(pkg: Path, root: str, include=lambda rel: True) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(pkg.rglob("*")):
            rel = p.relative_to(pkg).as_posix()
            if p.is_file() and include(rel):
                z.write(p, f"{root}/{rel}")
    return buf.getvalue()


def export_zip(pkg: Path, slug: str) -> bytes:
    """完整 Skill 包。"""
    return _zip(pkg, slug)


def export_claude(pkg: Path, slug: str) -> bytes:
    """Claude Code skill：解压到 ~/.claude/skills/ 即可使用（不含测试和清单）。"""
    return _zip(pkg, slug, lambda rel: rel not in CLAUDE_EXCLUDE)


def export_openai_tools(pkg: Path) -> dict:
    """把整个 Skill 作为一个函数，连同它声明的工具，导出成 OpenAI tools 格式。"""
    manifest = json.loads((pkg / "manifest.json").read_text(encoding="utf-8"))
    io_schema = json.loads((pkg / "schema.json").read_text(encoding="utf-8"))
    tools = json.loads((pkg / "tools.json").read_text(encoding="utf-8"))
    skill_fn = {
        "type": "function",
        "function": {
            "name": manifest["id"].replace("-", "_")[:64],
            "description": manifest["description_zh"][:1000],
            "parameters": io_schema["input"],
        },
    }
    system_prompt = (pkg / "prompt.md").read_text(encoding="utf-8")
    return {"skill": manifest["id"], "version": manifest["version"], "system_prompt": system_prompt, "tools": [skill_fn, *tools]}
