"""公开书库。每个书库只负责查书和给出合法全文地址；出错由调用方记录，不影响其他书库。"""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Callable, Protocol
from urllib.parse import quote, urlencode, urlparse

from .. import RawDoc
from ..url import FetchError
from .models import BookHit, Rights
from .rights import by_license, by_year

Fetch = Callable[[str], RawDoc]
MAX_PARTS = 60


def get_json(fetch: Fetch, url: str, **params) -> dict:
    return json.loads(fetch(f"{url}?{urlencode(params, doseq=True)}" if params else url).data)


def extract_url(api: str, title: str) -> str:
    return f"{api}?{urlencode({'action': 'query', 'prop': 'extracts', 'explaintext': 1, 'redirects': 1, 'format': 'json', 'titles': title})}"


def polite(fetch: Fetch, interval: float = 0.25) -> Fetch:
    """同一个网站排队访问；被限速时等一会儿再试，不硬闯。"""
    guard, locks = threading.Lock(), {}

    def run(url: str) -> RawDoc:
        host = urlparse(url).hostname or ""
        with guard:
            lock = locks.setdefault(host, threading.Lock())
        with lock:
            for wait in (2, 6, None):
                try:
                    return fetch(url)
                except FetchError as exc:
                    if wait is None or not re.search(r"（(429|503)）", str(exc)):
                        raise
                    time.sleep(wait)
                finally:
                    time.sleep(interval)

    return run


class Catalog(Protocol):
    name: str

    def accepts(self, query: str) -> bool: ...

    def search(self, query: str, fetch: Fetch, limit: int = 5) -> list[BookHit]: ...


class OpenLibrary:
    """书目最全，用来核对书是否存在；老书的全文来自古腾堡或 Internet Archive。"""

    name = "Open Library"

    def accepts(self, query: str) -> bool:
        return len(query) > 2  # 太短的中文词会被对方拒绝

    def search(self, query, fetch, limit=5):
        docs = get_json(fetch, "https://openlibrary.org/search.json", q=query, limit=limit, fields="key,title,author_name,first_publish_year,ebook_access,ia,id_project_gutenberg").get("docs", [])
        return [self._hit(d, fetch) for d in docs]

    def _hit(self, d: dict, fetch: Fetch) -> BookHit:
        hit = BookHit(catalog=self.name, title=d.get("title", ""), author="、".join(d.get("author_name", [])[:3]), year=d.get("first_publish_year"), page=f"https://openlibrary.org{d.get('key', '')}", rights=by_year(None))
        if d.get("ebook_access") != "public":
            hit.rights = Rights(ok=False, basis="unknown", evidence="只能借阅或没有电子版")
            return hit
        gutenberg = [g for g in d.get("id_project_gutenberg", []) if str(g).isdigit()]
        if gutenberg:
            g = gutenberg[0]
            hit.page = f"https://www.gutenberg.org/ebooks/{g}"
            hit.parts = [f"https://gutenberg.pglaf.org/cache/epub/{g}/pg{g}.txt"]
            hit.rights = Rights(ok=True, basis="public_domain", evidence="古腾堡计划收录的公版书")
            return hit
        for ident in d.get("ia", [])[:3]:  # 年份以实际这一版为准，不用作品的首版年
            meta = get_json(fetch, f"https://archive.org/metadata/{quote(ident)}")
            year = re.search(r"\b(1[4-9]\d\d|20\d\d)\b", str(meta.get("metadata", {}).get("date", "")))
            hit.rights = by_year(int(year[1]) if year else None)
            text = next((f["name"] for f in meta.get("files", []) if f.get("name", "").endswith("_djvu.txt")), None)
            if hit.rights.ok and text:
                hit.year, hit.page = int(year[1]), f"https://archive.org/details/{ident}"
                hit.parts = [f"https://archive.org/download/{quote(ident)}/{quote(text)}"]
                return hit
        if hit.rights.ok:
            hit.rights = Rights(ok=False, basis="unknown", evidence="没有可下载的文字版")
        return hit


class Wikisource:
    def __init__(self, lang: str):
        self.lang, self.name = lang, "维基文库" if lang == "zh" else "Wikisource"
        self.api = f"https://{lang}.wikisource.org/w/api.php"

    def accepts(self, query: str) -> bool:
        return query.isascii() == (self.lang == "en")

    def search(self, query, fetch, limit=3):
        rows = get_json(fetch, self.api, action="query", list="search", srsearch=query, srlimit=limit, format="json").get("query", {}).get("search", [])
        titles = list(dict.fromkeys(r["title"].split("/")[0] for r in rows))
        rights = Rights(ok=True, basis="open_license", evidence=f"{self.name}收录：公版或 CC BY-SA")
        return [
            BookHit(catalog=self.name, title=t, page=f"https://{self.lang}.wikisource.org/wiki/{quote(t)}", parts=[extract_url(self.api, t)], subpages=f"{self.api}?{urlencode({'action': 'query', 'list': 'allpages', 'apprefix': f'{t}/', 'aplimit': MAX_PARTS + 1, 'format': 'json'})}", rights=rights)
            for t in titles
        ]


class OpenTextbooks:
    """明尼苏达大学维护的开放教材库，许可经过人工审核。"""

    name = "开放教材库"

    def accepts(self, query: str) -> bool:
        return query.isascii()

    def search(self, query, fetch, limit=5):
        out = []
        for b in get_json(fetch, "https://open.umn.edu/opentextbooks/textbooks.json", q=query).get("data", [])[:limit]:
            urls = [f.get("url") or "" for f in b.get("formats", [])]
            pdf = next((u for u in urls if u.startswith("http") and u.lower().split("?")[0].endswith(".pdf")), None)
            rights = by_license(b.get("license") or "", self.name)
            if rights.ok and not pdf:
                rights = Rights(ok=False, basis="unknown", evidence="没有可直接下载的全文文件")
            names = [" ".join(filter(None, (c.get("first_name"), c.get("last_name")))) for c in b.get("contributors", [])]
            out.append(BookHit(catalog=self.name, title=b.get("title", ""), author="、".join(names[:3]), year=b.get("copyright_year"), page=b.get("url") or f"https://open.umn.edu/opentextbooks/textbooks/{b.get('id')}", parts=[pdf] if rights.ok else [], rights=rights))
        return out


def default_catalogs() -> list[Catalog]:
    return [OpenLibrary(), Wikisource("zh"), Wikisource("en"), OpenTextbooks()]
