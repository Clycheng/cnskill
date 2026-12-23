import json

import pytest

from cnskill_gen.models import Document, Section
from cnskill_gen.retrieve import RawDoc
from cnskill_gen.retrieve.books import BookHit, CatalogsUnreachable, Found, Rights, enough, find_books
from cnskill_gen.retrieve.books.catalogs import polite
from cnskill_gen.retrieve.books.rights import by_license, by_year
from cnskill_gen.retrieve.search import NoSearch, SearchResult
from cnskill_gen.retrieve.url import FetchError

OK = Rights(ok=True, basis="public_domain", evidence="1910 年出版")
NO = Rights(ok=False, basis="unknown", evidence="只能借阅或没有电子版")
BOOK = "先问客户现在怎么解决这个问题，再报价。\n\n" * 400


class LLM:
    def __init__(self, leads, fit="direct", kind="full_text", picks=("B01",)):
        self.leads, self.fit, self.kind, self.picks, self.prompts = leads, fit, kind, picks, []

    def complete(self, task, system, user, json_mode=False, context=None):
        self.prompts.append((task, user))
        return json.dumps({
            "books_leads": {"books": [{"title": t, "author": a} for t, a in self.leads], "topics": ["sales"]},
            "books_pick": {"picks": [{"id": i, "why": "对口"} for i in self.picks]},
            "books_review": {"fit": self.fit, "named": True, "kind": self.kind, "reason": "审核理由"},
        }[task])


class Catalog:
    def __init__(self, *hits, name="甲库", error=None):
        self.hits, self.name, self.error = hits, name, error

    def accepts(self, query):
        return True

    def search(self, query, fetch, limit=5):
        if self.error:
            raise self.error
        return list(self.hits)


def hit(title="Sales Book", rights=OK, author="Ann Lee"):
    return BookHit(catalog="甲库", title=title, author=author, page=f"https://a.example/{title}", parts=[f"https://a.example/{title}.txt"] if rights.ok else [], rights=rights)


def pages(text=BOOK, **by_url):
    def fetch(url):
        body = by_url.get(url.rsplit("/", 1)[-1].replace(".", "_"), text)
        return RawDoc(data=body.encode(), kind="url", filename="x.txt", url=url, fetched_at="2026-12-22")
    return fetch


def find(llm, *catalogs, search=None, fetch=None, **kw):
    return find_books(llm, "准备销售谈判", list(catalogs), search or NoSearch(), fetch or pages(), **kw)


def test_finds_real_book_and_records_evidence():
    llm = LLM([("Sales Book", "Ann Lee")])
    r = find(llm, Catalog(hit()))
    assert "《Sales Book》" in llm.prompts[-1][1]  # 审核员要知道是哪本书，才能判断用户有没有点名
    assert r.enough and r.sources[0].full_text and r.sources[0].rights.evidence == "1910 年出版" and r.sources[0].content_hash


def test_unknown_title_and_made_up_id_are_dropped():
    r = find(LLM([("Never Written", "Nobody")], picks=("B99",)), Catalog(hit()), rounds=1)
    assert not r.sources and any(t.title == "Never Written" and "查不到" in t.reason for t in r.tried)


def test_borrow_only_is_never_fetched():
    def fetch(url):
        raise AssertionError("不该下载")
    r = find(LLM([("Sales Book", "Ann Lee")]), Catalog(hit(rights=NO)), fetch=fetch)
    assert not r.enough and "借阅" in r.tried[0].reason


def test_index_page_is_not_a_book():
    r = find(LLM([]), Catalog(hit()), fetch=pages("目录\n\n购买本书"), rounds=1)
    assert not r.sources and "字数太少" in r.tried[-1].reason


def test_one_broken_catalog_does_not_stop_others_but_all_broken_is_an_outage():
    bad = Catalog(name="乙库", error=FetchError("连不上"))
    assert find(LLM([("Sales Book", "Ann Lee")]), bad, Catalog(hit())).enough
    with pytest.raises(CatalogsUnreachable):
        find(LLM([("Sales Book", "Ann Lee")]), bad)


def test_analogy_is_refused_even_if_model_claims_user_named_it():
    llm = LLM([("Sales Book", "Ann Lee")], fit="analogy")
    r = find(llm, Catalog(hit()))
    assert not r.sources and not r.enough and sum(t == "books_leads" for t, _ in llm.prompts) == 3  # 三轮后停止


def test_book_named_by_user_is_accepted():
    r = find_books(LLM([("孙子兵法", "孙武")], fit="analogy"), "用孙子兵法分析竞争", [Catalog(hit("孫子兵法", author=""))], NoSearch(), pages())
    assert r.enough


class Web:
    name = "web"

    def __init__(self, *results):
        self.results = results

    def search(self, query, limit=5):
        return list(self.results)


def test_author_material_is_labelled_and_pirate_copy_refused():
    web = Web(SearchResult("Ann Lee on selling", "https://ann.example/talk.txt"), SearchResult("Ann Lee essay", "https://ann.example/essay.txt"), SearchResult("Sales Book full", "https://pirate.example/full.txt"), SearchResult("Buy", "https://shop.example/buy.txt"))
    fetch = pages(talk_txt="Ann Lee: 先问客户现在怎么做。\n\n" * 1200, essay_txt="Ann Lee: 报价前先列对方的选择。\n\n" * 300, full_txt="Ann Lee " * 30000, buy_txt="Ann Lee 立即购买")
    r = find(LLM([("Sales Book", "Ann Lee, Bob Ray")], kind="author_material"), Catalog(hit(rights=NO)), search=web, fetch=fetch, rounds=1)
    assert [(s.page, s.full_text) for s in r.sources] == [("https://ann.example/talk.txt", False), ("https://ann.example/essay.txt", False)] and r.enough
    assert not enough(r.sources[:1])  # 只有一份访谈不算够
    assert {t.where: t.reason for t in r.tried}["https://pirate.example/full.txt"].startswith("网页上出现整本书")


@pytest.mark.parametrize("kind", ["third_party", "full_text"])
def test_page_not_by_the_author_is_refused(kind):
    web = Web(SearchResult("Review", "https://b.example/r.txt"))
    r = find(LLM([("Sales Book", "Ann Lee")], kind=kind), Catalog(hit(rights=NO)), search=web, fetch=pages("Ann Lee " * 500), rounds=1)
    assert not r.sources


def test_rights_rules():
    assert by_year(1913).ok and not by_year(1990).ok and not by_year(None).ok
    assert by_license("Attribution-NonCommercial-ShareAlike", "库").ok and by_license("CC BY 4.0", "库").ok
    assert not by_license("Attribution-NoDerivs", "库").ok and not by_license("CC BY-NC-ND 4.0", "库").ok and not by_license("", "库").ok


def test_rate_limit_waits_and_other_errors_do_not(monkeypatch):
    import cnskill_gen.retrieve.books.catalogs as c
    waits, calls = [], []
    monkeypatch.setattr(c.time, "sleep", waits.append)
    def fetch(url):
        calls.append(url)
        if len(calls) == 1:
            raise FetchError("抓取失败（429）：x")
        raise FetchError("抓取失败（404）：x")
    with pytest.raises(FetchError, match="404"):
        polite(fetch)("https://a.example/x")
    assert len(calls) == 2 and 2 in waits


def test_enough_is_computed_from_text_not_claims():
    doc = Document(title="t", sections=[Section(title="1", text="字" * 100)])
    assert not enough([Found(title="t", author="a", page="p", rights=OK, full_text=True, fetched_at="", content_hash="h", document=doc)])
