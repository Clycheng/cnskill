"""次数流水。所有增减都经过这里，余额不够就不让用。调用方负责提交事务。"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import aliased

from .db import CreditEntry, UsageLog, User, now

KINDS = ("job", "try")
TRIES_PER_JOB = 20
BEIJING = timezone(timedelta(hours=8))
FREE_LOCK = 727003  # 全站免费名额的计数要排队


def balance(s, user_id: str) -> dict[str, int]:
    rows = dict(s.execute(select(CreditEntry.kind, func.sum(CreditEntry.amount)).where(CreditEntry.user_id == user_id).group_by(CreditEntry.kind)).all())
    return {k: int(rows.get(k, 0)) for k in KINDS}


def _add(s, user_id: str, kind: str, amount: int, reason: str, ref: str) -> bool:
    stmt = insert(CreditEntry).values(user_id=user_id, kind=kind, amount=amount, reason=reason, ref=ref).on_conflict_do_nothing()
    return s.execute(stmt.returning(CreditEntry.id)).first() is not None


def _has(s, user_id: str, kind: str, reason: str, ref: str) -> bool:
    return s.scalar(select(CreditEntry.id).where(CreditEntry.user_id == user_id, CreditEntry.kind == kind, CreditEntry.reason == reason, CreditEntry.ref == ref)) is not None


def grant(s, user_id: str, kind: str, amount: int, reason: str, ref: str) -> None:
    if amount > 0:
        _add(s, user_id, kind, amount, reason, ref)


def day_start(at: datetime | None = None) -> datetime:
    """北京时间当天零点。"""
    local = (at or now()).astimezone(BEIJING)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def free_left(s, user_id: str, kind: str, limit: int) -> int:
    back = aliased(CreditEntry)
    returned = exists().where(back.user_id == CreditEntry.user_id, back.kind == CreditEntry.kind, back.ref == CreditEntry.ref, back.reason == "refund")
    used = s.scalar(select(func.count()).select_from(CreditEntry).where(CreditEntry.user_id == user_id, CreditEntry.kind == kind, CreditEntry.reason == "free", CreditEntry.created_at >= day_start(), ~returned))
    return max(0, limit - used)


def _person(email: str) -> str:
    return hashlib.sha256(email.encode()).hexdigest()


def _log(s, user_id: str, kind: str, ref: str, free: bool) -> None:
    s.add(UsageLog(person=_person(s.scalar(select(User.email).where(User.id == user_id))), kind=kind, ref=ref, was_free=free))


def restore_free(s, user: User) -> None:
    """注销后重新注册，当天已经用掉的免费次数照算。"""
    for row in s.scalars(select(UsageLog).where(UsageLog.person == _person(user.email), UsageLog.was_free, ~UsageLog.returned, UsageLog.created_at >= day_start())):
        _add(s, user.id, row.kind, 0, "free", row.ref)


def site_used(kind: str):
    """全站最近 24 小时用掉的次数，失败的和已注销账号的都算。"""
    return select(func.count()).select_from(UsageLog).where(UsageLog.kind == kind, UsageLog.created_at >= now() - timedelta(days=1))


def spend(s, user_id: str, kind: str, ref: str, free: int = 0, site_free: int = 0) -> None:
    """先用当天的免费次数，再用充值的。site_free 是全站每天的免费名额，0 表示不限。"""
    s.execute(select(User.id).where(User.id == user_id).with_for_update())  # 同一账号的扣减排队进行
    if _has(s, user_id, kind, "spend", ref) or _has(s, user_id, kind, "free", ref):
        return
    full = False
    if free_left(s, user_id, kind, free) > 0:
        if site_free > 0:
            s.execute(select(func.pg_advisory_xact_lock(FREE_LOCK)))
            # 失败退回的也算：模型费已经花了
            full = s.scalar(select(func.count()).select_from(UsageLog).where(UsageLog.kind == kind, UsageLog.was_free, UsageLog.created_at >= day_start())) >= site_free
        if not full:
            _add(s, user_id, kind, 0, "free", ref)
            _log(s, user_id, kind, ref, free=True)
            return
    if balance(s, user_id)[kind] < 1:
        what = "生成" if kind == "job" else "试用"
        if full:
            raise HTTPException(402, f"今天全站的免费{what}名额已经用完，请明天再来，或充值后继续")
        raise HTTPException(402, f"今天的免费{what}已经用完，请明天再来，或充值后继续" if free else f"{what}次数不够，请先充值")
    _add(s, user_id, kind, -1, "spend", ref)
    _log(s, user_id, kind, ref, free=False)


def take_back(s, user_id: str, amounts: dict[str, int], ref: str) -> None:
    """退款后收回次数，最多收到 0。"""
    s.execute(select(User.id).where(User.id == user_id).with_for_update())
    left = balance(s, user_id)
    for kind, n in amounts.items():
        _add(s, user_id, kind, -min(n, max(0, left[kind])), "takeback", ref)


def refund(s, user_id: str, kind: str, ref: str) -> None:
    """只退扣过的，而且只退一次。免费的退回免费次数，充值的退回余额。"""
    if _has(s, user_id, kind, "spend", ref):
        _add(s, user_id, kind, 1, "refund", ref)
    elif _has(s, user_id, kind, "free", ref):
        _add(s, user_id, kind, 0, "refund", ref)
        s.execute(update(UsageLog).where(UsageLog.kind == kind, UsageLog.ref == ref).values(returned=True))
