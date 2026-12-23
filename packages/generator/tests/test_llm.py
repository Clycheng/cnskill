import json

import httpx
import pytest

from cnskill_gen.llm import LLMConfig, LLMUnavailable, OpenAICompatLLM, parse_json


def test_parse_json_tolerates_fences():
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('结果如下：{"a": [1, 2]} 完毕') == {"a": [1, 2]}


def test_openai_compat_retries_without_json_mode():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        assert request.headers["Authorization"] == "Bearer k"
        if "response_format" in body:
            return httpx.Response(400, json={"error": "unsupported"})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})

    llm = OpenAICompatLLM(LLMConfig(base_url="http://fake/v1", api_key="k", model="m"), client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert llm.complete("plan", "s", "u", json_mode=True) == '{"ok": true}'
    assert len(calls) == 2 and "response_format" not in calls[1]


def test_rate_limit_waits_and_carries_on(monkeypatch):
    clock, waits = [0.0], []
    monkeypatch.setattr("cnskill_gen.llm.time.monotonic", lambda: clock[0])
    monkeypatch.setattr("cnskill_gen.llm.time.sleep", lambda s: (waits.append(s), clock.__setitem__(0, clock[0] + s)))
    replies = [httpx.Response(429, headers={"retry-after": "20"}), *[httpx.Response(429) for _ in range(6)], httpx.Response(200, json={"choices": [{"message": {"content": "好"}}]})]
    llm = OpenAICompatLLM(LLMConfig(base_url="http://fake/v1", api_key="k", model="m"), client=httpx.Client(transport=httpx.MockTransport(lambda r: replies.pop(0))))
    assert llm.complete("plan", "s", "u") == "好" and any(20 <= w <= 26 for w in waits)


def test_empty_balance_fails_at_once():
    calls = []
    reply = lambda r: (calls.append(1), httpx.Response(429, json={"error": {"type": "insufficient_quota"}}))[1]  # noqa: E731
    llm = OpenAICompatLLM(LLMConfig(base_url="http://fake/v1", api_key="k", model="m"), client=httpx.Client(transport=httpx.MockTransport(reply)))
    with pytest.raises(LLMUnavailable, match="额度"):
        llm.complete("plan", "s", "u")
    assert len(calls) == 1
