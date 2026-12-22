"""结构校验：必需文件、JSON Schema、SKILL.md frontmatter、能力卡六段、相对引用。"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path

import jsonschema
import yaml

REQUIRED = ["SKILL.md", "manifest.json", "schema.json", "prompt.md", "steps.md", "tools.json", "tests/cases.json", "tests/expected.json", "examples/input.md", "examples/output.md", "sources.json"]
CARD_SECTIONS = ["## R", "## I", "## A1", "## A2", "## E", "## B"]
SCHEMA_FILES = {
    "manifest.json": ("manifest.schema.json", None),
    "schema.json": ("io.schema.json", None),
    "tools.json": ("tools.schema.json", None),
    "tests/cases.json": ("tests.schema.json", "cases"),
    "tests/expected.json": ("tests.schema.json", "expected"),
    "sources.json": ("sources.schema.json", None),
}


def schema_dir() -> Path:
    env = os.environ.get("CNSKILL_SCHEMA_DIR")
    if env:
        return Path(env)
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "skill-schema"
        if (candidate / "manifest.schema.json").is_file():
            return candidate
        candidate = parent / "packages" / "skill-schema"
        if (candidate / "manifest.schema.json").is_file():
            return candidate
    raise FileNotFoundError("找不到 packages/skill-schema，请设置 CNSKILL_SCHEMA_DIR")


@lru_cache(maxsize=None)
def load_schema(name: str, part: str | None) -> dict:
    data = json.loads((schema_dir() / name).read_text(encoding="utf-8"))
    if part:
        return {"$schema": data.get("$schema"), "$defs": data["$defs"], **data["$defs"][part]}
    return data


def check_structure(pkg: Path) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    for rel in REQUIRED:
        if not (pkg / rel).is_file():
            errors.append(f"缺少文件 {rel}")
    if errors:
        return errors, warnings
    parsed = {}
    for rel, (schema_name, part) in SCHEMA_FILES.items():
        try:
            data = json.loads((pkg / rel).read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"{rel} 不是合法 JSON：{exc.msg}")
            continue
        parsed[rel] = data
        validator = jsonschema.Draft202012Validator(load_schema(schema_name, part))
        for err in sorted(validator.iter_errors(data), key=lambda e: list(e.path)):
            where = "/".join(str(p) for p in err.path) or "（根）"
            errors.append(f"{rel} 的 {where} 不符合格式：{err.message}")
    text = (pkg / "SKILL.md").read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        errors.append("SKILL.md 缺少 frontmatter")
    else:
        fm = yaml.safe_load(m.group(1)) or {}
        manifest = parsed.get("manifest.json") or {}
        if fm.get("name") != manifest.get("id"):
            errors.append("SKILL.md 的 name 与 manifest.json 的 id 不一致")
        if not str(fm.get("description", "")).strip():
            errors.append("SKILL.md 缺少 description")
        if not re.search(r"[\u4e00-\u9fff]", str(fm.get("description", ""))):
            errors.append("SKILL.md 的 description 不是中文")
    for link in re.findall(r"\]\(([^)#]+)\)", text):
        if not link.startswith(("http://", "https://")) and not (pkg / link).is_file():
            errors.append(f"SKILL.md 引用的文件不存在：{link}")
    cards_dir = pkg / "references" / "capabilities"
    cards = sorted(cards_dir.glob("*.md")) if cards_dir.is_dir() else []
    if not cards:
        warnings.append("没有能力卡：资料里没有通过三重验证的方法，Skill 只有整体工作流")
    for card in cards:
        body = card.read_text(encoding="utf-8")
        positions = [body.find(h) for h in CARD_SECTIONS]
        if -1 in positions or positions != sorted(positions):
            errors.append(f"能力卡 {card.name} 缺少 R/I/A1/A2/E/B 六段或顺序不对")
    manifest_caps = {c["slug"] for c in (parsed.get("manifest.json") or {}).get("capabilities", [])}
    if manifest_caps != {c.stem for c in cards}:
        errors.append("manifest.json 的 capabilities 与能力卡文件不一致")
    cases = parsed.get("tests/cases.json") or []
    expected = parsed.get("tests/expected.json") or {}
    for case in cases:
        if case.get("id") not in expected:
            errors.append(f"测试用例 {case.get('id')} 在 expected.json 里没有校验规则")
    sources = parsed.get("sources.json") or []
    if any(s.get("kind") == "model_knowledge" for s in sources):
        warnings.append("没有外部资料，内容来自模型已有知识，未核对外部来源")
    perms = set((parsed.get("manifest.json") or {}).get("permissions", []))
    if any((pkg / "scripts").glob("*")) and "run_commands" not in perms:
        errors.append("包含 scripts/ 但没有声明 run_commands 权限")
    return errors, warnings
