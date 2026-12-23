import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from cnskill_api.main import create_app
from cnskill_api.settings import Settings
from cnskill_gen.mock import MockLLM
from cnskill_gen.retrieve.search import NoSearch

DOC = """# 项目复盘方法

## 复盘流程

首先回顾项目最初的目标和计划。然后对比实际结果，找出差距。最后分析原因并写下可执行的改进措施。

## 原则

复盘必须对事不对人。关键是每条改进措施都要有负责人和截止时间。
"""


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    settings = Settings(inline_jobs=True, rate_limit_per_minute=0)
    app = create_app(settings, llm=MockLLM(), search=NoSearch())
    with TestClient(app) as c:
        yield c


def upload(client):
    r = client.post("/api/uploads", files={"file": ("复盘.md", DOC.encode(), "text/markdown")})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_health(client):
    assert client.get("/api/health").json()["llm_mode"] == "mock"


def test_end_to_end(client):
    uid = upload(client)
    r = client.post("/api/jobs", json={"requirement": "把复盘方法蒸馏成一个项目复盘 Skill", "upload_ids": [uid]})
    assert r.status_code == 201
    job = client.get(f"/api/jobs/{r.json()['id']}").json()
    assert job["status"] == "succeeded", job["error"]
    slug, version = job["result"]["slug"], job["result"]["version"]
    assert version == "0.1.0"

    detail = client.get(f"/api/skills/{slug}/versions/latest").json()
    assert detail["passed"] and "SKILL.md" in detail["files"]
    assert detail["sources"][0]["path"] == "复盘.md"
    assert client.get(f"/api/skills/{slug}/versions/{version}/files/SKILL.md").text.startswith("---")
    assert client.get(f"/api/skills/{slug}/versions/{version}/files/../../../etc/passwd").status_code == 404

    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/skills/{slug}/versions/{version}/download?format=claude").content))
    assert f"{slug}/SKILL.md" in z.namelist()
    tools = client.get(f"/api/skills/{slug}/versions/{version}/download?format=openai").json()
    assert tools["tools"][0]["type"] == "function"

    out = client.post(f"/api/skills/{slug}/try", json={"input": "帮我复盘上个项目"}).json()
    assert "演示模式" in out["output"]

    # 重新生成得到新版本
    r2 = client.post("/api/jobs", json={"requirement": "把复盘方法蒸馏成一个项目复盘 Skill", "upload_ids": [uid], "skill_slug": slug})
    assert client.get(f"/api/jobs/{r2.json()['id']}").json()["result"]["version"] == "0.2.0"
    skill = client.get(f"/api/skills/{slug}").json()
    assert skill["latest_version"] == "0.2.0" and [v["version"] for v in skill["versions"]] == ["0.2.0", "0.1.0"]


def test_events_stream(client):
    r = client.post("/api/jobs", json={"requirement": "生成一个本地日志诊断 Skill"})
    with client.stream("GET", f"/api/jobs/{r.json()['id']}/events") as resp:
        body = "".join(resp.iter_text())
    assert "event: progress" in body and '"status": "succeeded"' in body


def test_needs_input_flow(client):
    job = client.post("/api/jobs", json={"requirement": "复盘"}).json()
    job = client.get(f"/api/jobs/{job['id']}").json()
    assert job["status"] == "needs_input" and job["questions"]
    assert client.post(f"/api/jobs/{job['id']}/answers", json={"answers": {}}).status_code == 400
    done = client.post(f"/api/jobs/{job['id']}/answers", json={"answers": {job["questions"][0]: "项目经理"}}).json()
    assert client.get(f"/api/jobs/{done['id']}").json()["status"] == "succeeded"


def test_rejects_bad_input(client):
    assert client.post("/api/uploads", files={"file": ("a.exe", b"MZ", "application/octet-stream")}).status_code == 400
    assert client.post("/api/jobs", json={"requirement": "x"}).status_code == 422
    assert client.post("/api/jobs", json={"requirement": "做个技能", "urls": ["ftp://a"]}).status_code == 422
    assert client.post("/api/jobs", json={"requirement": "做个技能", "upload_ids": ["nope"]}).status_code == 400


def test_video_upload_has_its_own_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    app = create_app(Settings(inline_jobs=True, rate_limit_per_minute=0, max_upload_mb=1, max_media_mb=2), llm=MockLLM(), search=NoSearch())
    with TestClient(app) as c:
        send = lambda name, mb: c.post("/api/uploads", files={"file": (name, b"x" * int(mb * 1024 * 1024), "application/octet-stream")}).status_code
        assert [send("课.mp4", 1.5), send("课.mp4", 2.5), send("书.txt", 1.5), send("空.mp4", 0)] == [200, 413, 413, 400]
    [saved] = (tmp_path / "uploads").rglob("file.mp4")
    assert saved.stat().st_size == int(1.5 * 1024 * 1024)


def test_rate_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    app = create_app(Settings(inline_jobs=True, rate_limit_per_minute=2), llm=MockLLM(), search=NoSearch())
    with TestClient(app) as c:
        codes = [c.post("/api/jobs", json={"requirement": "x"}).status_code for _ in range(3)]
    assert codes[-1] == 429


def test_daily_quota_and_no_public_job_list(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    app = create_app(Settings(inline_jobs=True, rate_limit_per_minute=0, daily_jobs_total=1, daily_tries_total=1), llm=MockLLM(), search=NoSearch())
    with TestClient(app) as c:
        body = {"requirement": "生成一个本地日志诊断 Skill"}
        r = c.post("/api/jobs", json=body)
        assert r.status_code == 201
        assert c.post("/api/jobs", json=body).status_code == 429
        assert c.get("/api/jobs").status_code == 405  # 不公开列出所有人的需求
        slug = c.get(f"/api/jobs/{r.json()['id']}").json()["result"]["slug"]
        assert c.post(f"/api/skills/{slug}/try", json={"input": "x"}).status_code == 200
        assert c.post(f"/api/skills/{slug}/try", json={"input": "x"}).status_code == 429


def test_curated_skill_is_synced_and_protected(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    src = tmp_path / "skills" / "demo-skill"
    (src / "references").mkdir(parents=True)
    (src / "SKILL.md").write_text("---\nname: demo-skill\ndescription: 演示\n---\n# 演示\n", encoding="utf-8")
    (src / "references" / "a.md").write_text("内容", encoding="utf-8")
    (src / "cnskill.yaml").write_text("title: 演示技能\ncategory: 测试\nsummary: 用来测试收录功能的演示技能。\nsource: 自编\nlicense: MIT\nadded: 2026-12-22\n", encoding="utf-8")

    def client():
        return TestClient(create_app(Settings(inline_jobs=True, rate_limit_per_minute=0, curated_dir=str(tmp_path / "skills")), llm=MockLLM(), search=NoSearch()))

    with client() as c:
        d = c.get("/api/skills/demo-skill/versions/latest").json()
        assert d["mode"] == "curated" and d["version"] == "0.1.0" and d["report"]["tests"] == {}
        assert d["manifest"]["license"] == "MIT" and "cnskill.yaml" not in d["files"]
        z = zipfile.ZipFile(io.BytesIO(c.get("/api/skills/demo-skill/versions/latest/download?format=claude").content))
        assert sorted(z.namelist()) == ["demo-skill/SKILL.md", "demo-skill/references/a.md"]
        assert c.post("/api/jobs", json={"requirement": "覆盖它", "skill_slug": "demo-skill"}).status_code == 403
        assert c.get("/api/skills/demo-skill/versions/latest/download?format=openai").status_code == 400
        assert c.post("/api/skills/demo-skill/try", json={"input": "你好"}).status_code == 200
    with client() as c:  # 内容没变，重启不产生新版本
        assert len(c.get("/api/skills/demo-skill").json()["versions"]) == 1
    (src / "references" / "a.md").write_text("新内容", encoding="utf-8")
    with client() as c:
        assert c.get("/api/skills/demo-skill").json()["latest_version"] == "0.2.0"


def test_too_long_source_tells_the_user_what_to_do(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    app = create_app(Settings(inline_jobs=True, rate_limit_per_minute=0, max_source_chars=20), llm=MockLLM(), search=NoSearch())
    with TestClient(app) as c:
        r = c.post("/api/jobs", json={"requirement": "把复盘方法蒸馏成一个项目复盘 Skill", "upload_ids": [upload(c)]})
        job = c.get(f"/api/jobs/{r.json()['id']}").json()
    assert job["status"] == "failed" and "请拆成几部分" in job["error"] and "内部错误" not in job["error"]
