"""花费：每次调用都记账，发出请求前先看够不够，到上限就停。"""
from __future__ import annotations

import os
import threading
from collections import defaultdict
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from .llm import LLM, LLMError, LLMUnavailable, build_fast_llm, build_judge_llm

# 只有判断、不写内容的小任务。配了便宜模型时交给它，写卡片、做题、出题和核对原文都不在里面。
SIMPLE = {"s0_voices", "s15_topic", "s2_readable", "s4_pick"}
RESERVE = 4000  # 回答还没回来时，先按这么多 token 预留


class BudgetExceeded(LLMUnavailable):
    """花费到了上限。和服务中断一样处理：停下，已完成的部分保留。"""


@dataclass(frozen=True)
class Price:
    """每百万 token 的美元价格。"""

    input: float
    cached: float
    output: float

    def cost(self, sent: float, cached: float, got: float) -> float:
        return ((sent - cached) * self.input + cached * self.cached + got * self.output) / 1e6


FREE = Price(0, 0, 0)
OFFICIAL = {  # 2026-12-22 核对过两家的价目页。DeepSeek 分时计价，这里取高峰价，空闲时段是一半
    "api.openai.com": {"gpt-4.1": Price(2, 0.5, 8), "gpt-4.1-mini": Price(0.4, 0.1, 1.6)},
    "api.deepseek.com": {"deepseek-flash": Price(0.3, 0.006, 1.2), "deepseek-v4-pro": Price(1.32, 0.044, 3.96)},
}


def price_for(model: str, base_url: str, prefix: str = "LLM_PRICE") -> Price | None:
    """先用环境变量里填的单价；没填时只认官方地址，中转服务的价格不一样，不能套用。"""
    sent, cached, got = (os.environ.get(f"{prefix}_{k}", "").strip() for k in ("INPUT", "CACHED", "OUTPUT"))
    if sent and got:
        return Price(float(sent), float(cached or sent), float(got))
    return OFFICIAL.get(urlparse(base_url).hostname or "", {}).get(model)


def guess_tokens(text: str) -> int:
    """服务没报用量时的估算：非英文按一字一个 token，宁可多算。"""
    wide = sum(ord(c) > 0x2E7F for c in text)
    return wide + -(-(len(text) - wide) // 3)


class Meter:
    """一次任务的总账。多个线程、多个模型共用一本。"""

    def __init__(self, limit: float = 0):
        self.limit, self.spent, self._held = limit, 0.0, 0.0
        self._lock = threading.Lock()
        self._tasks: dict[str, dict[str, float]] = defaultdict(lambda: {"calls": 0, "input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "cost_usd": 0.0})
        self._guessed = 0

    def hold(self, amount: float) -> None:
        with self._lock:
            if self.limit and self.spent + self._held + amount > self.limit:
                raise BudgetExceeded(f"已花约 {self.spent:.2f} 美元，再问下去会超过 {self.limit:g} 美元的上限，已停止")
            self._held += amount

    def settle(self, held: float, task: str, price: Price, sent: int, cached: int, got: int, guessed: bool) -> None:
        cost = price.cost(sent, cached, got)
        with self._lock:
            self._held -= held
            self.spent += cost
            self._guessed += guessed
            row = self._tasks[task.split(":")[0]]
            for k, v in (("calls", 1), ("input_tokens", sent), ("cached_tokens", cached), ("output_tokens", got), ("cost_usd", cost)):
                row[k] += v

    def report(self) -> dict[str, Any]:
        with self._lock:
            tasks = {k: dict(v) for k, v in sorted(self._tasks.items(), key=lambda x: -x[1]["input_tokens"])}
        return {**{k: sum(t[k] for t in tasks.values()) for k in ("calls", "input_tokens", "cached_tokens", "output_tokens", "cost_usd")}, "limit_usd": self.limit, "guessed_calls": self._guessed, "by_task": tasks}


class Metered:
    """包在模型外面记账。简单任务可以转给便宜的模型。"""

    def __init__(self, inner: LLM, meter: Meter, price: Price | None = None, *, fast: LLM | None = None, fast_price: Price | None = None):
        self.inner, self.meter, self.price = inner, meter, price or FREE
        self.fast, self.fast_price = fast, fast_price or price or FREE
        self.mode, self.model = inner.mode, inner.model

    def beside(self, other: LLM, price: Price | None) -> "Metered":
        """另一个模型（例如独立裁判），记在同一本账上。"""
        return Metered(other, self.meter, price, fast=self.fast, fast_price=self.fast_price)

    def complete(self, task: str, system: str, user: str, *, json_mode: bool = False, context: dict | None = None) -> str:
        cheap = self.fast is not None and task.split(":")[0] in SIMPLE
        llm, price = (self.fast, self.fast_price) if cheap else (self.inner, self.price)
        sent = guess_tokens(system) + guess_tokens(user)
        held = price.cost(sent, 0, RESERVE)
        self.meter.hold(held)
        try:
            text = llm.complete(task, system, user, json_mode=json_mode, context=context)
        except BaseException:  # 断线的请求对方可能照样计费，按预留的算
            self.meter.settle(held, task, price, sent, 0, RESERVE, True)
            raise
        used = getattr(llm, "last_usage", None)
        if used:
            self.meter.settle(held, task, price, *used, False)
        else:
            self.meter.settle(held, task, price, sent, 0, guess_tokens(text), True)
        return text


def estimate(chars: int, price: Price, fast_price: Price | None = None) -> tuple[float, float]:
    """严格流程大概花多少美元，返回（低，高）。

    按 2026-12-22 一本 31 万字资料的真实调用次数和离线还原的提示词字数推算，还没有用账单校准过。"""
    def cost(sent: float, got: float) -> float:
        sent, got = 200_000 + chars * sent, 40_000 + chars * got
        full = price.cost(sent, 0, got)
        return full if fast_price is None else full * 0.95 + fast_price.cost(sent, 0, got) * 0.05  # 简单任务约占二十分之一

    return cost(15, 3.6), cost(36, 8.5)


def metered(llm: LLM, limit: float, *, strict: bool) -> Metered:
    """给一次任务开账本。会花钱的严格流程必须先定上限，并且知道单价，否则不开始。"""
    if isinstance(llm, Metered):
        return llm
    if not getattr(llm, "billed", False):
        return Metered(llm, Meter())
    price, fast = price_for(llm.model, llm.config.base_url), build_fast_llm()
    fast_price = price_for(fast.model, fast.config.base_url, "LLM_FAST_PRICE") if fast else None
    if strict and limit <= 0:
        raise LLMError("没有设置花费上限，没有开始。请设置 MAX_COST_USD（单个任务最多花多少美元）")
    judge, separate = build_judge_llm(llm)
    judge_unknown = separate and price_for(judge.model, judge.config.base_url, "LLM_JUDGE_PRICE") is None
    if limit > 0 and (price is None or fast and fast_price is None or judge_unknown):
        raise LLMError("不知道这个模型的单价，算不出花费，没有开始。请填 LLM_PRICE_INPUT 和 LLM_PRICE_OUTPUT（每百万 token 的美元价格；便宜模型用 LLM_FAST_PRICE_ 开头，裁判用 LLM_JUDGE_PRICE_ 开头）")
    return Metered(llm, Meter(limit), price, fast=fast, fast_price=fast_price)
