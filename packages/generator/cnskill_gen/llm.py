"""大模型客户端：任意 OpenAI 兼容服务，或离线演示用的 mock。"""
from __future__ import annotations

import json
import os
import random
import re
import threading
import time
from dataclasses import dataclass, replace
from typing import Any, Protocol

import httpx


class LLMError(RuntimeError):
    pass


class LLMUnavailable(LLMError):
    """模型服务连不上或拒绝请求。和“回答不合格”不同：应当暂停，稍后从断点继续。"""


class LLM(Protocol):
    mode: str  # "llm" 或 "mock"
    model: str

    def complete(self, task: str, system: str, user: str, *, json_mode: bool = False, context: dict | None = None) -> str:
        """task 是阶段名（便于日志和 mock）；context 只给 mock 用，真实模型忽略。"""


@dataclass
class LLMConfig:
    base_url: str
    api_key: str
    model: str
    timeout: float = 180.0
    json_mode: bool = True
    temperature: float = 0.2
    max_retries: int = 5

    @classmethod
    def from_env(cls) -> "LLMConfig | None":
        base = os.environ.get("LLM_BASE_URL", "").strip()
        model = os.environ.get("LLM_MODEL", "").strip()
        if not base or not model:
            return None
        return cls(
            base_url=base.rstrip("/"),
            api_key=os.environ.get("LLM_API_KEY", "").strip(),
            model=model,
            timeout=float(os.environ.get("LLM_TIMEOUT", "180")),
            json_mode=os.environ.get("LLM_JSON_MODE", "1") != "0",
        )


BUSY_RETRIES = 10  # 每次最多等一分钟，合计可以等几分钟


class OpenAICompatLLM:
    mode = "llm"
    billed = True  # 真的会花钱

    def __init__(self, config: LLMConfig, client: httpx.Client | None = None):
        self.config = config
        self.model = config.model
        self._resume_at = 0.0  # 被限流时所有线程一起等
        self._client = client or httpx.Client(timeout=httpx.Timeout(config.timeout, connect=10.0))
        self._local = threading.local()

    @property
    def last_usage(self) -> tuple[int, int, int] | None:
        """本线程上一次调用的用量：发出、其中命中缓存、写回。服务没报就是 None。"""
        return getattr(self._local, "usage", None)

    def _note(self, usage: Any) -> None:
        try:
            self._local.usage = (int(usage["prompt_tokens"]), int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0), int(usage["completion_tokens"]))
        except (KeyError, TypeError, ValueError, AttributeError):
            self._local.usage = None

    def complete(self, task: str, system: str, user: str, *, json_mode: bool = False, context: dict | None = None) -> str:
        body: dict[str, Any] = {
            "model": self.config.model,
            "temperature": self.config.temperature,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        if "deepseek.com" in self.config.base_url and os.environ.get("LLM_THINKING", "0") != "1":
            body["thinking"] = {"type": "disabled"}  # 它默认先思考再答，又慢又贵；别家不认识这个参数
        use_json = json_mode and self.config.json_mode
        if use_json:
            body["response_format"] = {"type": "json_object"}
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        url = f"{self.config.base_url}/chat/completions"
        self._note(None)
        last_error = ""
        failed = limited = 0
        while failed < self.config.max_retries and limited < BUSY_RETRIES:
            time.sleep(max(0.0, self._resume_at - time.monotonic()))
            try:
                resp = self._client.post(url, json=body, headers=headers)
            except httpx.HTTPError as exc:
                last_error = f"网络错误：{exc.__class__.__name__}"
                failed += 1
            else:
                if resp.status_code == 400 and use_json and "response_format" in body:
                    # 部分服务不支持 JSON 模式，去掉后重试
                    body.pop("response_format")
                    continue
                if resp.status_code == 402 or resp.status_code == 429 and any(x in resp.text for x in ("insufficient_quota", "credit_balance", "insufficient_balance")):
                    raise LLMUnavailable(f"模型账户额度已用完，充值后可以重试（阶段：{task}）")  # 等多久都没用
                if resp.status_code == 429:  # 限流不是故障，长任务要等得起
                    last_error = "服务返回 429"
                    asked = resp.headers.get("retry-after", "")
                    wait = float(asked) if asked.isdigit() else 2 ** (limited + 1)
                    self._resume_at = max(self._resume_at, time.monotonic() + min(wait, 60) * random.uniform(1, 1.3))
                    limited += 1
                    continue
                if resp.status_code in (500, 502, 503, 504):
                    last_error = f"服务返回 {resp.status_code}"
                    failed += 1
                elif resp.status_code >= 400:
                    raise LLMUnavailable(f"模型服务返回 {resp.status_code}（阶段：{task}）")
                else:
                    try:
                        body_out = resp.json()
                        text = body_out["choices"][0]["message"]["content"] or ""
                        self._note(body_out.get("usage"))
                        return text
                    except (ValueError, KeyError, IndexError) as exc:
                        raise LLMError(f"模型返回格式无法解析（阶段：{task}）") from exc
            time.sleep(min(2 ** (failed - 1), 8))
        raise LLMUnavailable(f"调用模型失败（阶段：{task}）：{last_error}")


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def parse_json(text: str) -> Any:
    """解析模型输出的 JSON，容忍代码块包裹和前后多余文字。"""
    cleaned = _FENCE.sub("", text.strip())
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    for opener, closer in (("{", "}"), ("[", "]")):
        start, end = cleaned.find(opener), cleaned.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(cleaned[start : end + 1])
            except json.JSONDecodeError:
                continue
    raise LLMError("模型输出不是合法 JSON")


def ask_json(llm: LLM, task: str, system: str, user: str, context: dict | None = None, retries: int = 1) -> Any:
    last: Exception | None = None
    for _ in range(retries + 1):
        raw = llm.complete(task, system, user, json_mode=True, context=context)
        try:
            return parse_json(raw)
        except LLMError as exc:
            last = exc
            user = user + "\n\n上一次输出不是合法 JSON。只输出一个 JSON 对象，不要任何解释。"
    raise LLMError(f"{last}（阶段：{task}）")


def build_judge_llm(author: LLM) -> tuple[LLM, bool]:
    """裁判可以单独配模型。返回（模型，是否独立于作者）。"""
    config, model = LLMConfig.from_env(), os.environ.get("LLM_JUDGE_MODEL", "").strip()
    if config is None or not model or model == config.model:
        return author, False
    return OpenAICompatLLM(replace(config, model=model)), True


def build_fast_llm() -> LLM | None:
    """便宜模型，只做选择题这类简单判断。没配就全用主模型。"""
    config, model = LLMConfig.from_env(), os.environ.get("LLM_FAST_MODEL", "").strip()
    return OpenAICompatLLM(replace(config, model=model)) if config and model and model != config.model else None


def build_llm() -> LLM:
    config = LLMConfig.from_env()
    if config is None:
        from .mock import MockLLM

        return MockLLM()
    return OpenAICompatLLM(config)
