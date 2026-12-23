import httpx
import pytest

from cnskill_gen.retrieve.search import ModelSearch, NoSearch, SearchFailed, SearxngSearch, build_search


def client(status=200, body=None):
    return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(status, json=body or {})))


def test_only_cited_urls_are_used():
    body = {"output": [{"type": "web_search_call"}, {"type": "message", "content": [{"text": "另见 https://made-up.example", "annotations": [
        {"type": "url_citation", "title": "访谈", "url": "https://a.example/x?utm_source=openai"}, {"type": "url_citation", "title": "访谈", "url": "https://a.example/x?utm_source=openai"}]}]}]}
    assert [r.url for r in ModelSearch("https://m.example/v1", "k", "m", client(body=body)).search("q")] == ["https://a.example/x"]


def test_failure_is_raised_without_service_address():
    with pytest.raises(SearchFailed) as e:
        ModelSearch("https://m.example/v1", "k", "m", client(status=500)).search("q")
    assert "m.example" not in str(e.value)


def test_searxng_outage_is_not_empty_result():
    with pytest.raises(SearchFailed):
        SearxngSearch("http://s", client(body={"results": [], "unresponsive_engines": [["x", "timeout"]]})).search("q")


def test_default_provider(monkeypatch):
    for k in ("SEARCH_PROVIDER", "LLM_BASE_URL", "LLM_MODEL"):
        monkeypatch.delenv(k, raising=False)
    assert isinstance(build_search(), NoSearch)
    monkeypatch.setenv("LLM_BASE_URL", "https://m.example/v1")
    monkeypatch.setenv("LLM_MODEL", "m")
    assert isinstance(build_search(), ModelSearch)
    monkeypatch.setenv("SEARCH_PROVIDER", "none")
    assert isinstance(build_search(), NoSearch)
