"""把仓库 skills/ 里人工收录的 Skill 同步进技能库。启动时执行，内容没变就什么都不做。"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import yaml
from sqlalchemy import select

from cnskill_gen.validate.safety import check_safety

from .db import Skill, SkillVersion
from .storage import read_dir, save_version
from .worker import bump

log = logging.getLogger("cnskill.curated")
META_FILE = "cnskill.yaml"


def _digest(src: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(p for p in src.rglob("*") if p.is_file()):
        h.update(p.relative_to(src).as_posix().encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def sync_curated(curated_dir: Path, sessions) -> list[str]:
    """返回新增或更新的 slug。单个 Skill 有问题只记日志，不影响启动。"""
    changed = []
    if not curated_dir.is_dir():
        return changed
    for src in sorted(p for p in curated_dir.iterdir() if (p / META_FILE).is_file() and (p / "SKILL.md").is_file()):
        try:
            if _sync_one(src, sessions):
                changed.append(src.name)
        except Exception:
            log.exception("收录 %s 失败", src.name)
    return changed


def _sync_one(src: Path, sessions) -> bool:
    slug, digest = src.name, _digest(src)
    meta = yaml.safe_load((src / META_FILE).read_text(encoding="utf-8"))
    with sessions() as s:
        skill = s.get(Skill, slug)
        if skill is not None and skill.owner_id is not None:
            log.warning("已有用户的 Skill 占用了这个地址，跳过收录：%s", slug)
            return False
        if skill is None:
            skill = Skill(id=slug, slug=slug, owner_id=None, public=True)
            s.add(skill)
        elif skill.latest_version:
            last = s.scalar(select(SkillVersion).where(SkillVersion.skill_id == slug, SkillVersion.version == skill.latest_version))
            if last.report.get("content_hash") == digest:
                return False
        version = bump(skill.latest_version) if skill.latest_version else "0.1.0"
        files = {k: v for k, v in read_dir(src).items() if k != META_FILE and not k.endswith(".DS_Store")}
        errors, warnings = check_safety(src)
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
        files["manifest.json"] = json.dumps(manifest, ensure_ascii=False, indent=2).encode()
        report = {"passed": not errors, "errors": errors, "warnings": warnings, "tests": {}, "judge_score": None, "checked_at": now, "content_hash": digest}
        skill.name_zh, skill.description_zh, skill.tags = manifest["name_zh"], manifest["description_zh"], manifest["tags"]
        s.flush()
        save_version(s, skill, files, version=version, mode="curated", passed=not errors, report=report, job_id=None)
        s.commit()
    log.info("已收录 %s v%s", slug, version)
    return True
