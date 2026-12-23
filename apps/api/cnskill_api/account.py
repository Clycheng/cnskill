"""邮箱验证码登录、会话、次数兑换。"""
from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from .credits import TRIES_PER_JOB, balance, free_left, grant, restore_free
from .db import LoginCode, LoginSession, RedeemCode, User, now
from .limits import RateLimiter
from .mailer import Mailer
from .settings import Settings

log = logging.getLogger("cnskill.account")
COOKIE = "cnskill_session"
SESSION_DAYS = 30
CODE_MINUTES = 10
MAX_ATTEMPTS = 5
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # 去掉容易看错的 I L O 0 1
WRONG_CODE = "验证码不正确或已过期"


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class Email(BaseModel):
    email: str = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not re.fullmatch(r"[^\s@<>,;:\"]+@[^\s@<>,;:\"]+\.[^\s@<>,;:\".]+", v):
            raise ValueError("邮箱格式不对")
        return v


class Login(Email):
    code: str = Field(max_length=20)


class Redeem(BaseModel):
    code: str = Field(max_length=60)


class NewCodes(BaseModel):
    jobs: int = Field(ge=1, le=1000)
    count: int = Field(default=1, ge=1, le=200)
    note: str = Field(default="", max_length=200)
    expires_at: datetime | None = None


class Accounts:
    def __init__(self, settings: Settings, sessions, mailer: Mailer):
        self.settings, self.sessions, self.mailer = settings, sessions, mailer
        self.router = self._routes()

    # ---------- 依赖 ----------
    def check_origin(self, request: Request) -> None:
        """写操作必须来自本站页面，防止别的网站借用登录状态。"""
        if request.url.path == "/api/stripe/webhook":  # 由 Stripe 服务器发来，改用签名核对
            return
        if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("origin") != self.settings.public_origin:
            raise HTTPException(403, "请求来源不对，请在本站页面里操作")

    def optional_user(self, request: Request) -> User | None:
        token = request.cookies.get(COOKIE)
        if not token:
            return None
        with self.sessions() as s:
            user = s.scalar(select(User).join(LoginSession, LoginSession.user_id == User.id).where(LoginSession.token_hash == digest(token), LoginSession.expires_at > now()))
        if user and user.disabled_at:
            raise HTTPException(403, "账号已停用")
        return user

    def current_user(self, request: Request) -> User:
        user = self.optional_user(request)
        if not user:
            raise HTTPException(401, "请先登录")
        return user

    def is_admin(self, user: User) -> bool:
        return user.email in self.settings.admin_emails

    def admin(self, request: Request) -> User:
        user = self.current_user(request)
        if not self.is_admin(user):
            raise HTTPException(404, "没有这个页面")
        return user

    def me(self, s, user: User) -> dict:
        free = {"job": free_left(s, user.id, "job", self.settings.free_daily_jobs), "try": free_left(s, user.id, "try", self.settings.free_daily_tries)}
        return {"id": user.id, "email": user.email, "is_admin": self.is_admin(user), "credits": balance(s, user.id), "free": free}

    def _hash_code(self, email: str, code: str) -> str:
        return hmac.new(self.settings.secret_key.encode(), f"{email}:{code}".encode(), hashlib.sha256).hexdigest()

    # ---------- 接口 ----------
    def _routes(self) -> APIRouter:
        r = APIRouter(prefix="/api")
        ip_codes = RateLimiter(20, 3600, "获取验证码太频繁，请一小时后再试")
        ip_tries = RateLimiter(60, 3600, "尝试次数太多，请一小时后再试")
        redeems = RateLimiter(20, 3600, "尝试次数太多，请一小时后再试")
        ip = lambda request: request.client.host if request.client else "unknown"

        @r.post("/auth/code", status_code=202)
        def send_code(body: Email, request: Request) -> dict:
            ip_codes.check(ip(request))
            code = f"{secrets.randbelow(10**6):06d}"
            with self.sessions() as s:
                s.execute(select(func.pg_advisory_xact_lock(func.hashtext(body.email))))
                if s.scalar(select(LoginCode.id).where(LoginCode.email == body.email, LoginCode.created_at > now() - timedelta(seconds=60)).limit(1)):
                    raise HTTPException(429, "验证码刚刚发过，请 60 秒后再试")
                s.execute(update(LoginCode).where(LoginCode.email == body.email, LoginCode.used_at.is_(None)).values(used_at=now()))  # 旧验证码作废
                row = LoginCode(email=body.email, code_hash=self._hash_code(body.email, code), expires_at=now() + timedelta(minutes=CODE_MINUTES))
                s.add(row)
                s.commit()
            try:
                self.mailer.send_code(body.email, code)
            except Exception as exc:
                log.error("验证码邮件发送失败：%s", exc.__class__.__name__)
                with self.sessions() as s:
                    s.execute(delete(LoginCode).where(LoginCode.id == row.id))
                    s.commit()
                raise HTTPException(502, "验证码没有发出去，请稍后再试") from exc
            return {"detail": "验证码已发送，10 分钟内有效"}

        @r.post("/auth/login")
        def login(body: Login, request: Request, response: Response) -> dict:
            ip_tries.check(ip(request))
            with self.sessions() as s:
                row = s.scalar(select(LoginCode).where(LoginCode.email == body.email, LoginCode.used_at.is_(None), LoginCode.expires_at > now()).order_by(LoginCode.created_at.desc()).limit(1).with_for_update())
                if not row or row.attempts >= MAX_ATTEMPTS:
                    raise HTTPException(400, WRONG_CODE)
                row.attempts += 1
                if not hmac.compare_digest(row.code_hash, self._hash_code(body.email, body.code.strip())):
                    s.commit()
                    raise HTTPException(400, WRONG_CODE)
                row.used_at = now()
                created = s.scalar(insert(User).values(email=body.email).on_conflict_do_nothing(index_elements=["email"]).returning(User.id))
                user = s.scalar(select(User).where(User.email == body.email))
                if created:
                    restore_free(s, user)
                if user.disabled_at:
                    s.commit()
                    raise HTTPException(403, "账号已停用")
                token = secrets.token_urlsafe(32)
                s.add(LoginSession(token_hash=digest(token), user_id=user.id, expires_at=now() + timedelta(days=SESSION_DAYS)))
                s.commit()
                out = self.me(s, user)
            response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, secure=self.settings.app_env == "production", samesite="lax", path="/")
            return out

        @r.post("/auth/logout", status_code=204)
        def logout(request: Request, response: Response) -> None:
            with self.sessions() as s:
                s.execute(delete(LoginSession).where(LoginSession.token_hash == digest(request.cookies.get(COOKIE, ""))))
                s.commit()
            response.delete_cookie(COOKIE, path="/")

        @r.post("/auth/logout-all", status_code=204)
        def logout_all(response: Response, user: User = Depends(self.current_user)) -> None:
            with self.sessions() as s:
                s.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
                s.commit()
            response.delete_cookie(COOKIE, path="/")

        @r.get("/me")
        def me(user: User = Depends(self.current_user)) -> dict:
            with self.sessions() as s:
                return self.me(s, user)

        @r.delete("/me", status_code=204)
        def delete_me(body: Email, response: Response, user: User = Depends(self.current_user)) -> None:
            if body.email != user.email:
                raise HTTPException(400, "邮箱和当前账号不一致")
            with self.sessions() as s:
                s.execute(delete(User).where(User.id == user.id))
                s.commit()
            response.delete_cookie(COOKIE, path="/")

        @r.post("/redeem")
        def redeem(body: Redeem, user: User = Depends(self.current_user)) -> dict:
            redeems.check(user.id)
            code = re.sub(r"[^A-Z0-9]", "", body.code.upper())
            with self.sessions() as s:
                row = s.scalar(select(RedeemCode).where(RedeemCode.code_hash == digest(code)).with_for_update())
                if not row or row.used_at or (row.expires_at and row.expires_at <= now()):
                    raise HTTPException(400, "兑换码不正确、已用过或已过期")
                row.used_by, row.used_at = user.id, now()
                grant(s, user.id, "job", row.jobs, "code", row.code_hash)
                grant(s, user.id, "try", row.tries, "code", row.code_hash)
                s.commit()
                return {**self.me(s, user), "added": {"job": row.jobs, "try": row.tries}}

        @r.post("/admin/codes", status_code=201)
        def new_codes(body: NewCodes, _: User = Depends(self.admin)) -> dict:
            if body.expires_at and body.expires_at.tzinfo is None:
                raise HTTPException(400, "到期时间要带时区")
            codes = ["".join(secrets.choice(ALPHABET) for _ in range(16)) for _ in range(body.count)]
            with self.sessions() as s:
                s.add_all(RedeemCode(code_hash=digest(c), hint=c[-4:], jobs=body.jobs, tries=body.jobs * TRIES_PER_JOB, note=body.note, expires_at=body.expires_at) for c in codes)
                s.commit()
            return {"codes": ["-".join(c[i : i + 4] for i in range(0, 16, 4)) for c in codes]}

        @r.get("/admin/codes")
        def list_codes(_: User = Depends(self.admin)) -> list[dict]:
            with self.sessions() as s:
                rows = s.execute(select(RedeemCode, User.email).outerjoin(User, User.id == RedeemCode.used_by).order_by(RedeemCode.created_at.desc()).limit(200)).all()
            iso = lambda d: d.isoformat() if d else None
            return [{"hint": c.hint, "jobs": c.jobs, "tries": c.tries, "note": c.note, "created_at": iso(c.created_at), "expires_at": iso(c.expires_at), "used_at": iso(c.used_at), "used_by": email} for c, email in rows]

        return r
