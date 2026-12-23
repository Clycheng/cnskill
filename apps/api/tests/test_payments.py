import hashlib
import hmac
import json
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs

import httpx
import pytest
from conftest import login
from sqlalchemy import select

from cnskill_api.db import Order, User
from cnskill_api.settings import Settings

SECRET = "whsec_test"
PAY = {"stripe_secret_key": "sk_test_x", "stripe_webhook_secret": SECRET}


class Stripe:
    """假的 Stripe：记住收到的参数，按测试需要返回付款状态。"""

    def __init__(self):
        self.sessions, self.keys, self.down = {}, [], False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            return httpx.Response(500, json={"error": {"message": "secret detail"}})
        assert request.headers["authorization"] == "Bearer sk_test_x"
        if request.method == "POST" and request.url.path == "/v1/checkout/sessions":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            self.keys.append(request.headers["idempotency-key"])
            sid = f"cs_{len(self.sessions)}"
            self.sessions[sid] = {
                "id": sid,
                "url": f"https://checkout.stripe.com/{sid}",
                "form": form,
                "payment_status": "unpaid",
                "amount_total": int(form["line_items[0][price_data][unit_amount]"]),
                "currency": "cny",
                "livemode": False,
                "client_reference_id": form["client_reference_id"],
                "payment_intent": None,
            }
            return httpx.Response(200, json=self.sessions[sid])
        return httpx.Response(200, json=self.sessions[request.url.path.rsplit("/", 1)[-1]])

    def pay(self, sid, **change):
        self.sessions[sid].update({"payment_status": "paid", "payment_intent": f"pi_{sid}", **change})
        return {"type": "checkout.session.completed", "livemode": False, "data": {"object": self.sessions[sid]}}


@pytest.fixture
def stripe():
    return Stripe()


@pytest.fixture
def shop(make_client, mail, stripe):
    c = make_client(stripe=httpx.MockTransport(stripe), **PAY)
    login(c, mail)
    return c


def send(c, event, secret=SECRET, at=None, body=None):
    raw = json.dumps(event).encode()
    t = int(at or time.time())
    sig = hmac.new(secret.encode(), f"{t}.".encode() + raw, hashlib.sha256).hexdigest()
    return c.post("/api/stripe/webhook", content=body or raw, headers={"Stripe-Signature": f"t={t},v1=bad,v1={sig}", "Origin": ""}).status_code


def buy(c, stripe, pack="10"):
    r = c.post("/api/orders", json={"pack": pack})
    assert r.status_code == 201, r.text
    return r.json(), list(stripe.sessions)[-1]


def credits(c):
    return c.get("/api/me").json()["credits"]


def test_checkout_uses_alipay_and_wechat_in_cny(shop, stripe):
    order, sid = buy(shop, stripe)
    form = stripe.sessions[sid]["form"]
    assert order["url"] == f"https://checkout.stripe.com/{sid}"
    assert (form["payment_method_types[0]"], form["payment_method_types[1]"], form["payment_method_options[wechat_pay][client]"]) == ("alipay", "wechat_pay", "web")
    assert (form["line_items[0][price_data][unit_amount]"], form["line_items[0][price_data][currency]"], form["mode"]) == ("2500", "cny", "payment")
    assert form["client_reference_id"] == order["id"] == stripe.keys[0] and order["id"] in form["success_url"]
    assert credits(shop) == {"job": 0, "try": 0}


def test_paid_notice_adds_credits_exactly_once(shop, stripe):
    _, sid = buy(shop, stripe)
    event = stripe.pay(sid)
    with ThreadPoolExecutor(5) as pool:
        assert set(pool.map(lambda _: send(shop, event), range(5))) == {200}
    assert credits(shop) == {"job": 10, "try": 200}


def test_forged_old_or_changed_notices_are_rejected(shop, stripe):
    _, sid = buy(shop, stripe)
    event = stripe.pay(sid)
    assert send(shop, event, secret="whsec_other") == 400
    assert send(shop, event, at=time.time() - 301) == 400
    assert send(shop, event, body=b'{"type":"checkout.session.completed"}') == 400
    assert shop.post("/api/stripe/webhook", content=b"{}", headers={"Origin": ""}).status_code == 400
    assert credits(shop)["job"] == 0


@pytest.mark.parametrize("change", [{"payment_status": "unpaid"}, {"amount_total": 1}, {"currency": "usd"}, {"livemode": True}, {"client_reference_id": "nope"}, {"id": "cs_other"}])
def test_notice_that_does_not_match_the_order_adds_nothing(shop, stripe, change):
    _, sid = buy(shop, stripe)
    assert send(shop, stripe.pay(sid, **change)) == 200
    assert credits(shop)["job"] == 0


def test_return_page_confirms_when_notice_is_late(shop, stripe):
    order, sid = buy(shop, stripe, "30")
    look = lambda: shop.get(f"/api/orders/{order['id']}").json()["status"]
    assert look() == "pending"
    event = stripe.pay(sid)
    assert look() == "paid" and credits(shop) == {"job": 30, "try": 600}
    assert send(shop, event) == 200 and credits(shop)["job"] == 30


def test_full_refund_takes_back_unused_credits_once(shop, stripe, sessions):
    _, sid = buy(shop, stripe)
    send(shop, stripe.pay(sid))
    shop.post("/api/jobs", json={"requirement": "把复盘方法蒸馏成一个项目复盘 Skill"})
    assert credits(shop)["job"] == 9
    event = {"type": "charge.refunded", "livemode": False, "data": {"object": {"payment_intent": f"pi_{sid}", "refunded": False}}}
    assert send(shop, event) == 200 and credits(shop)["job"] == 9  # 部分退款由站长自己处理
    event["data"]["object"]["refunded"] = True
    assert [send(shop, event), send(shop, event)] == [200, 200]
    assert credits(shop) == {"job": 0, "try": 0}
    with sessions() as s:
        assert s.scalar(select(Order.status)) == "refunded"


def test_orders_are_private(shop, stripe, make_client, mail):
    order, _ = buy(shop, stripe)
    other = make_client(app=shop.app)
    assert other.get(f"/api/orders/{order['id']}").status_code == 401 == other.post("/api/orders", json={"pack": "10"}).status_code
    login(other, mail, "b@example.com")
    assert other.get(f"/api/orders/{order['id']}").status_code == 404


def test_bad_pack_provider_down_and_not_enabled(shop, stripe, make_client, mail):
    assert shop.post("/api/orders", json={"pack": "9999"}).status_code == 400
    stripe.down = True
    r = shop.post("/api/orders", json={"pack": "10"})
    assert r.status_code == 502 and "secret" not in r.text
    off = make_client()
    login(off, mail, "c@example.com")
    assert off.post("/api/orders", json={"pack": "10"}).status_code == 503
    assert off.get("/api/health").json()["packs"] == [] and [p["yuan"] for p in shop.get("/api/health").json()["packs"]] == [25, 70]


def test_order_record_survives_account_deletion(shop, stripe, sessions):
    _, sid = buy(shop, stripe)
    event = stripe.pay(sid)
    assert shop.request("DELETE", "/api/me", json={"email": "a@example.com"}).status_code == 204
    assert send(shop, event) == 200
    with sessions() as s:
        order = s.scalar(select(Order))
        assert order.user_id is None and order.status == "paid" and s.scalar(select(User)) is None


def test_key_without_webhook_secret_is_refused():
    with pytest.raises(RuntimeError, match="STRIPE_WEBHOOK_SECRET"):
        Settings(stripe_secret_key="sk_test_x", stripe_webhook_secret="")
