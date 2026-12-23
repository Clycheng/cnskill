"""测试用真实 PostgreSQL：有 TEST_DATABASE_URL 就用它，否则启动 pgserver 自带的临时实例。"""
import os
import re
import tempfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from cnskill_api.db import Base, make_session_factory, upgrade
from cnskill_api.main import create_app
from cnskill_api.settings import Settings
from cnskill_gen.mock import MockLLM
from cnskill_gen.retrieve.search import NoSearch

ORIGIN = "http://localhost:3000"


@pytest.fixture(scope="session")
def database_url():
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        upgrade(url)
        yield url
        return
    import pgserver

    with tempfile.TemporaryDirectory(prefix="pg", dir="/tmp") as d:  # 套接字路径不能太长
        server = pgserver.get_server(d, cleanup_mode="stop")
        url = re.sub(r"^postgresql://", "postgresql+psycopg://", server.get_uri())
        upgrade(url)
        yield url
        server.cleanup()


@pytest.fixture
def sessions(database_url):
    factory = make_session_factory(database_url)
    with factory() as s:
        s.execute(text("TRUNCATE " + ", ".join(t.name for t in Base.metadata.sorted_tables) + " CASCADE"))
        s.commit()
    yield factory
    factory.kw["bind"].dispose()


class Mail:
    def __init__(self):
        self.codes = {}

    def send_code(self, email, code):
        self.codes[email] = code


@pytest.fixture
def mail():
    return Mail()


@pytest.fixture
def make_client(database_url, sessions, mail, tmp_path):
    opened = []

    def make(llm=None, app=None, stripe=None, **kw):
        if app is None:
            conf = dict(database_url=database_url, inline_jobs=True, rate_limit_per_minute=0, free_daily_jobs=0, free_daily_tries=0, curated_dir="", admin_emails=["admin@example.com"], work_dir=tmp_path / "work")
            app = create_app(Settings(**{**conf, **kw}), llm=llm or MockLLM(), search=NoSearch(), mailer=mail, stripe=stripe)
        c = TestClient(app, headers={"Origin": ORIGIN})
        c.__enter__()
        opened.append(c)
        return c

    yield make
    for c in opened:
        c.__exit__(None, None, None)


def login(client, mail, email="a@example.com"):
    assert client.post("/api/auth/code", json={"email": email}).status_code == 202
    r = client.post("/api/auth/login", json={"email": email, "code": mail.codes[email.strip().lower()]})
    assert r.status_code == 200, r.text
    return r.json()
