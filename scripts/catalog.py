"""读取 skills/ 下每个 skill 的 SKILL.md 和 cnskill.yaml，供检查脚本和官网生成脚本共用。"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = ROOT / "skills"
SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
REQUIRED_META = ("title", "category", "summary", "examples", "source", "license", "added")


class CatalogError(Exception):
    pass


def read_frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise CatalogError(f"{path}: 缺少 YAML frontmatter")
    end = text.find("\n---", 4)
    if end == -1:
        raise CatalogError(f"{path}: frontmatter 没有结束标记")
    data = yaml.safe_load(text[4:end])
    if not isinstance(data, dict):
        raise CatalogError(f"{path}: frontmatter 不是键值对")
    return data


def load_skill(skill_dir: Path) -> dict:
    slug = skill_dir.name
    errors = []
    if not SLUG_RE.match(slug):
        errors.append(f"{slug}: 目录名只能用小写字母、数字和连字符")
    skill_md = skill_dir / "SKILL.md"
    meta_file = skill_dir / "cnskill.yaml"
    if not skill_md.is_file():
        raise CatalogError(f"{slug}: 缺少 SKILL.md")
    if not meta_file.is_file():
        raise CatalogError(f"{slug}: 缺少 cnskill.yaml")
    fm = read_frontmatter(skill_md)
    if fm.get("name") != slug:
        errors.append(f"{slug}: SKILL.md 的 name 必须等于目录名（现在是 {fm.get('name')!r}）")
    if not str(fm.get("description", "")).strip():
        errors.append(f"{slug}: SKILL.md 缺少 description")
    meta = yaml.safe_load(meta_file.read_text(encoding="utf-8")) or {}
    for key in REQUIRED_META:
        if not meta.get(key):
            errors.append(f"{slug}: cnskill.yaml 缺少 {key}")
    if meta.get("examples") is not None and not isinstance(meta.get("examples"), list):
        errors.append(f"{slug}: cnskill.yaml 的 examples 必须是列表")
    if errors:
        raise CatalogError("\n".join(errors))
    files = sorted(p.relative_to(skill_dir).as_posix() for p in skill_dir.rglob("*") if p.is_file())
    return {
        "slug": slug,
        "name": fm["name"],
        "description": str(fm["description"]).strip(),
        "files": files,
        **{k: meta[k] for k in meta},
        "added": str(meta["added"]),
    }


def load_all() -> list[dict]:
    skills, errors = [], []
    for d in sorted(p for p in SKILLS_DIR.iterdir() if p.is_dir()):
        try:
            skills.append(load_skill(d))
        except CatalogError as e:
            errors.append(str(e))
    if errors:
        raise CatalogError("\n".join(errors))
    return skills
