"""Skill 文件的读写：内容按哈希只存一份，需要目录时在临时目录里还原。"""
from __future__ import annotations

import hashlib
import json
import tempfile
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from sqlalchemy import delete, exists, func, select
from sqlalchemy.dialects.postgresql import insert

from .db import Blob, Material, Skill, SkillVersion, VersionFile

BLOB_LOCK = 727001  # 写入和清理互斥，避免清掉刚被引用的内容


def read_dir(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file() and not p.is_symlink()}


def save_version(s, skill: Skill, files: dict[str, bytes], *, version: str, mode: str, passed: bool, report: dict, job_id: str | None, created_at=None) -> SkillVersion:
    s.execute(select(func.pg_advisory_xact_lock(BLOB_LOCK)))
    row = SkillVersion(skill_id=skill.id, version=version, mode=mode, passed=passed, report=report, job_id=job_id, **({"created_at": created_at} if created_at else {}))
    s.add(row)
    s.flush()
    for path, data in files.items():
        h = hashlib.sha256(data).hexdigest()
        s.execute(insert(Blob).values(hash=h, size=len(data), data=data).on_conflict_do_nothing())
        s.add(VersionFile(version_id=row.id, path=path, blob_hash=h))
    skill.latest_version = version
    s.flush()
    return row


def load_files(s, version_id: int) -> dict[str, bytes]:
    return dict(s.execute(select(VersionFile.path, Blob.data).join(Blob, Blob.hash == VersionFile.blob_hash).where(VersionFile.version_id == version_id).order_by(VersionFile.path)).all())


def file_names(s, version_id: int) -> list[str]:
    return list(s.scalars(select(VersionFile.path).where(VersionFile.version_id == version_id).order_by(VersionFile.path)))


def read_file(s, version_id: int, path: str) -> bytes | None:
    return s.scalar(select(Blob.data).join(VersionFile, Blob.hash == VersionFile.blob_hash).where(VersionFile.version_id == version_id, VersionFile.path == path))


def read_json(s, version_id: int, path: str, default=None):
    data = read_file(s, version_id, path)
    return default if data is None else json.loads(data)


@contextmanager
def unpacked(files: dict[str, bytes], work_dir: Path):
    """生成器的导出和试用都读目录，这里临时还原一份，用完就删。"""
    with tempfile.TemporaryDirectory(dir=work_dir) as d:
        root = Path(d) / "package"
        root.mkdir()
        for path, data in files.items():
            rel = PurePosixPath(path)
            if rel.is_absolute() or ".." in rel.parts:
                raise ValueError(f"文件路径不安全：{path}")
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        yield root


def storage_used(s, user_id: str) -> int:
    versions = s.scalar(select(func.coalesce(func.sum(Blob.size), 0)).select_from(VersionFile).join(Blob, Blob.hash == VersionFile.blob_hash).join(SkillVersion, SkillVersion.id == VersionFile.version_id).join(Skill, Skill.id == SkillVersion.skill_id).where(Skill.owner_id == user_id))
    materials = s.scalar(select(func.coalesce(func.sum(Material.size), 0)).where(Material.owner_id == user_id))
    return int(versions) + int(materials)


def gc_blobs(s) -> int:
    s.execute(select(func.pg_advisory_xact_lock(BLOB_LOCK)))
    return s.execute(delete(Blob).where(~exists().where(VersionFile.blob_hash == Blob.hash))).rowcount
