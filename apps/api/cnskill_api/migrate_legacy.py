"""把旧版（SQLite + 磁盘目录）里访客生成的 Skill 搬进 PostgreSQL，全部归一个账号私有。

python -m cnskill_api.migrate_legacy --data-dir 旧目录 --owner 邮箱 [--dry-run]

旧目录只读不改。人工收录的由启动时同步，这里跳过。旧的任务记录和上传文件不搬。重复执行不会多出内容。
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from .db import Skill, SkillVersion, User, make_session_factory, upgrade
from .storage import load_files, read_dir, save_version
from .worker import version_key


def _time(value: str) -> datetime:
    t = datetime.fromisoformat(value)
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def migrate(sessions, data_dir: Path, owner: str, dry_run: bool = False) -> dict[str, int]:
    old = sqlite3.connect(":memory:")
    # 用备份接口读，才不会漏掉还在 WAL 日志里的内容
    with sqlite3.connect(data_dir / "cnskill.db") as src:
        src.backup(old)
    old.row_factory = sqlite3.Row
    done = {"skills": 0, "versions": 0, "files": 0, "skipped": 0}
    with sessions() as s:
        user = s.scalar(select(User).where(User.email == owner.strip().lower()))
        if user is None:
            user = User(email=owner.strip().lower())
            s.add(user)
            s.flush()
        for k in old.execute("SELECT * FROM skills ORDER BY created_at"):
            versions = sorted(old.execute("SELECT * FROM skill_versions WHERE slug = ? AND mode != 'curated'", (k["slug"],)), key=lambda v: version_key(v["version"]))
            if not versions:
                done["skipped"] += 1
                continue
            skill = s.scalar(select(Skill).where(Skill.owner_id == user.id, Skill.slug == k["slug"]))
            if skill is None:
                skill = Skill(owner_id=user.id, slug=k["slug"], name_zh=k["name_zh"], description_zh=k["description_zh"], tags=json.loads(k["tags"]), created_at=_time(k["created_at"]), updated_at=_time(k["updated_at"]))
                s.add(skill)
                s.flush()
                done["skills"] += 1
            have = set(s.scalars(select(SkillVersion.version).where(SkillVersion.skill_id == skill.id)))
            for v in versions:
                if v["version"] in have:
                    done["skipped"] += 1
                    continue
                files = read_dir(data_dir / "skills" / k["slug"] / v["version"])  # 库里存的是旧容器的路径，按目录重新定位
                if "SKILL.md" not in files:
                    raise RuntimeError(f"{k['slug']} {v['version']} 的文件不完整，已全部撤销")
                latest = skill.latest_version
                row = save_version(s, skill, files, version=v["version"], mode=v["mode"], passed=bool(v["passed"]), report=json.loads(v["report"]), job_id=None, created_at=_time(v["created_at"]))
                if latest and version_key(latest) > version_key(v["version"]):
                    skill.latest_version = latest
                if load_files(s, row.id) != files:
                    raise RuntimeError(f"{k['slug']} {v['version']} 写入后核对不一致，已全部撤销")
                done["versions"] += 1
                done["files"] += len(files)
        s.rollback() if dry_run else s.commit()
    return done


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--data-dir", type=Path, required=True)
    a.add_argument("--owner", required=True)
    a.add_argument("--dry-run", action="store_true")
    args = a.parse_args()
    url = os.environ["DATABASE_URL"]
    upgrade(url)
    done = migrate(make_session_factory(url), args.data_dir, args.owner, args.dry_run)
    print(("试跑，没有写入：" if args.dry_run else "已迁移：") + f"{done['skills']} 个 Skill、{done['versions']} 个版本、{done['files']} 个文件，跳过 {done['skipped']} 项")


if __name__ == "__main__":
    main()
