"""通读、查漏补读、合并出处、返工和验收。用可编排的假模型，只检查流程本身。"""
import json

import pytest

from cnskill_gen import distill
from cnskill_gen.chunk import with_neighbors
from cnskill_gen.llm import LLMError
from cnskill_gen.mock import MockLLM
from cnskill_gen.models import Candidate, Chunk, Overview, TaskPlan, Verdict
from cnskill_gen.parse import parse_bytes
from cnskill_gen.pipeline import JobInput, PipelineConfig, SourcesTooLong, Upload, run_pipeline
from cnskill_gen.retrieve.search import NoSearch

PLAN = TaskPlan(name_zh="测试", slug="t", goal="目标")


def chunk(i, text="普通内容", source="S01"):
    return Chunk(id=f"{source}-c{i:03d}", source_id=source, section=f"第{i}节", text=text)


class Script(MockLLM):
    """按阶段名覆盖回答，其余沿用演示模型；记录每次调用。"""

    def __init__(self, **handlers):
        self.handlers, self.calls = handlers, []

    def complete(self, task, system, user, *, json_mode=False, context=None):
        self.calls.append((task, user))
        h = self.handlers.get(task.split(":")[0])
        if h is None:
            return super().complete(task, system, user, json_mode=json_mode, context=context)
        out = h(user, context)
        return out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)


def test_methods_and_principles_read_every_chunk():
    chunks = [chunk(i) for i in range(1, 201)]
    chunks[150] = chunk(151, "比如有一家公司这样做")
    llm = Script(extract=lambda u, c: {"candidates": []})
    distill.extract(llm, PLAN, Overview(thesis="x"), chunks, limit=24)
    for kind in ("framework", "principle"):
        text = "".join(u for t, u in llm.calls if t == f"extract:{kind}")
        assert all(f"[{c.id}]" in text for c in chunks)
    cases = "".join(u for t, u in llm.calls if t == "extract:case")
    assert "[S01-c150]" in cases and "[S01-c151]" in cases and "[S01-c152]" in cases and "[S01-c001]" not in cases


def test_overview_sees_text_beyond_the_first_part():
    chunks = [chunk(i, "字" * 1800) for i in range(1, 60)] + [chunk(60, "最后一章的关键内容")]
    llm = Script(overview=lambda u, c: {"thesis": "t", "key_tasks": ["a"]})
    distill.overview(llm, PLAN, chunks)
    assert any("最后一章的关键内容" in u for _, u in llm.calls)


def test_neighbors_stay_within_one_source():
    a, b = [chunk(1), chunk(2)], [chunk(1, source="S02"), chunk(2, source="S02")]
    assert [c.id for c in with_neighbors([b[0]], a + b)] == ["S02-c001", "S02-c002"]


def test_failed_batch_is_split_then_reported():
    chunks = [chunk(1), chunk(2, "坏块")]

    def answer(user, ctx):
        if "坏块" in user:
            raise LLMError("超时")
        return {"candidates": [{"title": "好", "chunk_id": "S01-c001", "source_quote": "普通内容", "summary": "s"}]}

    found, failures = distill.extract(Script(extract=answer), PLAN, Overview(thesis="x"), chunks, kinds=("framework",))
    assert [c.title for c in found] == ["好"]
    assert len(failures) == 1 and "S01-c002" in failures[0]


def test_all_batches_failing_stops_the_job():
    def boom(user, ctx):
        raise LLMError("超时")

    with pytest.raises(LLMError, match="全部失败"):
        distill.extract(Script(extract=boom), PLAN, Overview(thesis="x"), [chunk(1)])


def test_gap_is_reread_with_search_terms():
    chunks = [chunk(i) for i in range(1, 50)] + [chunk(50, "pricing tiers: start from the value metric")]
    ov = Overview(thesis="x", key_tasks=["定价分档"])
    llm = Script(
        coverage=lambda u, c: {"tasks": [{"index": 1, "candidate_ids": [], "search_terms": ["pricing", "tiers"]}]},
        extract=lambda u, c: {"candidates": [{"title": "分档", "chunk_id": "S01-c050", "source_quote": "start from the value metric", "summary": "s"}] if c["kind"] == "framework" else []},
    )
    coverage, terms = distill.map_tasks(llm, PLAN, ov, [])
    assert coverage[0].status == "gap"
    added, _ = distill.reread_gaps(llm, PLAN, ov, chunks, coverage, terms, [Candidate(id="f07", type="framework", title="旧")])
    assert [c.id for c in added] == ["f08"] and coverage[0].reread and coverage[0].status == "reference"
    distill.settle_coverage(coverage, added, {})
    assert coverage[0].status == "covered"


def test_group_keeps_every_source_for_the_card():
    cands = [Candidate(id=f"f0{i}", type="framework", title=f"做法{i}", chunk_id=f"S01-c00{i}", source_quote="q", summary="s", steps=["a"]) for i in (1, 2, 3)]
    verdicts = [Verdict(candidate_id=c.id, decision="verified", v1_source=True, v2_executable=True, v3_gain=True, reason="r") for c in cands]
    llm = Script(group=lambda u, c: {"groups": [{"id": "f01", "title": "合并", "members": ["f02", "f02", "不存在"], "tasks": [1, 9]}]})
    units, tasks = distill.group_units(llm, PLAN, Overview(thesis="x", key_tasks=["一"]), cands, verdicts)
    assert units[0].members == ["f02"] and tasks == {"f01": [1]}
    assert verdicts[1].merged_into == "f01" and verdicts[2].decision == "reference"
    cards, lost = distill.write_cards(llm, PLAN, units, cands, {c.id: c for c in [chunk(1), chunk(2, "第二处原文"), chunk(3)]})
    prompt = next(u for t, u in llm.calls if t == "card")
    assert "第二处原文" in prompt and cards[0].r_more == ["S01 · 第2节"] and not lost


def test_unjudged_candidate_needs_review():
    llm = Script(verify=lambda u, c: {"verdicts": []})
    v = distill.verify(llm, PLAN, [Candidate(id="f01", type="framework", title="a")])
    assert v[0].decision == "needs_review"


# ---------- 整条流水线 ----------
def run(tmp_path, sample_md, llm, **cfg):
    events = []
    job = JobInput(requirement="帮我做一个发票核对 Skill", uploads=[Upload(sample_md, "invoice.md")])
    r = run_pipeline(job, llm=llm, search=NoSearch(), cfg=PipelineConfig(data_dir=tmp_path / "d", **cfg), allocate=lambda p: (tmp_path / "out" / "0.1.0", "0.1.0"), emit=events.append)
    return r, events


def failing_until(marker):
    """回答里要有 marker 才算过；marker 只有返工写进系统提示词后才出现。"""

    def answer(user, ctx):
        from pathlib import Path

        ok = marker in (Path(ctx["pkg"]) / "prompt.md").read_text(encoding="utf-8")
        return "确认任务和材料 整理结论" if ok else "什么都没做"

    return answer


def test_failed_tests_are_repaired_and_holdout_stays_hidden(tmp_path, sample_md):
    llm = Script(test=failing_until("必须逐项核对"), repair=lambda u, c: {"analysis": "补上要求", "spec": {"prompt_system": "必须逐项核对"}, "cards": []})
    r, _ = run(tmp_path, sample_md, llm)
    t = r.report.tests
    assert r.report.passed and t["repairs"][0]["kept"] and t["repairs"][0]["after"] == t["repairs"][0]["total"]
    assert t["holdout"] == {"passed": 2, "total": 2}
    held = json.loads((r.package_dir / "tests" / "expected.json").read_text(encoding="utf-8"))
    inputs = {c["id"]: c["input"] for c in json.loads((r.package_dir / "tests" / "cases.json").read_text(encoding="utf-8"))}
    repair_prompt = next(u for task, u in llm.calls if task == "repair")
    hidden = [inputs[i] for i, rule in held.items() if rule.get("holdout")]
    assert len(hidden) == 2 and not any(h in repair_prompt for h in hidden)
    assert "必须逐项核对" in (r.package_dir / "prompt.md").read_text(encoding="utf-8")
    assert "answers" not in t


def test_useless_repair_is_rolled_back_and_reported_as_failed(tmp_path, sample_md):
    llm = Script(test=lambda u, c: "什么都没做", repair=lambda u, c: {"analysis": "乱改", "spec": {"prompt_system": "改坏了"}, "cards": []})
    r, _ = run(tmp_path, sample_md, llm)
    assert not r.report.passed and [x["kept"] for x in r.report.tests["repairs"]] == [False, False]
    assert "改坏了" not in (r.package_dir / "prompt.md").read_text(encoding="utf-8")


def test_no_advantage_over_plain_is_a_warning(tmp_path, sample_md):
    r, _ = run(tmp_path, sample_md, MockLLM())
    assert r.report.tests["compare"]["same"] == 5
    assert any("没有优势" in w for w in r.report.warnings)


def test_compare_needs_both_orders_to_agree(tmp_path, sample_md):
    always_a = Script(compare=lambda u, c: {"winner": "A", "reason": "偏爱第一个"})
    r, _ = run(tmp_path, sample_md, always_a)
    assert r.report.tests["compare"]["better"] == 0


def test_too_long_sources_stop_instead_of_truncating(tmp_path, sample_md):
    with pytest.raises(SourcesTooLong):
        run(tmp_path, sample_md, MockLLM(), max_source_chars=50)


def test_subtitles_keep_timestamps_and_drop_repeats():
    srt = "1\n00:00:01,000 --> 00:00:03,000\n<i>先看三件事</i>\n\n2\n00:00:03,000 --> 00:00:05,000\n先看三件事\n2024\n\n3\n00:02:30,500 --> 00:02:40,000\n第二部分\n"
    doc = parse_bytes(srt.encode(), filename="课程.srt")
    assert [(s.title, s.text) for s in doc.sections] == [("00:00:01", "先看三件事\n2024"), ("00:02:30", "第二部分")]
    vtt = "WEBVTT\nKind: captions\n\n01:05.000 --> 01:08.000 align:start\n你好\n"
    assert parse_bytes(vtt.encode(), filename="a.vtt").sections[0].title == "00:01:05"
