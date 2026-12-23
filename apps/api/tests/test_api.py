import io
import zipfile

import pytest
from conftest import login
from sqlalchemy import func, select, update

from cnskill_api import worker as worker_module
from cnskill_api.credits import balance, grant
from cnskill_api.db import CreditEntry, Job, Material, Skill, SkillVersion, User, now
from cnskill_api.worker import Worker
from cnskill_gen.llm import LLMError
from cnskill_gen.mock import MockLLM

DOC = """# 项目复盘方法

## 复盘流程

首先回顾项目最初的目标和计划。然后对比实际结果，找出差距。最后分析原因并写下可执行的改进措施。

## 原则

复盘必须对事不对人。关键是每条改进措施都要有负责人和截止时间。
"""


BODY = {"requirement": "把复盘方法蒸馏成一个项目复盘 Skill"}


def credit(sessions, email="a@example.com", jobs=5):
    with sessions() as s:
        uid, ref = s.scalar(select(User.id).where(User.email == email)), f"test-{now()}"
        grant(s, uid, "job", jobs, "code", ref)
        grant(s, uid, "try", 3, "code", ref)
        s.commit()


def upload(client, name="复盘.md", data=DOC.encode()):
    r = client.post("/api/materials", files={"file": (name, data, "text/markdown")})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def ready(make_client, mail, sessions, **kw):
    c = make_client(**kw)
    login(c, mail)
    credit(sessions)
    return c


def credits(c):
    return c.get("/api/me").json()["credits"]


def count(sessions, table):
    with sessions() as s:
        return s.scalar(select(func.count()).select_from(table))


def test_health(make_client):
    assert make_client().get("/api/health").json()["llm_mode"] == "mock"


def test_end_to_end(make_client, mail, sessions, tmp_path):
    c = ready(make_client, mail, sessions)
    mid = upload(c)
    r = c.post("/api/jobs", json={**BODY, "material_ids": [mid]})
    assert r.status_code == 201
    job = c.get(f"/api/jobs/{r.json()['id']}").json()
    assert job["status"] == "succeeded", job["error"]
    sid = job["result"]["skill_id"]
    assert job["result"]["version"] == "0.1.0" and credits(c)["job"] == 4

    detail = c.get(f"/api/skills/{sid}/versions/latest").json()
    slug = detail["slug"]
    assert detail["passed"] and "SKILL.md" in detail["files"] and detail["sources"][0]["path"] == "复盘.md"
    assert c.get(f"/api/skills/{sid}/versions/0.1.0/files/SKILL.md").text.startswith("---")
    assert c.get(f"/api/skills/{sid}/versions/0.1.0/files/../../../etc/passwd").status_code == 404
    dl = lambda fmt: c.get(f"/api/skills/{sid}/versions/latest/download?format={fmt}")
    assert f"{slug}/SKILL.md" in zipfile.ZipFile(io.BytesIO(dl("claude").content)).namelist()
    assert dl("openai").json()["tools"][0]["type"] == "function"
    assert "演示模式" in c.post(f"/api/skills/{sid}/try", json={"input": "帮我复盘上个项目"}).json()["output"]
    assert credits(c) == {"job": 4, "try": 2}

    # 重新生成得到新版本
    again = c.post("/api/jobs", json={**BODY, "material_ids": [mid], "skill_id": sid}).json()
    assert again["result"] == {"skill_id": sid, "version": "0.2.0"}
    skill = c.get(f"/api/skills/{sid}").json()
    assert skill["is_owner"] and [v["version"] for v in skill["versions"]] == ["0.2.0", "0.1.0"]
    assert [k["id"] for k in c.get("/api/my/skills").json()] == [sid] and len(c.get("/api/my/jobs").json()) == 2
    assert list((tmp_path / "work").iterdir()) == []  # 不留文件
    assert c.delete(f"/api/skills/{sid}").status_code == 204 and c.get("/api/my/skills").json() == []


def test_materials_keep_text_only(make_client, mail, sessions):
    c = ready(make_client, mail, sessions)
    mid = upload(c)
    with sessions() as s:
        m = s.get(Material, mid)
        assert m.data is None and "对事不对人" in str(m.document)
    assert c.get("/api/my/materials").json()[0]["filename"] == "复盘.md"
    assert c.delete(f"/api/materials/{mid}").status_code == 204 and c.get("/api/my/materials").json() == []


def test_events_stream(make_client, mail, sessions):
    c = ready(make_client, mail, sessions)
    r = c.post("/api/jobs", json={"requirement": "生成一个本地日志诊断 Skill"})
    body = c.get(f"/api/jobs/{r.json()['id']}/events").text
    assert "event: progress" in body and '"status": "succeeded"' in body


def test_needs_input_charges_once(make_client, mail, sessions):
    c = ready(make_client, mail, sessions)
    job = c.post("/api/jobs", json={"requirement": "复盘"}).json()
    assert job["status"] == "needs_input" and job["questions"]
    assert c.post(f"/api/jobs/{job['id']}/answers", json={"answers": {}}).status_code == 400
    c.post(f"/api/jobs/{job['id']}/answers", json={"answers": {job["questions"][0]: "项目经理"}})
    assert c.get(f"/api/jobs/{job['id']}").json()["status"] == "succeeded" and credits(c)["job"] == 4


def test_unanswered_questions_are_refunded_after_7_days(make_client, mail, sessions):
    c = ready(make_client, mail, sessions)
    job = c.post("/api/jobs", json={"requirement": "复盘"}).json()
    with sessions() as s:
        s.execute(update(Job).values(updated_at=func.now() - func.make_interval(0, 0, 0, 8)))
        s.commit()
    c.app.state.worker.cleanup()
    c.app.state.worker.cleanup()
    assert c.get(f"/api/jobs/{job['id']}").json()["status"] == "failed" and credits(c)["job"] == 5


def test_no_credit_means_nothing_runs(make_client, mail, sessions, monkeypatch):
    calls = []
    monkeypatch.setattr(worker_module, "run_pipeline", lambda *a, **k: calls.append(1))
    monkeypatch.setattr("cnskill_api.main.try_run", lambda *a: calls.append(1))
    c = make_client()
    login(c, mail)
    assert c.post("/api/jobs", json=BODY).status_code == 402
    assert count(sessions, Job) == 0 and calls == []


def test_rejects_bad_input(make_client, mail, sessions):
    c = ready(make_client, mail, sessions, media_uploads=False)
    send = lambda name, data: c.post("/api/materials", files={"file": (name, data, "application/octet-stream")}).status_code
    assert [send("a.exe", b"MZ"), send("空.md", b""), send("坏.pdf", b"not a pdf"), send("课.mp4", b"x")] == [400] * 4
    assert c.post("/api/jobs", json={"requirement": "x"}).status_code == 422
    assert c.post("/api/jobs", json={"requirement": "做个技能", "urls": ["ftp://a"]}).status_code == 422
    assert c.post("/api/jobs", json={"requirement": "做个技能", "material_ids": ["nope"]}).status_code == 400
    assert credits(c)["job"] == 5


def test_upload_limits(make_client, mail, sessions):
    c = ready(make_client, mail, sessions, max_upload_mb=1, max_media_mb=3, user_storage_mb=2)
    send = lambda name, mb: c.post("/api/materials", files={"file": (name, b"x" * int(mb * 1024 * 1024), "application/octet-stream")}).status_code
    assert [send("课.mp4", 1.5), send("课.mp4", 3.5), send("书.txt", 1.5), send("课2.mp4", 1)] == [200, 413, 413, 413]


def test_rate_limit(make_client, mail, sessions):
    c = ready(make_client, mail, sessions, rate_limit_per_minute=2)
    assert [c.post("/api/jobs", json={"requirement": "做个技能", "urls": [], "material_ids": ["x"]}).status_code for _ in range(3)] == [400, 400, 429]


def test_site_wide_daily_caps(make_client, mail, sessions):
    c = ready(make_client, mail, sessions, daily_jobs_total=1, daily_tries_total=1)
    sid = c.post("/api/jobs", json=BODY).json()["result"]["skill_id"]
    assert c.post("/api/jobs", json=BODY).status_code == 429
    assert [c.post(f"/api/skills/{sid}/try", json={"input": "x"}).status_code for _ in range(2)] == [200, 429]
    assert credits(c) == {"job": 4, "try": 2}


def test_same_name_per_owner(make_client, mail, sessions):
    c = ready(make_client, mail, sessions)
    names = [c.get(f"/api/skills/{c.post('/api/jobs', json=BODY).json()['result']['skill_id']}").json()["slug"] for _ in range(2)]
    assert names[1] == f"{names[0]}-2"
    b = make_client(app=c.app)
    login(b, mail, "b@example.com")
    credit(sessions, "b@example.com")
    sid = b.post("/api/jobs", json=BODY).json()["result"]["skill_id"]
    assert b.get(f"/api/skills/{sid}").json()["slug"] == names[0]


def test_failure_refunds_once_and_frees_the_name(make_client, mail, sessions, monkeypatch):
    c = ready(make_client, mail, sessions)

    def broken(job, *, allocate, **kw):
        allocate(type("P", (), {"slug": "abc"})())
        raise LLMError("模型服务出错")

    monkeypatch.setattr(worker_module, "run_pipeline", broken)
    job = c.post("/api/jobs", json=BODY).json()
    assert job["status"] == "failed" and job["error"] == "模型服务出错"
    c.app.state.worker.process(job["id"])
    assert credits(c)["job"] == 5 and count(sessions, Skill) == 0


def test_internal_error_hides_details(make_client, mail, sessions, monkeypatch):
    c = ready(make_client, mail, sessions)
    monkeypatch.setattr(worker_module, "run_pipeline", lambda *a, **k: 1 / 0)
    job = c.post("/api/jobs", json=BODY).json()
    assert job["error"] == "内部错误：ZeroDivisionError" and credits(c)["job"] == 5


def test_result_that_fails_checks_is_refunded(make_client, mail, sessions):
    c = ready(make_client, mail, sessions, min_pass_rate=1.1)
    job = c.post("/api/jobs", json=BODY).json()
    version = c.get(f"/api/skills/{job['result']['skill_id']}/versions/latest").json()
    assert not version["passed"] and credits(c)["job"] == 5 and "已退回" in job["events"][-1]["message"]


def test_failed_try_is_refunded(make_client, mail, sessions, monkeypatch):
    c = ready(make_client, mail, sessions)
    sid = c.post("/api/jobs", json=BODY).json()["result"]["skill_id"]

    def broken(*a):
        raise LLMError("模型服务出错")

    monkeypatch.setattr("cnskill_api.main.try_run", broken)
    assert c.post(f"/api/skills/{sid}/try", json={"input": "x"}).status_code == 502 and credits(c)["try"] == 3


def test_restart_reruns_without_duplicates(make_client, mail, sessions, monkeypatch):
    c = ready(make_client, mail, sessions)
    real = worker_module.run_pipeline

    class Crash(BaseException):
        pass

    def crash(job, *, allocate, **kw):
        def stop(plan):
            allocate(plan)
            raise Crash

        return real(job, allocate=stop, **kw)

    old = c.app.state.worker
    with monkeypatch.context() as m:
        m.setattr(old, "submit", lambda job_id: None)
        job = c.post("/api/jobs", json=BODY).json()
        m.setattr(worker_module, "run_pipeline", crash)
        with pytest.raises(Crash):
            old.process(job["id"])
    new = Worker(old.settings, sessions, old.llm, old.search)
    new.start()
    new.process(new.queue.get_nowait())
    assert [count(sessions, t) for t in (Skill, SkillVersion)] == [1, 1] and credits(c)["job"] == 4
    with sessions() as s:
        assert s.scalar(select(func.count()).where(CreditEntry.reason == "spend")) == 1


def test_account_deleted_while_running(make_client, mail, sessions, monkeypatch):
    c = ready(make_client, mail, sessions, inline_jobs=False, worker_concurrency=1)
    app = c.app
    monkeypatch.setattr(app.state.worker, "submit", lambda job_id: None)
    job = c.post("/api/jobs", json=BODY).json()
    real = worker_module.run_pipeline

    def delete_first(*a, **k):
        assert c.request("DELETE", "/api/me", json={"email": "a@example.com"}).status_code == 204
        return real(*a, **k)

    monkeypatch.setattr(worker_module, "run_pipeline", delete_first)
    app.state.worker.process(job["id"])
    assert [count(sessions, t) for t in (User, Job, Skill, CreditEntry)] == [0] * 4


def test_too_long_source_tells_the_user_what_to_do(make_client, mail, sessions):
    c = ready(make_client, mail, sessions, max_source_chars=20)
    job = c.post("/api/jobs", json={**BODY, "material_ids": [upload(c)]}).json()
    assert job["status"] == "failed" and "请拆成几部分" in job["error"] and "内部错误" not in job["error"]


def test_curated_skill_is_public_and_protected(make_client, mail, sessions, tmp_path):
    src = tmp_path / "skills" / "demo-skill"
    (src / "references").mkdir(parents=True)
    (src / "SKILL.md").write_text("---\nname: demo-skill\ndescription: 演示\n---\n# 演示\n", encoding="utf-8")
    (src / "references" / "a.md").write_text("内容", encoding="utf-8")
    (src / "cnskill.yaml").write_text("title: 演示技能\ncategory: 测试\nsummary: 用来测试收录功能的演示技能。\nsource: 自编\nlicense: MIT\nadded: 2026-12-22\n", encoding="utf-8")
    kw = {"curated_dir": str(tmp_path / "skills")}

    visitor = make_client(**kw)
    d = visitor.get("/api/skills/demo-skill/versions/latest").json()
    assert d["mode"] == "curated" and d["version"] == "0.1.0" and d["report"]["tests"] == {} and d["sources"] == []
    assert d["manifest"]["license"] == "MIT" and "cnskill.yaml" not in d["files"]
    z = zipfile.ZipFile(io.BytesIO(visitor.get("/api/skills/demo-skill/versions/latest/download?format=claude").content))
    assert sorted(z.namelist()) == ["demo-skill/SKILL.md", "demo-skill/references/a.md"]
    assert visitor.get("/api/skills/demo-skill/versions/latest/download?format=openai").status_code == 400
    assert visitor.post("/api/skills/demo-skill/try", json={"input": "你好"}).status_code == 401
    assert [k["id"] for k in visitor.get("/api/skills").json()] == ["demo-skill"]

    c = ready(make_client, mail, sessions, **kw)  # 内容没变，重启不产生新版本
    assert len(c.get("/api/skills/demo-skill").json()["versions"]) == 1
    assert c.post("/api/jobs", json={"requirement": "覆盖它", "skill_id": "demo-skill"}).status_code == 403
    assert c.delete("/api/skills/demo-skill").status_code == 404
    assert c.post("/api/skills/demo-skill/try", json={"input": "你好"}).status_code == 200 and credits(c) == {"job": 5, "try": 2}
    (src / "references" / "a.md").write_text("新内容", encoding="utf-8")
    assert make_client(**kw).get("/api/skills/demo-skill").json()["latest_version"] == "0.2.0"
