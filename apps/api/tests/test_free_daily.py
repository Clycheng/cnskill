"""每人每天免费一次：先用免费的，再用充值的；全站免费名额另有上限。"""
from datetime import datetime, timedelta, timezone

import pytest
from conftest import login
from fastapi import HTTPException
from sqlalchemy import select, update
from test_api import BODY, credit
from test_credits import run

from cnskill_api import worker as worker_module
from cnskill_api.credits import balance, day_start, free_left, refund, spend
from cnskill_api.db import CreditEntry, LoginCode, UsageLog, User
from cnskill_gen.llm import LLMError

FREE = {"free_daily_jobs": 1, "free_daily_tries": 3}


def me(c):
    r = c.get("/api/me").json()
    return r["free"]["job"], r["credits"]["job"]


def test_one_free_job_a_day_then_paid(make_client, mail, sessions):
    c = make_client(**FREE)
    out = login(c, mail)
    assert out["free"] == {"job": 1, "try": 3} and out["credits"] == {"job": 0, "try": 0}
    assert c.post("/api/jobs", json=BODY).status_code == 201 and me(c) == (0, 0)
    r = c.post("/api/jobs", json=BODY)
    assert r.status_code == 402 and "今天的免费生成已经用完" in r.json()["detail"]
    credit(sessions, jobs=2)
    assert c.post("/api/jobs", json=BODY).status_code == 201 and me(c) == (0, 1)


def test_free_comes_back_next_day(make_client, mail, sessions):
    c = make_client(**FREE)
    login(c, mail)
    c.post("/api/jobs", json=BODY)
    with sessions() as s:
        s.execute(update(CreditEntry).values(created_at=CreditEntry.created_at - timedelta(days=1)))
        s.commit()
    assert me(c) == (1, 0)


def test_day_starts_at_beijing_midnight():
    at = lambda h, m: day_start(datetime(2026, 12, 23, h, m, tzinfo=timezone.utc))
    assert at(15, 59) == datetime(2026, 12, 22, 16, tzinfo=timezone.utc) and at(16, 0) == datetime(2026, 12, 23, 16, tzinfo=timezone.utc)


def test_failed_free_job_is_given_back_but_still_counts_for_the_site(make_client, mail, sessions, monkeypatch):
    def broken(*a, **k):
        raise LLMError("模型服务出错")

    monkeypatch.setattr(worker_module, "run_pipeline", broken)
    c = make_client(**FREE, daily_free_jobs_total=2)
    login(c, mail)
    for _ in range(2):
        assert c.post("/api/jobs", json=BODY).json()["status"] == "failed" and me(c) == (1, 0)
    r = c.post("/api/jobs", json=BODY)  # 失败也花了钱，全站名额照算，不能靠一直失败白用
    assert r.status_code == 402 and "全站" in r.json()["detail"]
    credit(sessions, jobs=1)  # 充值的不受免费名额影响
    assert c.post("/api/jobs", json=BODY).status_code == 201


def test_refund_goes_back_to_where_it_came_from(sessions):
    with sessions() as s:
        u = User(email="u@example.com")
        s.add(u)
        s.commit()
    run(sessions, lambda s: spend(s, u.id, "job", "j1", free=1))
    run(sessions, lambda s: spend(s, u.id, "job", "j1", free=1))
    assert run(sessions, lambda s: free_left(s, u.id, "job", 1)) == 0
    for _ in range(2):
        run(sessions, lambda s: refund(s, u.id, "job", "j1"))
    assert run(sessions, lambda s: free_left(s, u.id, "job", 1)) == 1 and run(sessions, lambda s: balance(s, u.id))["job"] == 0
    with pytest.raises(HTTPException):
        run(sessions, lambda s: spend(s, u.id, "job", "j2", free=0))


def test_health_tells_the_page_the_rules(make_client):
    h = make_client(**FREE, max_cost_usd=0.3).get("/api/health").json()
    assert h["free_daily_jobs"] == 1 and h["max_cost_usd"] == 0.3


def rejoin(c, mail, sessions):
    assert c.request("DELETE", "/api/me", json={"email": "a@example.com"}).status_code == 204
    with sessions() as s:  # 跳过 60 秒才能重发验证码的限制
        s.execute(update(LoginCode).values(created_at=LoginCode.created_at - timedelta(minutes=2)))
        s.commit()
    return login(c, mail)


def test_deleting_the_account_does_not_reset_the_free_job(make_client, mail, sessions):
    c = make_client(**FREE)
    login(c, mail)
    assert c.post("/api/jobs", json=BODY).status_code == 201
    for _ in range(2):  # 反复注销也一样
        assert rejoin(c, mail, sessions)["free"] == {"job": 0, "try": 3}
    assert c.post("/api/jobs", json=BODY).status_code == 402
    with sessions() as s:
        s.execute(update(UsageLog).values(created_at=UsageLog.created_at - timedelta(days=1)))
        s.commit()
    assert rejoin(c, mail, sessions)["free"]["job"] == 1


def test_deleting_the_account_does_not_reset_the_site_cap(make_client, mail, sessions):
    c = make_client(free_daily_jobs=5, free_daily_tries=5, daily_jobs_total=1, daily_tries_total=1)
    login(c, mail)
    sid = c.post("/api/jobs", json=BODY).json()["result"]["skill_id"]
    assert c.post(f"/api/skills/{sid}/try", json={"input": "帮我复盘"}).status_code == 200
    rejoin(c, mail, sessions)
    r = c.post("/api/jobs", json=BODY)
    assert r.status_code == 429 and "全站" in r.json()["detail"]
    with sessions() as s:
        assert sorted(s.scalars(select(UsageLog.kind))) == ["job", "try"]


def test_usage_log_keeps_no_email_and_is_cleared_after_two_days(make_client, mail, sessions):
    c = make_client(**FREE)
    login(c, mail)
    c.post("/api/jobs", json=BODY)
    with sessions() as s:
        assert "@" not in s.scalar(select(UsageLog.person))
        s.execute(update(UsageLog).values(created_at=UsageLog.created_at - timedelta(days=3)))
        s.commit()
    c.app.state.worker.cleanup()
    with sessions() as s:
        assert s.scalar(select(UsageLog.id)) is None
