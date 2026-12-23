"""每个带 id 的接口：陌生人 404，未登录 401（公开内容除外）。"""
import pytest
from conftest import login
from test_api import BODY, credit, upload

CASES = {
    ("GET", "/api/orders/{order_id}"): (401, 404),
    ("GET", "/api/jobs/{job_id}"): (401, 404),
    ("POST", "/api/jobs/{job_id}/answers"): (401, 404),
    ("GET", "/api/jobs/{job_id}/events"): (401, 404),
    ("DELETE", "/api/materials/{material_id}"): (401, 404),
    ("DELETE", "/api/skills/{skill_id}"): (401, 404),
    ("POST", "/api/skills/{skill_id}/try"): (401, 404),
    ("GET", "/api/skills/{skill_id}"): (404, 404),
    ("GET", "/api/skills/{skill_id}/versions/{version}"): (404, 404),
    ("GET", "/api/skills/{skill_id}/versions/{version}/files/{path:path}"): (404, 404),
    ("GET", "/api/skills/{skill_id}/versions/{version}/download"): (404, 404),
}
JSON = {"answers": {"answers": {}, "skip": True}, "try": {"input": "x"}}


def test_strangers_and_visitors_get_nothing(make_client, mail, sessions):
    a = make_client()
    login(a, mail)
    credit(sessions)
    mid = upload(a)
    job = a.post("/api/jobs", json={**BODY, "material_ids": [mid]}).json()
    assert job["status"] == "succeeded", job["error"]
    ids = {"job_id": job["id"], "material_id": mid, "skill_id": job["result"]["skill_id"], "version": "0.1.0", "path:path": "SKILL.md"}
    visitor, stranger = make_client(app=a.app), make_client(app=a.app)
    login(stranger, mail, "b@example.com")
    credit(sessions, "b@example.com")
    for (method, path), want in CASES.items():
        url = path
        for k, v in ids.items():
            url = url.replace("{%s}" % k, v)
        body = JSON.get(path.rsplit("/", 1)[-1])
        assert tuple(c.request(method, url, json=body).status_code for c in (visitor, stranger)) == want, (method, path)
    # 别人的 id 也不能塞进自己的任务
    assert stranger.get("/api/me").json()["credits"] == {"job": 5, "try": 3}  # 没碰到内容，也不扣次数
    assert stranger.post("/api/jobs", json={**BODY, "material_ids": [mid]}).status_code == 400
    assert stranger.post("/api/jobs", json={**BODY, "skill_id": ids["skill_id"]}).status_code == 404
    assert stranger.get("/api/me").json()["credits"]["job"] == 5
    assert visitor.get("/api/skills").json() == [] and stranger.get("/api/my/skills").json() == [] == stranger.get("/api/my/jobs").json()


@pytest.mark.parametrize("method,path", [("POST", "/api/jobs"), ("POST", "/api/materials"), ("GET", "/api/my/skills"), ("GET", "/api/my/jobs"), ("GET", "/api/my/materials"), ("POST", "/api/redeem"), ("GET", "/api/me")])
def test_login_required(make_client, method, path):
    assert make_client().request(method, path, json={**BODY, "code": "x"}).status_code == 401


def test_every_route_with_an_id_is_covered(make_client):
    paths = make_client().get("/openapi.json").json()["paths"]
    found = {(m.upper(), p) for p, ops in paths.items() if "{" in p for m in ops}
    assert found == {(m, p.replace(":path", "")) for m, p in CASES}
