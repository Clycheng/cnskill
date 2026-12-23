from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import func, select

from cnskill_api.db import Base, Blob, Skill, User
from cnskill_api.storage import gc_blobs, load_files, save_version, storage_used, unpacked

FILES = {"SKILL.md": "中文\r\n".encode(), "a/b.png": bytes(range(256)), "empty.txt": b""}


def make(sessions, email):
    with sessions() as s:
        u = User(email=email)
        s.add(u)
        s.flush()
        k = Skill(owner_id=u.id, slug="x")
        s.add(k)
        s.flush()
        v = save_version(s, k, FILES, version="0.1.0", mode="mock", passed=True, report={}, job_id=None)
        s.commit()
        return u.id, k.id, v.id


def test_roundtrip_is_byte_exact(sessions, tmp_path):
    _, _, vid = make(sessions, "a@example.com")
    with sessions() as s:
        files = load_files(s, vid)
    assert files == FILES
    with unpacked(files, tmp_path) as root:
        assert (root / "a/b.png").read_bytes() == FILES["a/b.png"]
    assert list(tmp_path.iterdir()) == []


def test_same_content_is_stored_once_and_collected(sessions):
    a, b = make(sessions, "a@example.com"), make(sessions, "b@example.com")
    with sessions() as s:
        assert s.scalar(select(func.count()).select_from(Blob)) == 3
        assert storage_used(s, a[0]) == sum(map(len, FILES.values()))
        s.delete(s.get(Skill, a[1]))
        s.flush()
        assert gc_blobs(s) == 0
        s.delete(s.get(Skill, b[1]))
        s.flush()
        assert gc_blobs(s) == 3


def test_migration_matches_models(sessions):
    with sessions() as s:
        assert compare_metadata(MigrationContext.configure(s.connection()), Base.metadata) == []
