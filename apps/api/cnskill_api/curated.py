"""把仓库 skills/ 里人工收录的 Skill 同步进技能库。启动时执行，内容没变就什么都不做。"""
from __future__ import annotations

import hashlib
import json
import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path

import yaml
from sqlalchemy import select

from cnskill_gen.validate.safety import check_safety

from .db import Skill, SkillVersion
from .worker import bump, version_key

log = logging.getLogger("cnskill.curated")
META_FILE = "cnskill.yaml"


def is_curated(session, slug: str) -> bool:
    return session.scalar(select(SkillVersion.id).where(SkillVersion.slug == slug, SkillVersion.mode == "curated").limit(1)) is not None


def _digest(src: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(p for p in src.rglob("*") if p.is_file()):
        h.update(p.relative_to(src).as_posix().encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def sync_curated(curated_dir: Path, skills_dir: Path, sessions) -> list[str]:
    """返回新增或更新的 slug。单个 Skill 有问题只记日志，不影响启动。"""
    changed = []
    if not curated_dir.is_dir():
        return changed
    for src in sorted(p for p in curated_dir.iterdir() if (p / META_FILE).is_file() and (p / "SKILL.md").is_file()):
        try:
            if _sync_one(src, skills_dir, sessions):
                changed.append(src.name)
        except Exception:
            log.exception("收录 %s 失败", src.name)
    return changed


def _sync_one(src: Path, skills_dir: Path, sessions) -> bool:
    slug, digest = src.name, _digest(src)
    meta = yaml.safe_load((src / META_FILE).read_text(encoding="utf-8"))
    with sessions() as s:
        rows = s.scalars(select(SkillVersion).where(SkillVersion.slug == slug)).all()
        if any(r.mode != "curated" for r in rows):
            log.warning("技能库已有访客生成的同名 Skill，跳过收录：%s", slug)
            return False
        rows.sort(key=lambda r: version_key(r.version))
        if rows and rows[-1].report.get("content_hash") == digest:
            return False
        version = bump(rows[-1].version) if rows else "0.1.0"
        out = skills_dir / slug / version
        if out.exists():  # 上次同步中断留下的半成品，数据库里没有记录
            shutil.rmtree(out)
        shutil.copytree(src, out, ignore=shutil.ignore_patterns(META_FILE, ".DS_Store"))
        errors, warnings = check_safety(out)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        manifest = {
            "id": slug,
            "version": version,
            "name_zh": meta["title"],
            "description_zh": meta["summary"],
            "tags": [meta["category"]],
            "author": meta.get("maintainer", "cnskill"),
            "permissions": meta.get("permissions") or ["read_only"],
            "model_requirements": {"min_context_tokens": 32000, "needs_tool_calling": False},
            "generator": {"name": "curated", "version": "1", "mode": "curated"},
            "source_note": meta["source"],
            "license": meta["license"],
            "created_at": now,
        }
        (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        report = {"passed": not errors, "errors": errors, "warnings": warnings, "tests": {}, "judge_score": None, "checked_at": now, "content_hash": digest}
        skill = s.get(Skill, slug)
        if skill is None:
            skill = Skill(slug=slug)
            s.add(skill)
        skill.name_zh, skill.description_zh, skill.tags, skill.latest_version = manifest["name_zh"], manifest["description_zh"], manifest["tags"], version
        s.flush()
        s.add(SkillVersion(slug=slug, version=version, job_id="curated", path=str(out), mode="curated", passed=not errors, report=report))
        s.commit()
    log.info("已收录 %s v%s", slug, version)
    return True
