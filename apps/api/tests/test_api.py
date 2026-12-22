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
