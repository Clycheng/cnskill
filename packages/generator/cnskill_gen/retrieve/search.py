"""Web 搜索。provider 可插拔，通过环境变量选择：

SEARCH_PROVIDER=tavily  SEARCH_API_KEY=...        Tavily 搜索 API
SEARCH_PROVIDER=searxng SEARCH_BASE_URL=http://… 自建 SearXNG
SEARCH_PROVIDER=none（默认）                     不联网搜索
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol

import httpx


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str = ""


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
        return [SearchResult(r.get("title", ""), r["url"], r.get("content", "")) for r in resp.json().get("results", [])[:limit] if r.get("url")]


def build_search() -> SearchProvider:
    provider = os.environ.get("SEARCH_PROVIDER", "none").strip().lower()
    if provider == "tavily" and os.environ.get("SEARCH_API_KEY"):
        return TavilySearch(os.environ["SEARCH_API_KEY"])
    if provider == "searxng" and os.environ.get("SEARCH_BASE_URL"):
        return SearxngSearch(os.environ["SEARCH_BASE_URL"])
    return NoSearch()
