from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from conftest import login
from fastapi import HTTPException

from cnskill_api.credits import balance, grant, refund, spend
from cnskill_api.db import User, now


@pytest.fixture
def uid(sessions):
    with sessions() as s:
        u = User(email="u@example.com")
        s.add(u)
        s.commit()
        return u.id


def run(sessions, fn, *a):
    with sessions() as s:
        out = fn(s, *a)
        s.commit()
        return out


def test_spend_refund_and_same_ref_counts_once(sessions, uid):
    run(sessions, grant, uid, "job", 2, "code", "c1")
    run(sessions, grant, uid, "job", 2, "code", "c1")
    run(sessions, spend, uid, "job", "j1")
    run(sessions, spend, uid, "job", "j1")
    assert run(sessions, balance, uid) == {"job": 1, "try": 0}
    run(sessions, refund, uid, "job", "j1")
    run(sessions, refund, uid, "job", "j1")
    run(sessions, refund, uid, "job", "never-spent")
    assert run(sessions, balance, uid)["job"] == 2


def test_empty_balance_is_402(sessions, uid):
    with pytest.raises(HTTPException) as e:
        run(sessions, spend, uid, "job", "j1")
    assert e.value.status_code == 402


def test_20_requests_for_the_last_credit(sessions, uid):
    run(sessions, grant, uid, "job", 1, "code", "c1")

    def one(i):
        try:
            run(sessions, spend, uid, "job", f"j{i}")
            return True
        except HTTPException:
            return False

    with ThreadPoolExecutor(10) as pool:
        assert sum(pool.map(one, range(20))) == 1
    assert run(sessions, balance, uid)["job"] == 0


def admin(make_client, mail):
    c = make_client()
    assert login(c, mail, "admin@example.com")["is_admin"]
    return c


def test_redeem_code_gives_jobs_and_tries_once(make_client, mail):
    a = admin(make_client, mail)
    [code] = a.post("/api/admin/codes", json={"jobs": 5, "count": 1, "note": "测试"}).json()["codes"]
    u = make_client(app=a.app)
    login(u, mail)
    r = u.post("/api/redeem", json={"code": f" {code.lower()} "})
    assert r.json()["credits"] == {"job": 5, "try": 100}
    assert u.post("/api/redeem", json={"code": code}).status_code == 400
    assert a.post("/api/redeem", json={"code": code}).status_code == 400
    listed = a.get("/api/admin/codes").json()
    assert listed[0]["used_at"] and code not in str(listed)


def test_two_people_race_for_one_code(make_client, mail):
    a = admin(make_client, mail)
    [code] = a.post("/api/admin/codes", json={"jobs": 1}).json()["codes"]
    people = [make_client(app=a.app) for _ in range(4)]
    for i, p in enumerate(people):
        login(p, mail, f"p{i}@example.com")
    with ThreadPoolExecutor(4) as pool:
        assert sorted(pool.map(lambda p: p.post("/api/redeem", json={"code": code}).status_code, people)) == [200, 400, 400, 400]


def test_expired_code(make_client, mail):
    a = admin(make_client, mail)
    past = (now() - timedelta(days=1)).isoformat()
    [code] = a.post("/api/admin/codes", json={"jobs": 1, "expires_at": past}).json()["codes"]
    assert a.post("/api/redeem", json={"code": code}).status_code == 400


def test_only_admin_makes_codes(make_client, mail):
    c = make_client()
    assert c.post("/api/admin/codes", json={"jobs": 1}).status_code == 401
    login(c, mail)
    assert c.post("/api/admin/codes", json={"jobs": 1}).status_code == 404
    assert c.get("/api/admin/codes").status_code == 404
