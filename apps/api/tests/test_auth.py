from datetime import timedelta

import pytest
from conftest import login
from sqlalchemy import func, select, update

from cnskill_api.db import Job, LoginCode, LoginSession, User
from cnskill_api.settings import Settings


def shift(sessions, **delta):
    """把验证码的时间往前拨，相当于过了一段时间。"""
    with sessions() as s:
        d = timedelta(**delta)
        s.execute(update(LoginCode).values(created_at=LoginCode.created_at - d, expires_at=LoginCode.expires_at - d))
        s.commit()


def test_login_creates_account_once(make_client, mail, sessions):
    c = make_client()
    first = login(c, mail, " A@Example.com ")
    shift(sessions, seconds=61)
    assert login(c, mail, "a@example.com")["id"] == first["id"]
    assert first["email"] == "a@example.com" and not first["is_admin"]
    assert c.get("/api/me").json()["id"] == first["id"]


def test_code_expires_and_is_single_use(make_client, mail, sessions):
    c = make_client()
    body = {"email": "a@example.com"}
    login(c, mail)
    assert c.post("/api/auth/login", json={**body, "code": mail.codes["a@example.com"]}).status_code == 400
    shift(sessions, seconds=61)
    c.post("/api/auth/code", json=body)
    shift(sessions, minutes=10, seconds=1)
    assert c.post("/api/auth/login", json={**body, "code": mail.codes["a@example.com"]}).status_code == 400


def test_code_locked_after_5_attempts(make_client, mail):
    c = make_client()
    c.post("/api/auth/code", json={"email": "a@example.com"})
    good = mail.codes["a@example.com"]
    bad = "000000" if good != "000000" else "111111"
    for _ in range(5):
        assert c.post("/api/auth/login", json={"email": "a@example.com", "code": bad}).status_code == 400
    assert c.post("/api/auth/login", json={"email": "a@example.com", "code": good}).status_code == 400


def test_resend_within_60_seconds_is_429(make_client):
    c = make_client()
    assert [c.post("/api/auth/code", json={"email": "a@example.com"}).status_code for _ in range(2)] == [202, 429]


def test_ip_limit_on_codes(make_client):
    c = make_client()
    codes = [c.post("/api/auth/code", json={"email": f"u{i}@example.com"}).status_code for i in range(21)]
    assert codes == [202] * 20 + [429]


def test_mail_failure_voids_the_code(make_client, mail, monkeypatch):
    c = make_client()

    def broken(email, code):
        mail.codes[email] = code
        raise OSError("smtp down")

    monkeypatch.setattr(mail, "send_code", broken)
    assert c.post("/api/auth/code", json={"email": "a@example.com"}).status_code == 502
    assert c.post("/api/auth/login", json={"email": "a@example.com", "code": mail.codes["a@example.com"]}).status_code == 400


PROD = dict(app_env="production", secret_key="x" * 32, public_origin="https://cnskill.example.com", smtp_host="smtp.example.com", smtp_from="no-reply@example.com")


def test_cookie_flags_in_production(make_client, mail):
    c = make_client(**PROD)
    h = {"Origin": PROD["public_origin"]}
    c.post("/api/auth/code", json={"email": "a@example.com"}, headers=h)
    r = c.post("/api/auth/login", json={"email": "a@example.com", "code": mail.codes["a@example.com"]}, headers=h)
    cookie = r.headers["set-cookie"].lower()
    for flag in ("httponly", "secure", "samesite=lax", "max-age=2592000"):
        assert flag in cookie


@pytest.mark.parametrize("name,bad", [("secret_key", "short"), ("smtp_host", ""), ("smtp_from", ""), ("public_origin", "http://x"), ("database_url", "")])
def test_production_requires_settings(name, bad):
    with pytest.raises(RuntimeError, match=name.upper()):
        Settings(**{"database_url": "postgresql+psycopg://x", **PROD, name: bad})


def test_database_has_no_plain_code_or_token(make_client, mail, sessions):
    c = make_client()
    login(c, mail)
    with sessions() as s:
        assert mail.codes["a@example.com"] not in s.scalar(select(LoginCode.code_hash))
        assert s.scalar(select(LoginSession.token_hash)) != c.cookies["cnskill_session"]


def test_wrong_or_missing_origin_is_403(make_client):
    c = make_client()
    assert c.post("/api/auth/code", json={"email": "a@example.com"}, headers={"Origin": "https://evil.example"}).status_code == 403
    del c.headers["Origin"]
    assert c.post("/api/auth/code", json={"email": "a@example.com"}).status_code == 403


def test_logout_all_revokes_other_sessions(make_client, mail, sessions):
    a = make_client()
    login(a, mail)
    b = make_client(app=a.app)
    shift(sessions, seconds=61)
    login(b, mail)
    assert a.post("/api/auth/logout-all").status_code == 204
    assert b.get("/api/me").status_code == 401


def test_logout_only_ends_this_session(make_client, mail, sessions):
    a = make_client()
    login(a, mail)
    b = make_client(app=a.app)
    shift(sessions, seconds=61)
    login(b, mail)
    a.post("/api/auth/logout")
    assert (a.get("/api/me").status_code, b.get("/api/me").status_code) == (401, 200)


def test_disabled_account_is_blocked(make_client, mail, sessions):
    c = make_client()
    login(c, mail)
    with sessions() as s:
        s.execute(update(User).values(disabled_at=func.now()))
        s.commit()
    assert c.get("/api/me").status_code == 403


def test_delete_account_needs_matching_email(make_client, mail, sessions):
    c = make_client()
    login(c, mail)
    assert c.request("DELETE", "/api/me", json={"email": "b@example.com"}).status_code == 400
    assert c.request("DELETE", "/api/me", json={"email": "a@example.com"}).status_code == 204
    with sessions() as s:
        assert [s.scalar(select(func.count()).select_from(t)) for t in (User, LoginSession, Job)] == [0, 0, 0]
