"""Web 搜索。provider 可插拔，通过环境变量选择：

SEARCH_PROVIDER=tavily  SEARCH_API_KEY=...        Tavily 搜索 API
SEARCH_PROVIDER=searxng SEARCH_BASE_URL=http://… 自建 SearXNG
SEARCH_PROVIDER=model（配了大模型时的默认值）   大模型服务自带的联网搜索（Responses API 的 web_search）
SEARCH_PROVIDER=none                             不联网搜索
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Protocol

import httpx


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str = ""


class SearchFailed(RuntimeError):
    """搜索服务出错。和“搜到零条”不同。"""


class SearchProvider(Protocol):
    name: str

    def search(self, query: str, limit: int = 5) -> list[SearchResult]: ...


class NoSearch:
    name = "none"

    def search(self, query: str, limit: int = 5) -> list[SearchResult]:
        return []


class TavilySearch:
    name = "tavily"

    def __init__(self, api_key: str, client: httpx.Client | None = None):
        self.api_key = api_key
        self.client = client or httpx.Client(timeout=30)

    def search(self, query: str, limit: int = 5) -> list[SearchResult]:
        resp = self.client.post("https://api.tavily.com/search", json={"api_key": self.api_key, "query": query, "max_results": limit})
        resp.raise_for_status()
        return [SearchResult(r.get("title", ""), r["url"], r.get("content", "")) for r in resp.json().get("results", []) if r.get("url")]


class SearxngSearch:
    name = "searxng"

    def __init__(self, base_url: str, client: httpx.Client | None = None):
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(timeout=30)

    def search(self, query: str, limit: int = 5) -> list[SearchResult]:
        resp = self.client.get(f"{self.base_url}/search", params={"q": query, "format": "json", "language": "zh-CN"})
        resp.raise_for_status()
        body = resp.json()
        if not body.get("results") and body.get("unresponsive_engines"):
            raise SearchFailed("上游搜索引擎都没有响应")  # 搜索坏了不等于没有结果
        return [SearchResult(r.get("title", ""), r["url"], r.get("content", "")) for r in body.get("results", [])[:limit] if r.get("url")]


class ModelSearch:
    """只取接口返回的引用记录（url_citation）。模型写在正文里的网址可能是编的，一律不用。"""

    name = "model"

    def __init__(self, base_url: str, api_key: str, model: str, client: httpx.Client | None = None):
        self.url, self.key, self.model = f"{base_url.rstrip('/')}/responses", api_key, model
        self.client = client or httpx.Client(timeout=httpx.Timeout(90, connect=10))

    def search(self, query: str, limit: int = 5) -> list[SearchResult]:
        try:
            resp = self.client.post(self.url, headers={"Authorization": f"Bearer {self.key}"}, json={"model": self.model, "tools": [{"type": "web_search"}], "tool_choice": "required", "input": f"上网搜索下面的内容，列出最相关的 {limit} 个网页，每个都要带引用链接。\n{query}"})
        except httpx.HTTPError as exc:
            raise SearchFailed(f"联网搜索失败（{exc.__class__.__name__}）") from None  # 不带出服务地址
        if resp.status_code != 200:
            raise SearchFailed(f"联网搜索失败（{resp.status_code}）")
        found: dict[str, SearchResult] = {}
        for item in resp.json().get("output", []):
            for part in item.get("content") or []:
                for note in part.get("annotations") or []:
                    if note.get("type") == "url_citation" and str(note.get("url", "")).startswith("http"):
                        url = re.sub(r"[?&]utm_source=openai$", "", note["url"])
                        found.setdefault(url, SearchResult(note.get("title") or "", url))
        return list(found.values())[:limit]


def build_search() -> SearchProvider:
    base, model = os.environ.get("LLM_BASE_URL", "").strip(), os.environ.get("LLM_MODEL", "").strip()
    provider = os.environ.get("SEARCH_PROVIDER", "").strip().lower() or "model"
    if provider == "model" and base and model:
        return ModelSearch(base, os.environ.get("LLM_API_KEY", "").strip(), model)
    if provider == "tavily" and os.environ.get("SEARCH_API_KEY"):
        return TavilySearch(os.environ["SEARCH_API_KEY"])
    if provider == "searxng" and os.environ.get("SEARCH_BASE_URL"):
        return SearxngSearch(os.environ["SEARCH_BASE_URL"])
    return NoSearch()
