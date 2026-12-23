"""数据库表（SQLAlchemy 2 + PostgreSQL）。表结构由 migrations/ 里的 Alembic 脚本创建。"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


def now() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid.uuid4().hex


class Base(DeclarativeBase):
    pass


def _id():
    return mapped_column(String(64), primary_key=True, default=new_id)


def _time(**kw):
    return mapped_column(DateTime(timezone=True), default=now, **kw)


def _owner(**kw):
    return mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, **kw)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = _id()
    email: Mapped[str] = mapped_column(String(254), unique=True)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _time()


class LoginCode(Base):
    __tablename__ = "login_codes"
    id: Mapped[str] = _id()
    email: Mapped[str] = mapped_column(String(254), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = _time()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoginSession(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = _owner()
    created_at: Mapped[datetime] = _time()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CreditEntry(Base):
    """次数流水，余额是各行之和。同一件事（reason + ref）只能记一次。"""

    __tablename__ = "credit_entries"
    __table_args__ = (UniqueConstraint("user_id", "kind", "reason", "ref"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = _owner()
    kind: Mapped[str] = mapped_column(String(10))  # job / try
    amount: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(20))  # code / order / spend / free / refund / takeback
    ref: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = _time(index=True)


class UsageLog(Base):
    """每次用掉的次数，和账号脱钩：注销账号不能让每日限额重新计算。只存邮箱的哈希，两天后清掉。"""

    __tablename__ = "usage_log"
    __table_args__ = (UniqueConstraint("kind", "ref"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    person: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # job / try
    ref: Mapped[str] = mapped_column(String(64))
    was_free: Mapped[bool] = mapped_column(Boolean)
    returned: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _time(index=True)


class RedeemCode(Base):
    __tablename__ = "redeem_codes"
    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    hint: Mapped[str] = mapped_column(String(4))  # 最后四位，方便管理员辨认
    jobs: Mapped[int] = mapped_column(Integer)
    tries: Mapped[int] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = _time()
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    used_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Order(Base):
    """充值订单。账号注销后订单仍保留，方便对账。"""

    __tablename__ = "orders"
    id: Mapped[str] = _id()
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    jobs: Mapped[int] = mapped_column(Integer)
    tries: Mapped[int] = mapped_column(Integer)
    amount: Mapped[int] = mapped_column(Integer)  # 人民币，单位分
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending / paid / refunded
    checkout_id: Mapped[str] = mapped_column(String(255), unique=True)
    payment_intent: Mapped[str | None] = mapped_column(String(255), unique=True)
    created_at: Mapped[datetime] = _time()
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Material(Base):
    """用户上传的资料。文档只存提取出的文字；音视频要等生成时才转文字，原文件暂存在 data，一天后清掉。"""

    __tablename__ = "materials"
    id: Mapped[str] = _id()
    owner_id: Mapped[str] = _owner()
    filename: Mapped[str] = mapped_column(String(255))
    content_hash: Mapped[str] = mapped_column(String(64))
    document: Mapped[dict | None] = mapped_column(JSONB)
    data: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    size: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = _time()


class Skill(Base):
    __tablename__ = "skills"
    __table_args__ = (UniqueConstraint("owner_id", "slug"),)
    id: Mapped[str] = _id()  # 人工收录的 id 就是名称，保住旧地址
    owner_id: Mapped[str | None] = _owner()  # 空表示人工收录
    public: Mapped[bool] = mapped_column(Boolean, default=False)
    slug: Mapped[str] = mapped_column(String(64))
    name_zh: Mapped[str] = mapped_column(String(80), default="")
    description_zh: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[list] = mapped_column(JSONB, default=list)
    latest_version: Mapped[str | None] = mapped_column(String(20))  # 空表示名称已占用、还在生成
    created_at: Mapped[datetime] = _time()
    updated_at: Mapped[datetime] = _time(onupdate=now)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = _id()
    owner_id: Mapped[str] = _owner()
    requirement: Mapped[str] = mapped_column(Text)
    answers: Mapped[dict] = mapped_column(JSONB, default=dict)
    material_ids: Mapped[list] = mapped_column(JSONB, default=list)
    urls: Mapped[list] = mapped_column(JSONB, default=list)
    use_search: Mapped[bool] = mapped_column(Boolean, default=False)
    skip_questions: Mapped[bool] = mapped_column(Boolean, default=False)
    # queued / running / needs_input / succeeded / failed
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    plan: Mapped[dict | None] = mapped_column(JSONB)
    questions: Mapped[list] = mapped_column(JSONB, default=list)
    error: Mapped[str | None] = mapped_column(Text)
    skill_id: Mapped[str | None] = mapped_column(ForeignKey("skills.id", ondelete="SET NULL"), index=True)
    result_version: Mapped[str | None] = mapped_column(String(20))
    stats: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _time(index=True)
    updated_at: Mapped[datetime] = _time(onupdate=now)


class JobEvent(Base):
    __tablename__ = "job_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    data: Mapped[dict] = mapped_column(JSONB)


class SkillVersion(Base):
    __tablename__ = "skill_versions"
    __table_args__ = (UniqueConstraint("skill_id", "version"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    skill_id: Mapped[str] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"), index=True)
    version: Mapped[str] = mapped_column(String(20))
    job_id: Mapped[str | None] = mapped_column(String(64))
    mode: Mapped[str] = mapped_column(String(10))
    passed: Mapped[bool] = mapped_column(Boolean)
    report: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _time()


class Blob(Base):
    __tablename__ = "blobs"
    hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    size: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary)


class VersionFile(Base):
    __tablename__ = "version_files"
    version_id: Mapped[int] = mapped_column(ForeignKey("skill_versions.id", ondelete="CASCADE"), primary_key=True)
    path: Mapped[str] = mapped_column(String(500), primary_key=True)
    blob_hash: Mapped[str] = mapped_column(ForeignKey("blobs.hash", ondelete="RESTRICT"), index=True)


def make_session_factory(url: str) -> sessionmaker:
    return sessionmaker(create_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=20), expire_on_commit=False)


def alembic_config(url: str):
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    cfg.attributes["url"] = url  # 不走 set_main_option，密码里的 % 会被当成占位符
    return cfg


def upgrade(url: str) -> None:
    from alembic import command

    command.upgrade(alembic_config(url), "head")
