"""找书流程：列线索 → 查书库 → 按编号挑选 → 取全文 → 检查内容 → 不够再找，最多三轮。"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from typing import Callable, Literal
from urllib.parse import urlparse

from pydantic import BaseModel

from ...cache import sha256
from ...engine.roles import JudgeCase, OutputInvalid, author, judge
from ...llm import LLM
from ...models import Document, Section
from ...parse import parse_bytes
from ..search import NoSearch, SearchProvider
from .catalogs import MAX_PARTS, Catalog, Fetch, extract_url, polite
from .models import BookHit, BookLead, Found, Rights, Tried

MIN_CHARS = 20_000  # 拼合材料的最低字数
MIN_BOOK_CHARS = 4_000  # 短篇经典全书也算够，例如《孙子兵法》
WHOLE_BOOK_CHARS = 150_000  # 普通网页上出现整本书长度的内容，多半是未经授权的上传
MAX_BOOKS = 3
MAX_PAGES = 8

LEADS = """用户想做一个 Skill，但没有给资料。请列出最能教会用户做这件事的书。
- books：8–12 本，经典和现代都要，至少 3 本是 1930 年以前出版、版权已过期的书。中文古籍写原书名，外文书写原文书名和作者。
- topics：4 个书目主题词，2 个英文、2 个中文，每个 1–3 个词。
只写确实存在的书。already_tried 里的不要再写，换别的书和主题词。
输出 JSON：{"books":[{"title":"","author":"","why":"能帮用户解决什么"}],"topics":[""]}"""

PICK = """从候选书里选出最能教会用户做这件事的书，最好的在前，最多 6 本。只选内容是方法、步骤或判断标准的书；名人传记、小说、目录、书评、只有名字沾边的不选。都不合适就返回空列表。
输出 JSON：{"picks":[{"id":"B01","why":"一句话理由"}]}"""

USEFUL = """你是独立的资料审核员。依据是用户的需求，待评内容是一份资料的几段节选。判断：
- fit：direct（资料的主题就是用户要做的事，并且含有方法、步骤或判断标准）、analogy（讲的是别的领域，只能类比借用）、none（帮不上）。例如用户要准备商务谈判，兵书只算 analogy。
- named：用户的需求里有没有写出这本书的书名（简繁体、译名都算同一本）。没写书名就是 false。
- kind：full_text（整本书的正文）、author_material（作者本人写的文章、演讲稿，或作者作为嘉宾受访的文字稿；问题里写了多位作者时，任何一位都算）、third_party（别人写的介绍、书评或摘要）、not_content（目录、购买页、登录页、乱码）。
输出 JSON：{"fit":"direct","named":false,"kind":"full_text","reason":""}"""


class Leads(BaseModel):
    books: list[BookLead]
    topics: list[str]


class Pick(BaseModel):
    id: str
    why: str = ""


class Picks(BaseModel):
    picks: list[Pick]


class Review(BaseModel):
    fit: Literal["direct", "analogy", "none"]
    named: bool = False
    kind: Literal["full_text", "author_material", "third_party", "not_content"]
    reason: str = ""


class CatalogsUnreachable(RuntimeError):
    """书库全部连不上。属于网络故障，应当重试，不能当成没有找到书。"""


class FindResult(BaseModel):
    sources: list[Found] = []
    tried: list[Tried] = []
    enough: bool = False


def enough(sources: list[Found]) -> bool:
    """够不够由代码按字数算，不问模型。"""
    if any(s.full_text and s.chars >= MIN_BOOK_CHARS for s in sources):
        return True
    return len(sources) >= 2 and sum(s.chars for s in sources) >= MIN_CHARS  # 一次访谈讲不全一套方法


def _norm(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.split(":")[0].split("：")[0].lower())


def same_book(lead: BookLead, hit: BookHit) -> bool:
    a, b = _norm(lead.title), _norm(hit.title)
    if not a or not b or SequenceMatcher(None, a, b).ratio() < 0.8:
        return False
    names = {w for w in re.findall(r"\w+", lead.author.lower()) if len(w) > 2}
    # 中外文写法不同时无法按字面比较，只比书名
    return not names or not hit.author or not hit.author.isascii() or not lead.author.isascii() or bool(names & set(re.findall(r"\w+", hit.author.lower())))


def _load(hit: BookHit, fetch: Fetch) -> tuple[Document, str, str]:
    sections: list[Section] = []
    parts = hit.parts
    if hit.subpages:
        rows = json.loads(fetch(hit.subpages).data).get("query", {}).get("allpages", [])
        if len(rows) > MAX_PARTS:
            raise ValueError("分页太多，逐页下载会给对方造成负担")
        parts = parts + [extract_url(hit.subpages.split("?")[0], r["title"]) for r in rows]
    raws = [fetch(u) for u in parts]
    for url, raw in zip(parts, raws):
        if "prop=extracts" in url:
            for page in json.loads(raw.data).get("query", {}).get("pages", {}).values():
                pieces = re.split(r"\n==+ *(.+?) *==+\n", "\n" + page.get("extract", "") + "\n")
                name = page.get("title", hit.title)
                for title, text in [(name, pieces[0]), *zip(pieces[1::2], pieces[2::2])]:
                    if text.strip():
                        sections.append(Section(title=title, text=text.strip()))
        else:
            sections += parse_bytes(raw.data, filename=raw.filename, content_type=raw.content_type, fallback_title=hit.title).sections
    return Document(title=hit.title, sections=sections), raws[0].fetched_at, sha256(b"".join(r.data for r in raws))


def _sample(doc: Document) -> str:
    text = "\n".join(s.text for s in doc.sections)
    spots = [int(len(text) * p) for p in (0.1, 0.4, 0.7)] if len(text) > 9000 else [0]
    return "\n……\n".join(text[s : s + 3000] for s in spots)


def find_books(llm: LLM, requirement: str, catalogs: list[Catalog], search: SearchProvider, fetch: Fetch, *, judge_llm: LLM | None = None, rounds: int = 3, max_chars: int = 600_000, on_event: Callable[[str], None] = lambda m: None) -> FindResult:
    out = FindResult()
    fetch = polite(fetch)
    seen_pages: set[str] = set()
    failed: list[str] = []
    mentioned = False

    def skip(title: str, where: str, reason: str) -> None:
        out.tried.append(Tried(title=title, where=where, reason=reason))

    def lookup(item: tuple[Catalog, str]) -> list[BookHit]:
        catalog, query = item
        try:
            return catalog.search(query, fetch)
        except Exception as exc:  # 一个书库出错不影响其他书库
            failed.append(f"{catalog.name}：{str(exc)[:120] or exc.__class__.__name__}")
            return []

    def accept(doc: Document, *, title: str, by: str, page: str, rights: Rights, full: bool, why: str, at: str, digest: str) -> bool:
        size = sum(len(s.text) for s in doc.sections)
        if size + sum(s.chars for s in out.sources) > max_chars:
            skip(title, page, f"共 {size} 字，超过一次能读的上限")
            return False
        if any(s.content_hash == digest for s in out.sources):
            return False
        try:
            review = judge(judge_llm or llm, "books_review", USEFUL, JudgeCase(question=f"审核资料《{title}》（作者：{by or '不详'}）。", material=requirement, work=_sample(doc)), Review)
        except OutputInvalid:
            skip(title, page, "审核结果不合格，按不能用处理")
            return False
        # 用户点名的书即使要类比也采用；有没有点名由代码核对，不能只听模型的
        wanted = review.fit == "direct" or (review.fit == "analogy" and review.named and mentioned)
        if not wanted or review.kind in ("not_content", "third_party"):
            skip(title, page, review.reason or "内容帮不上这个需求")
            return False
        if not full and review.kind != "author_material":
            skip(title, page, "不是作者本人写的或说的")
            return False
        out.sources.append(Found(title=title, author=by, page=page, rights=rights, full_text=full, why=why, fetched_at=at, content_hash=digest, document=doc))
        on_event(f"找到《{title}》，{size} 字，{'全文' if full else '作者公开材料'}；依据：{rights.evidence}")
        return True

    def read_author(lead: BookLead) -> tuple[BookLead, list[str], list]:
        on_event(f"《{lead.title}》没有合法全文，改找{lead.author}公开的文章和访谈")
        names = [n.strip() for n in re.split(r"[,，、;&]| and ", lead.author) if len(n.strip()) > 1][:3]
        short = re.split(r"[:：]", lead.title)[0]
        try:
            results = search.search(f"{' / '.join(names)}, author of {short}: full articles written by the author, talk transcripts, interview transcripts about the method", 8)
        except Exception as exc:
            skip(lead.title, "网页搜索", f"搜索服务出错：{str(exc)[:80] or exc.__class__.__name__}")
            return lead, names, []
        fresh = [r for r in {r.url: r for r in results}.values() if r.url not in seen_pages]
        seen_pages.update(r.url for r in fresh)

        def read(r):
            try:
                raw = fetch(r.url)
                return raw, parse_bytes(raw.data, filename=raw.filename, content_type=raw.content_type, fallback_title=r.title)
            except Exception as exc:
                return None, f"读不到（{str(exc)[:60] or exc.__class__.__name__}）"

        with ThreadPoolExecutor(max_workers=6) as pool:
            return lead, names, list(zip(fresh, pool.map(read, fresh)))

    def take_author(lead: BookLead, names: list[str], pages: list) -> None:
        for r, (raw, doc) in pages:
            if raw is None:
                skip(r.title, r.url, doc)
                continue
            text = "\n".join(s.text for s in doc.sections)
            if len(text) >= WHOLE_BOOK_CHARS:
                skip(r.title, r.url, "网页上出现整本书的内容，来源可能未经授权")
            elif len(text) < 1500:
                skip(r.title, r.url, "正文太短，可能是介绍页或购买页")
            elif not any(n.lower() in f"{r.title}\n{text}".lower() for n in names):
                skip(r.title, r.url, "页面里没有出现作者名")
            elif len(out.sources) < MAX_PAGES:
                doc.title = r.title or doc.title
                rights = Rights(ok=True, basis="author_published", evidence=f"{urlparse(r.url).hostname} 上公开的{lead.author}文章或访谈")
                accept(doc, title=doc.title, by=lead.author, page=r.url, rights=rights, full=False, why=f"《{lead.title}》作者的公开材料", at=raw.fetched_at, digest=sha256(raw.data))

    for turn in range(1, rounds + 1):
        on_event(f"第 {turn} 轮找书")
        leads = author(llm, "books_leads", LEADS, Leads, facts={"requirement": requirement, "already_tried": sorted({t.title for t in out.tried})[:60]})
        books = leads.books[:12]
        mentioned = any(len(_norm(b.title)) >= 3 and _norm(b.title) in _norm(requirement) for b in books)
        jobs = [(c, f"{b.title} {b.author}" if c.name == "Open Library" else b.title) for b in books for c in catalogs if c.accepts(b.title) and c.name != "开放教材库"]
        jobs += [(c, t) for t in leads.topics[:4] for c in catalogs if c.accepts(t)]
        failed.clear()
        with ThreadPoolExecutor(max_workers=6) as pool:
            hits = [h for found in pool.map(lookup, jobs) for h in found]
        if jobs and len(failed) == len(jobs):  # 网络不通不等于没有书
            raise CatalogsUnreachable(f"所有书库都连不上，请稍后重试。{failed[0]}")
        for problem in sorted(set(failed))[:6]:
            on_event(f"部分查询失败：{problem}")

        real: list[BookLead] = []
        for lead in books:
            same = [h for h in hits if same_book(lead, h)]
            if not same:
                skip(lead.title, "全部书库", "书目库里查不到，不采用")
            elif not any(h.rights.ok for h in same):
                skip(lead.title, same[0].page, f"没有可合法使用的全文：{same[0].rights.evidence}")
                real.append(lead)

        usable = list({h.page: h for h in hits if h.rights.ok and h.parts and h.page not in seen_pages}.values())
        # 线索里提到的书排在前面，避免候选太多时被截掉
        usable.sort(key=lambda h: not any(same_book(b, h) for b in books))
        table = {f"B{i:02d}": h for i, h in enumerate(usable[:60], 1)}
        on_event(f"查到 {len(hits)} 条书目，其中 {len(usable)} 本有合法全文")
        picks = author(llm, "books_pick", PICK, Picks, facts={"requirement": requirement, "books": [{"id": k, "title": h.title, "author": h.author, "year": h.year} for k, h in table.items()]}).picks if table else []
        for pick in picks[:6]:
            hit = table.get(pick.id)
            if hit is None or hit.page in seen_pages or sum(s.full_text for s in out.sources) >= MAX_BOOKS:
                continue
            seen_pages.add(hit.page)
            try:
                doc, at, digest = _load(hit, fetch)
            except Exception as exc:
                skip(hit.title, hit.page, f"全文读不到（{exc.__class__.__name__}）")
                continue
            if sum(len(s.text) for s in doc.sections) < MIN_BOOK_CHARS:
                skip(hit.title, hit.page, "字数太少，可能只是目录或介绍页")
                continue
            accept(doc, title=hit.title, by=hit.author, page=hit.page, rights=hit.rights, full=True, why=pick.why, at=at, digest=digest)
        if not isinstance(search, NoSearch):
            waiting = [] if enough(out.sources) else real[:4]
            with ThreadPoolExecutor(max_workers=4) as pool:
                for found in pool.map(read_author, waiting):
                    take_author(*found)
        out.enough = enough(out.sources)
        if out.enough:
            break
    return out
