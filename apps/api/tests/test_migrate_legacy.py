import json
import sqlite3

import pytest
from sqlalchemy import func, select

from cnskill_api.db import Skill, SkillVersion, User
from cnskill_api.migrate_legacy import migrate
from cnskill_api.storage import load_files

T = "2026-12-20 08:00:00.000000"


@pytest.fixture
def legacy(tmp_path):
    db = sqlite3.connect(tmp_path / "cnskill.db")
    db.executescript("""
CREATE TABLE skills (slug, name_zh, description_zh, tags, latest_version, created_at, updated_at);
CREATE TABLE skill_versions (id INTEGER PRIMARY KEY, slug, version, job_id, path, mode, passed, report, created_at);""")
    for slug, mode, versions in (("review", "llm", ["0.10.0", "0.9.0"]), ("book", "curated", ["0.1.0"])):
        db.execute("INSERT INTO skills VALUES (?,?,?,?,?,?,?)", (slug, "名称", "说明", json.dumps(["a"]), versions[0], T, T))
        for v in versions:
            db.execute("INSERT INTO skill_versions (slug, version, job_id, path, mode, passed, report, created_at) VALUES (?,?,?,?,?,?,?,?)", (slug, v, "j", f"/data/skills/{slug}/{v}", mode, 1, "{}", T))
            d = tmp_path / "skills" / slug / v
            d.mkdir(parents=True)
            (d / "SKILL.md").write_bytes(f"{v}\r\n".encode())
    db.commit()
    db.close()
    return tmp_path


def test_migrates_private_and_is_repeatable(sessions, legacy):
    assert migrate(sessions, legacy, "o@example.com", dry_run=True)["versions"] == 2
    with sessions() as s:
        assert s.scalar(select(func.count()).select_from(User)) == 0
    assert migrate(sessions, legacy, "O@example.com") == {"skills": 1, "versions": 2, "files": 2, "skipped": 1}
    assert migrate(sessions, legacy, "o@example.com")["versions"] == 0
    with sessions() as s:
        [skill] = s.scalars(select(Skill))
        assert not skill.public and skill.owner_id and skill.latest_version == "0.10.0"
        row = s.scalar(select(SkillVersion).where(SkillVersion.version == "0.9.0"))
        assert load_files(s, row.id) == {"SKILL.md": b"0.9.0\r\n"} and row.created_at.day == 20


def test_missing_file_rolls_everything_back(sessions, legacy):
    (legacy / "skills/review/0.10.0/SKILL.md").unlink()
    with pytest.raises(RuntimeError, match="不完整"):
        migrate(sessions, legacy, "o@example.com")
    with sessions() as s:
        assert s.scalar(select(func.count()).select_from(Skill)) == 0
