"""Stripe 充值：用户用支付宝或微信付人民币，确认到账后加次数。

加次数只有一个入口 _settle：核对订单号、金额、币种、环境和付款状态，锁住订单，只加一次。
到账通知和用户付完返回页面时的主动查询都走它，先到的生效。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select

from .account import Accounts
from .credits import TRIES_PER_JOB, balance, grant, take_back
from .db import Order, User, new_id, now
from .limits import RateLimiter
from .settings import Settings

log = logging.getLogger("cnskill.payments")
API = "https://api.stripe.com"
VERSION = "2026-12-16.endive"
TOLERANCE = 300
# 按成本定价：每次模型费最多约 2 元，加上 Stripe 每笔 2.9% + 0.3 美元和换汇费
PACKS = {"10": (10, 2500), "30": (30, 7000)}  # 次数，金额（分）


class NewOrder(BaseModel):
    pack: str


def packs(settings: Settings) -> list[dict]:
    if not settings.stripe_secret_key:
        return []
    return [{"id": k, "jobs": jobs, "tries": jobs * TRIES_PER_JOB, "yuan": fen / 100 if fen % 100 else fen // 100} for k, (jobs, fen) in PACKS.items()]


def verify(raw: bytes, header: str, secret: str) -> dict:
    """核对 Stripe-Signature。签名不对或超过 5 分钟的通知一律不认。"""
    parts = [p.split("=", 1) for p in header.split(",") if "=" in p]
    stamp = next((v for k, v in parts if k.strip() == "t"), "")
    if not stamp.isdigit() or abs(time.time() - int(stamp)) > TOLERANCE:
        raise HTTPException(400, "通知已过期")
    want = hmac.new(secret.encode(), stamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    if not any(k.strip() == "v1" and hmac.compare_digest(v.encode(), want.encode()) for k, v in parts):
        raise HTTPException(400, "签名不对")
    return json.loads(raw)


class Payments:
    def __init__(self, settings: Settings, sessions, accounts: Accounts, transport: httpx.BaseTransport | None = None):
        self.settings, self.sessions, self.accounts = settings, sessions, accounts
        self.client = httpx.Client(base_url=API, timeout=20, transport=transport, headers={"Authorization": f"Bearer {settings.stripe_secret_key}", "Stripe-Version": VERSION})
        self.router = self._routes()

    def _call(self, method: str, path: str, **kw) -> dict:
        try:
            r = self.client.request(method, path, **kw)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as exc:
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else exc.__class__.__name__
            log.error("Stripe 请求失败：%s", status)  # 不记录返回内容，里面可能有用户信息
            raise HTTPException(502, "支付服务暂时连不上，请稍后再试") from exc

    def _settle(self, checkout: dict) -> None:
        with self.sessions() as s:
            order = s.scalar(select(Order).where(Order.id == str(checkout.get("client_reference_id"))).with_for_update())
            if order is None or order.status != "pending" or checkout.get("payment_status") != "paid":
                return
            live = "_live_" in self.settings.stripe_secret_key
            if (checkout.get("id"), checkout.get("amount_total"), checkout.get("currency"), checkout.get("livemode")) != (order.checkout_id, order.amount, "cny", live):
                log.error("订单 %s 和付款信息对不上，没有加次数", order.id)
                return
            order.status, order.paid_at, order.payment_intent = "paid", now(), checkout.get("payment_intent")
            if order.user_id is None:
                log.error("订单 %s 已付款，但账号已注销，请在 Stripe 后台退款", order.id)
            else:
                grant(s, order.user_id, "job", order.jobs, "order", order.id)
                grant(s, order.user_id, "try", order.tries, "order", order.id)
            s.commit()

    def _refunded(self, charge: dict) -> None:
        """在 Stripe 后台全额退款后，收回还没用掉的次数。部分退款由站长自己处理。"""
        intent = charge.get("payment_intent")
        if not intent or not charge.get("refunded"):
            return
        with self.sessions() as s:
            order = s.scalar(select(Order).where(Order.payment_intent == intent).with_for_update())
            if order is None or order.status != "paid":
                return
            order.status = "refunded"
            if order.user_id:
                take_back(s, order.user_id, {"job": order.jobs, "try": order.tries}, order.id)
            s.commit()

    def _routes(self) -> APIRouter:
        r = APIRouter(prefix="/api")
        limiter = RateLimiter(20, 3600, "下单太频繁，请一小时后再试")

        @r.post("/orders", status_code=201)
        def create(body: NewOrder, user: User = Depends(self.accounts.current_user)) -> dict:
            if not self.settings.stripe_secret_key:
                raise HTTPException(503, "充值还没有开放")
            if body.pack not in PACKS:
                raise HTTPException(400, "没有这个充值档位")
            limiter.check(user.id)
            jobs, fen = PACKS[body.pack]
            oid = new_id()
            back = f"{self.settings.public_origin}/account"
            checkout = self._call("POST", "/v1/checkout/sessions", headers={"Idempotency-Key": oid}, data={
                "mode": "payment",
                "locale": "zh",
                "client_reference_id": oid,
                "payment_method_types[0]": "alipay",
                "payment_method_types[1]": "wechat_pay",
                "payment_method_options[wechat_pay][client]": "web",
                "line_items[0][quantity]": 1,
                "line_items[0][price_data][currency]": "cny",
                "line_items[0][price_data][unit_amount]": fen,
                "line_items[0][price_data][product_data][name]": f"CNskill {jobs} 次生成（另送 {jobs * TRIES_PER_JOB} 次试用）",
                "success_url": f"{back}?order={oid}",
                "cancel_url": back,
            })
            with self.sessions() as s:
                s.add(Order(id=oid, user_id=user.id, jobs=jobs, tries=jobs * TRIES_PER_JOB, amount=fen, checkout_id=checkout["id"]))
                s.commit()
            return {"id": oid, "url": checkout["url"]}

        @r.get("/orders/{order_id}")
        def look(order_id: str, user: User = Depends(self.accounts.current_user)) -> dict:
            def read() -> Order:
                with self.sessions() as s:
                    order = s.get(Order, order_id)
                if order is None or order.user_id != user.id:
                    raise HTTPException(404, "没有这个订单")
                return order

            order = read()
            if order.status == "pending" and self.settings.stripe_secret_key:
                self._settle(self._call("GET", f"/v1/checkout/sessions/{order.checkout_id}"))
                order = read()
            with self.sessions() as s:
                return {"id": order.id, "status": order.status, "jobs": order.jobs, "tries": order.tries, "credits": balance(s, user.id)}

        @r.post("/stripe/webhook")
        async def webhook(request: Request) -> dict:
            from fastapi.concurrency import run_in_threadpool

            if not self.settings.stripe_webhook_secret:
                raise HTTPException(404, "没有这个页面")
            event = verify(await request.body(), request.headers.get("stripe-signature", ""), self.settings.stripe_webhook_secret)
            obj = event.get("data", {}).get("object", {})
            if event.get("type") in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
                await run_in_threadpool(self._settle, obj)
            elif event.get("type") == "charge.refunded":
                await run_in_threadpool(self._refunded, obj)
            return {"ok": True}

        return r
