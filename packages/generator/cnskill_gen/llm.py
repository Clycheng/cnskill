"""大模型客户端：任意 OpenAI 兼容服务，或离线演示用的 mock。"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx


class LLMError(RuntimeError):
    pass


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


class OpenAICompatLLM:
    mode = "llm"

    def __init__(self, config: LLMConfig, client: httpx.Client | None = None):
        self.config = config
        self.model = config.model
        self._client = client or httpx.Client(timeout=httpx.Timeout(config.timeout, connect=10.0))

    def complete(self, task: str, system: str, user: str, *, json_mode: bool = False, context: dict | None = None) -> str:
        body: dict[str, Any] = {
            "model": self.config.model,
            "temperature": self.config.temperature,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        use_json = json_mode and self.config.json_mode
        if use_json:
            body["response_format"] = {"type": "json_object"}
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        url = f"{self.config.base_url}/chat/completions"
        last_error = ""
        for attempt in range(self.config.max_retries):
            try:
                resp = self._client.post(url, json=body, headers=headers)
            except httpx.HTTPError as exc:
                last_error = f"网络错误：{exc.__class__.__name__}"
            else:
                if resp.status_code == 400 and use_json and "response_format" in body:
                    # 部分服务不支持 JSON 模式，去掉后重试
                    body.pop("response_format")
                    continue
                if resp.status_code in (429, 500, 502, 503, 504):
                    last_error = f"服务返回 {resp.status_code}"
                elif resp.status_code >= 400:
                    raise LLMError(f"模型服务返回 {resp.status_code}（阶段：{task}）")
                else:
                    try:
                        return resp.json()["choices"][0]["message"]["content"] or ""
                    except (ValueError, KeyError, IndexError) as exc:
                        raise LLMError(f"模型返回格式无法解析（阶段：{task}）") from exc
            time.sleep(min(2 ** attempt, 8))
        raise LLMError(f"调用模型失败（阶段：{task}）：{last_error}")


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


def build_llm() -> LLM:
    config = LLMConfig.from_env()
    if config is None:
        from .mock import MockLLM

        return MockLLM()
    return OpenAICompatLLM(config)
