"""没给资料时：真实模式自动找书，找不到就停止，绝不退回模型记忆。"""
import json
from pathlib import Path

import jsonschema
import pytest

from cnskill_gen import pipeline
from cnskill_gen.models import Document, Section
from cnskill_gen.retrieve.books import CatalogsUnreachable, FindResult, Found, Rights, Tried
from cnskill_gen.retrieve.search import NoSearch

DOC = Document(title="Selling", sections=[Section(title="1", text="先问再报价。" * 2000)])


def search(tmp_path, monkeypatch, result):
    def fake(*a, **k):
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(pipeline, "find_books", fake)
    events = []
    cfg = pipeline.PipelineConfig(data_dir=tmp_path)
    return lambda: pipeline.search_books("谈判", object(), NoSearch(), cfg, events.append), events


def test_sources_carry_rights_and_label(tmp_path, monkeypatch):
    f = Found(title="Talk", author="Ann", page="https://a.example", rights=Rights(ok=True, basis="author_published", evidence="作者网站公开"), full_text=False, fetched_at="t", content_hash="h", document=DOC)
    go, _ = search(tmp_path, monkeypatch, FindResult(sources=[f], enough=True))
    [s] = go()
    assert s.kind == "book" and "不是原书全文" in s.title and s.metadata()["rights"] == "作者网站公开"
    schema = json.loads((Path(__file__).parents[2] / "skill-schema/sources.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate([s.metadata()], schema)


def test_not_enough_stops_and_lists_reasons(tmp_path, monkeypatch):
    go, events = search(tmp_path, monkeypatch, FindResult(tried=[Tried(title="某书", where="x", reason="只能借阅")]))
    with pytest.raises(pipeline.SourcesUnavailable, match="没有找到足够"):
        go()
    assert any("某书" in e.message and "只能借阅" in e.message for e in events)


def test_outage_is_reported_as_outage(tmp_path, monkeypatch):
    go, _ = search(tmp_path, monkeypatch, CatalogsUnreachable("所有书库都连不上，请稍后重试。"))
    with pytest.raises(pipeline.SourcesUnavailable, match="连不上"):
        go()
