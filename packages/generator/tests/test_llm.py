import json

import httpx

from cnskill_gen.llm import LLMConfig, OpenAICompatLLM, parse_json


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
