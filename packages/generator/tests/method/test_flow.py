"""用假模型把阶段 0–1.6 从头跑到尾，验证程序本身不跳步、不漏项。"""
import json
import re

import pytest

from cnskill_gen.engine.gates import s15
from cnskill_gen.engine.runner import Context, run
from cnskill_gen.engine.store import MemoryStore
from cnskill_gen.method.base import Corpus, split
from cnskill_gen.method.pipeline import READ_STAGES, audit
from cnskill_gen.method.s1_extract import shorten
from cnskill_gen.method.s15_verify import VerifyStage, final_units
from cnskill_gen.models import Chunk

ASK, PRICE = "先问客户现在怎么解决这个问题。", "报价前写出两个备选方案。"
CHUNKS = [
    Chunk(id="S01-c001", source_id="S01", section="提问", text=f"{ASK}再确认谁来决定。"),
    Chunk(id="S01-c002", source_id="S01", section="报价", text=f"{PRICE}有一次我们没有写，客户当场拒绝。"),
    Chunk(id="S01-c003", source_id="S01", section="版权页", text="版权所有。"),
]
NEED = "帮我准备销售报价——独一无二的需求"


class Script:
    """按任务名返回内容；over 可以替换某一步的回答。"""

    def __init__(self, **over):
        self.over, self.log = over, []

    def complete(self, task, system, user, json_mode=False, context=None):
        name = task.replace(":", "_")
        nth = sum(t == task for t, _, _ in self.log)
        self.log.append((task, system, user))
        fn = self.over.get(name)
        out = fn(self, user, nth) if fn else None
        if out is None:
            out = getattr(self, name)(user)
        return out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)

    def users(self, prefix):
        return [u for t, _, u in self.log if t.startswith(prefix)]

    def s0_notes(self, u):
        note = lambda c, k, p: {"chunk_id": c, "kind": k, "point": p}  # noqa: E731
        return {"sections": [{"id": "S01#01", "notes": [note("S01-c001", "method", "先问")]}, {"id": "S01#02", "notes": [note("S01-c002", "method", "写备选")]}, {"id": "S01#03", "notes": [], "nothing": "版权页"}]}

    def s0_read_structure(self, u):
        return {"kind": "实操", "thesis": "先问再报价。", "problem": "报价被拒", "skeleton": [{"point": "先问", "relation": "在报价之前", "chunk_ids": ["S01-c001"]}], "short_reason": "资料很短"}

    def s0_read_interpret(self, u):
        return {"terms": [], "claims": [{"claim": "先问", "evidence": "没有给出", "chunk_ids": ["S01-c001"]}], "argument": "先问后报", "short_reason": "资料很短"}

    def s0_read_critique(self, u):
        return dict.fromkeys(("era", "stance", "assumptions", "objections"), {"text": "待核查", "status": "unverified"})

    def s0_read_apply(self, u):
        return {"tasks": [{"task": "问清客户", "deliverable": "问题清单", "chunk_ids": ["S01-c001"]}]}

    s0_read_apply2 = s0_read_apply3 = s0_read_apply

    def s0_voices(self, u):
        return {"role": "own", "who": "作者", "reason": "第一人称"}

    def s0_homes(self, u):
        return {"homes": [{"draft": i, "task": 1} for i in re.findall(r'"id": "([DM]\d+)"', u)]}

    def s0_apart(self, u):
        return {"apart": []}

    def s0_sections(self, u):
        return {"sections": [{"id": "S01#01", "tasks": ["D01"]}, {"id": "S01#02", "missing_task": "准备报价", "missing_deliverable": "报价方案"}]}

    def s0_tasks(self, u):
        return {"tasks": [{"task": "问清客户", "deliverable": "问题清单", "merged_from": ["D01", "D02", "D03"]}, {"task": "准备报价", "deliverable": "报价方案", "merged_from": ["M01"]}]}

    def s0_rank(self, u):
        return {"ranks": [{"id": f"task-0{i}", "importance": "high", "rationale": "主线"} for i in (1, 2)]}

    def s0_review_skeleton(self, u):
        return {"problems": []}

    s0_review_tasks = s0_review_skeleton

    def cand(self, quote, chunk, task, **k):
        return {"title": quote[:6], "type": "procedure", "chunk_id": chunk, "source_quote": quote, "summary": quote, "tags": ["报价"], "task_ids": [task], "steps": [quote], **k}

    def s1_extract_framework(self, u):
        return {"candidates": [self.cand(ASK, "S01-c001", "task-01"), self.cand(PRICE, "S01-c002", "task-02")]}

    def s1_extract_principle(self, u):
        return {"candidates": [self.cand(PRICE, "S01-c002", "task-02", type="principle")]}

    def s1_extract_case(self, u):
        return {"candidates": [self.cand("有一次我们没有写，客户当场拒绝。", "S01-c002", "task-02", type="case", experience="亲历", outcome="被拒绝", bound_to=["准备报价"])]}

    def s1_extract_counter_example(self, u):
        return {"candidates": []}

    s1_extract_term = s1_extract_counter_example

    def requote(self, u):
        return {"quotes": []}

    def ids(self, u):
        return list(dict.fromkeys(re.findall(r'"id": "([fp]-[^"]+)"', u)))

    def s15_merge(self, u):
        return {"methods": [{"title": "问清客户", "purpose": "得到问题清单"}, {"title": "准备报价", "purpose": "得到方案"}]}

    def s15_assign(self, u):
        first = 'f-01-01'
        return {"assign": [{"id": i, "unit": "U01" if i == first else "U02"} for i in self.ids(u)]}

    def s15_pairs(self, u):
        return {"pairs": []}

    def s15_deliver(self, u):
        return {"tasks": [{"id": f"task-0{i}", "units": [k] if f'"id": "{k}"' in u else []} for i, k in ((1, "U01"), (2, "U02"))]}

    def s15_build(self, u):
        quote, chunk = (ASK, "S01-c001") if "问清客户" in u.split("candidates")[0] else (PRICE, "S01-c002")
        return {"title": "方法", "type": "procedure", "summary": "做事", "outputs": ["一份清单"], "steps": [{"text": quote, "chunk_id": chunk, "quote": quote}]}

    def s15_v1(self, u):
        return {"parts": [{"id": i, "verdict": "supported"} for i in re.findall(r'"id": "([csj]\d+)"', u)]}

    def s15_needs(self, u):
        return {"needs": []}

    def s15_case(self, u):
        return {"input": "我要给一家餐厅报价", "checks": ["有备选", "有问题"]}

    def s15_perform(self, u):
        return "备选一、备选二"

    def s15_v2(self, u):
        return {"results": [{"n": 2, "passed": True}, {"n": 1, "passed": True}], "invented": [{"rule": "多说一句", "kind": "rule", "needed": False}, {"rule": "这家店选蓝色", "kind": "applied", "needed": True}]}

    def s15_v3(self, u):
        return {"benefit": "fewer_omissions", "detail": "不会漏掉备选"}

    def s15_review(self, u):
        return {"agree": True, "reason": "同意"}

    s15_review_dropped = s15_review

    def s16_answers(self, u):
        yes = {"passed": True, "reason": "是"}
        return {**dict.fromkeys(("intent", "contract", "standalone", "reuse", "testable"), yes), "frequency": 4}


def go(store=None, corpus=CHUNKS, **over):
    llm = Script(**over)
    ctx = Context(run_id="r", store=store or MemoryStore(), llm=llm, config={"corpus": Corpus(corpus), "requirement": NEED}, concurrency=3)
    return run(list(READ_STAGES), ctx), ctx, llm


def test_whole_flow_completes_and_everything_is_accounted_for():
    state, ctx, _ = go()
    a = audit(ctx)
    assert state.status == "complete", state.gaps
    assert [t["status"] for t in a["tasks"]] == ["verified", "verified"]
    assert len(a["candidates"]) == 4 and all(c["reason"] for c in a["candidates"].values())
    assert {u["destination"] for u in a["units"]} == {"promoted"}


def test_task_list_never_sees_requirement_but_ranking_does():
    _, _, llm = go()
    assert all(NEED not in u for p in ("s0_notes", "s0_read", "s0_sections", "s0_tasks", "s1_extract") for u in llm.users(p))
    assert NEED in llm.users("s0_rank")[0]


def test_four_readings_and_five_extractors_are_separate_calls():
    _, _, llm = go()
    assert len(llm.users("s0_read")) == 6 and len({t for t, _, _ in llm.log if t.startswith("s1_extract")}) == 5
    assert all("S01-c003" in u for p in ("s1_extract:framework", "s1_extract:principle") for u in llm.users(p))


def test_draft_left_out_is_given_a_home_not_lost():
    lazy = lambda s, u, n: {"tasks": [{**t, "merged_from": t["merged_from"][:1]} for t in s.s0_tasks(u)["tasks"]]}  # noqa: E731
    state, ctx, llm = go(s0_tasks=lazy)
    assert state.status == "complete" and len(llm.users("s0_tasks")) == 1
    assert ctx.require("s0_tasks")["tasks"].data["tasks"][0]["merged_from"] == ["D01", "D02", "D03"]


def test_swallowed_task_is_split_out():
    apart = lambda s, u, n: {"apart": [{"drafts": ["D02", "D03", "D99"], "task": "列名单", "deliverable": "名单"}]}  # noqa: E731
    rank = lambda s, u, n: {"ranks": [{"id": f"task-0{i}", "importance": "medium", "rationale": "有用"} for i in (1, 2, 3)]}  # noqa: E731
    _, ctx, _ = go(s0_apart=apart, s0_rank=rank)
    assert [t["merged_from"] for t in ctx.require("s0_tasks")["tasks"].data["tasks"]] == [["D01"], ["M01"], ["D02", "D03"]]


def test_importance_is_the_middle_of_three_votes():
    odd = lambda s, u, n: {"ranks": [{"id": f"task-0{i}", "importance": "low", "rationale": "这次看走眼"} for i in (1, 2)]} if n == 0 else None  # noqa: E731
    _, ctx, _ = go(s0_rank=odd)
    assert {t["importance"] for t in ctx.require("s0_tasks")["tasks"].data["tasks"]} == {"high"}


def test_retelling_is_not_the_authors_word():
    """第二份资料只是读后感：只有它讲过的方法要标为待核查，不去演练。"""
    more = [*CHUNKS, Chunk(id="S02-c001", source_id="S02", section="读后感", text="书评说要跟着潮流走，这样更容易成交。")]
    voice = lambda s, u, n: {"role": "retold", "who": "作者", "reason": "书评"} if "书评" in u else None  # noqa: E731
    notes = lambda s, u, n: {"sections": [{"id": "S02#01", "notes": [{"chunk_id": "S02-c001", "kind": "method", "point": "跟潮流"}]}]} if "S02-c001" in u else None  # noqa: E731
    build = lambda s, u, n: {**s.s15_build(u), "steps": [{"text": "跟着潮流走", "chunk_id": "S02-c001", "quote": "书评说要跟着潮流走"}]} if "问清客户" in u.split("candidates")[0] else None  # noqa: E731
    where = lambda s, u, n: {"sections": [*s.s0_sections(u)["sections"], {"id": "S02#01", "none_reason": "读后感"}]}  # noqa: E731
    found = lambda s, u, n: {"candidates": []} if "S02-c001" in u else None  # noqa: E731
    over = {f"s1_extract_{k}": found for k in ("framework", "principle", "case")}
    _, ctx, _ = go(corpus=more, s0_voices=voice, s0_notes=notes, s0_sections=where, s15_build=build, **over)
    units = {u["id"]: u for u in audit(ctx)["units"]}
    assert units["U01"]["decision"] == "needs_review" and "转述" in units["U01"]["reason"] and units["U02"]["decision"] == "verified"


def test_skipped_section_is_asked_again_alone_then_sent_back():
    lazy = lambda s, u, n: {"sections": s.s0_notes(u)["sections"][:1]} if n < 2 else None  # noqa: E731
    state, _, llm = go(s0_notes=lazy)
    asked = llm.users("s0_notes")
    assert "S01-c001" not in asked[1] and "S01-c002" in asked[1]
    assert state.status == "complete" and len(asked) == 3 and "S01#02 没有记笔记" in asked[2]


def test_section_without_destination_is_asked_again():
    state, _, llm = go(s0_sections=lambda s, u, n: {"sections": s.s0_sections(u)["sections"][:1]} if n == 0 else None)
    assert state.status == "complete" and "S01#01" not in llm.users("s0_sections")[1].split("S01#02")[0]


def test_batches_never_mix_sources():
    two = [*CHUNKS, Chunk(id="S02-c001", source_id="S02", section="一", text="短")]
    assert [[c.source_id for c in b] for b in split(two, 99_999)] == [["S01"] * 3, ["S02"]]


def test_forgotten_section_note_adds_task():
    """初稿清单漏了“准备报价”，逐节查漏时补上，后面真的做成了方法。"""
    _, ctx, _ = go()
    assert ctx.require("s0_tasks")["tasks"].data["tasks"][1]["merged_from"] == ["M01"]


def test_reviewer_can_add_a_missing_task_but_author_cannot():
    extra = {"task": "复盘报价", "deliverable": "复盘表", "merged_from": [], "chunk_ids": ["S01-c002"]}
    more = lambda s, u, n: {"tasks": [*s.s0_tasks(u)["tasks"], extra]}  # noqa: E731
    rank = lambda s, u, n: {"ranks": [{"id": f"task-0{i}", "importance": "medium", "rationale": "有用"} for i in (1, 2, 3)]}  # noqa: E731
    _, ctx, _ = go(s0_tasks=lambda s, u, n: more(s, u, n) if n else None, s0_rank=rank, s0_review_tasks=lambda s, u, n: {"problems": ["漏了复盘 S01-c002"]} if n == 0 else None)
    assert len(ctx.require("s0_tasks")["tasks"].data["tasks"]) == 3
    state, _, llm = go(s0_tasks=lambda s, u, n: more(s, u, n) if n == 0 else None, s0_rank=rank)
    assert state.status == "complete" and "不是由草稿合成" in llm.users("s0_tasks")[1]


def test_altered_quote_is_found_again_once():
    wrong = lambda s, u, n: {"candidates": [s.cand("先去问一问客户现在怎么解决", "S01-c001", "task-01")]}  # noqa: E731
    fix = lambda s, u, n: {"quotes": [{"n": 1, "chunk_id": "S01-c001", "quote": ASK}]}  # noqa: E731
    _, ctx, llm = go(s1_extract_framework=wrong, requote=fix)
    b = ctx.require("s1_extract")["framework.01"].data
    assert b["candidates"][0]["source_quote"] == ASK and b["candidates"][0]["id"].startswith("f-") and len(llm.users("requote")) == 1


def test_long_or_spliced_quote_is_shortened_by_code_not_dropped():
    long = "这一步要问清楚现在的做法。" * 20
    c = Corpus([Chunk(id="S01-c001", source_id="S01", section="一", text=f"{long}然后写出两个可以选择的备选方案。")])
    a, b = {"q": long}, {"q": "然后写出两个可以选择的备选方案。……原书没有的话"}
    assert shorten(c, a, "q", ["S01-c001"]) == shorten(c, b, "q", ["S01-c001"]) == "S01-c001"
    assert len(a["q"]) <= 150 and a["q"].endswith("。") and b["q"] == "然后写出两个可以选择的备选方案。"
    speech = "well you know what we did was we just kept talking to them " * 12
    talk, d = Corpus([Chunk(id="S01-c001", source_id="S01", section="一", text=speech)]), {"q": speech}
    assert shorten(talk, d, "q", ["S01-c001"]) and d["q"] in speech and len(d["q"]) > 40
    assert shorten(c, {"q": "完全没有出现过的一句话真的没有"}, "q", ["S01-c001"]) is None


def test_quote_that_cannot_be_found_is_rejected_with_reason():
    wrong = lambda s, u, n: {"candidates": [s.cand("书里根本没有这句话真的", "S01-c001", "task-01"), s.cand(ASK, "S01-c001", "task-01")]}  # noqa: E731
    _, ctx, _ = go(s1_extract_framework=wrong)
    b = ctx.require("s1_extract")["framework.01"].data
    assert len(b["candidates"]) == 1 and "对不上" in b["rejected"][0]["reason"]


def test_important_task_without_candidate_is_searched_then_read_in_full_then_gap():
    only = lambda s, u, n: {"candidates": [s.cand(ASK, "S01-c001", "task-01")]}  # noqa: E731
    none = lambda s, u, n: {"candidates": []}  # noqa: E731
    state, ctx, llm = go(s1_extract_framework=only, s1_extract_principle=none)
    assert ctx.require("s1_cover")["task-02"].data["read_all"] and len(llm.users("s1_extract:framework")) == 3
    assert state.status == "draft" and any(g.key == "task-02" and g.severity == "high" for g in state.gaps)


def test_forgotten_candidate_is_asked_again():
    lazy = lambda s, u, n: {"assign": s.s15_assign(u)["assign"][:1]}  # noqa: E731
    state, ctx, llm = go(s15_assign=lazy)
    assert state.status == "complete" and len(llm.users("s15_assign")) == 3
    assert sum(len(u["candidate_ids"]) for u in ctx.require("s15_merge")["merge"].data["units"]) == 3


def test_same_method_is_merged_by_code():
    same = lambda s, u, n: {"pairs": [{"a": "U01", "b": "U02", "same_input": True, "same_steps": True, "same_output": True}]}  # noqa: E731
    _, ctx, _ = go(s15_pairs=same)
    [u] = ctx.require("s15_merge")["merge"].data["units"]
    assert len(u["candidate_ids"]) == 3


def test_unsupported_content_goes_back_to_rewrite_then_never_passes():
    bad = lambda s, u, n: {"parts": [{"id": "s1", "verdict": "unsupported", "reason": "原文没说"}]}  # noqa: E731
    state, ctx, llm = go(s15_v1=bad)
    assert state.status == "stopped" and len(llm.users("s15_build")) == 4 and "原文不支持" in llm.users("s15_build")[-1]


def test_unsupported_sentence_is_removed_not_the_whole_method():
    two = lambda s, u, n: {**s.s15_build(u), "judgement": [{"text": "打八折", "chunk_id": "S01-c001", "quote": ASK}]}  # noqa: E731
    v1 = lambda s, u, n: {"parts": [{"id": "s1", "verdict": "supported"}, {"id": "j1", "verdict": "unsupported", "reason": "没说打折"}]}  # noqa: E731
    state, ctx, llm = go(s15_build=two, s15_v1=v1)
    assert state.status == "complete" and not any("打八折" in u for u in llm.users("s15_perform") + llm.users("s16_answers"))
    assert ctx.require("s15_verify")["U01"].data["v1"]["removed"][0]["text"] == "打八折" and not final_units(ctx)["U01"]["judgement"]


def test_skipped_checks_are_asked_again():
    lazy = lambda s, u, n: {"results": [{"n": 1, "passed": True}]} if "第 1、2 条" in u else None  # noqa: E731
    state, _, llm = go(s15_v2=lazy)
    assert state.status == "complete" and any("第 2 条" in u for u in llm.users("s15_v2"))


def test_touching_a_task_is_not_completing_it():
    """两个方法都沾到了任务二，但能交出成果的那个没过：任务二不能算完成。"""
    bad = {"results": [{"n": 1, "passed": False}, {"n": 2, "passed": True}]}
    state, ctx, _ = go(s15_v2=lambda s, u, n: bad if PRICE in u else None)
    rows = {t["id"]: t["status"] for t in audit(ctx)["tasks"] if t["id"] == "task-01"}
    assert state.status == "draft" and rows == {"task-01": "verified"} and [g.key for g in state.gaps if g.severity == "high"] == ["task-02"]


def test_side_story_outside_the_task_list_is_only_reference():
    lone = lambda s, u, n: {"tasks": [{"id": "task-01", "units": ["U01"]}, {"id": "task-02", "units": []}]}  # noqa: E731
    for on, want in ((True, "verified"), (False, "reference")):
        _, ctx, _ = go(s15_deliver=lone, s15_topic=lambda s, u, n, on=on: {"on_topic": on, "reason": "随口聊到"})
        assert {u["id"]: u["decision"] for u in audit(ctx)["units"]}["U02"] == want


def test_important_task_without_method_is_confirmed_alone():
    miss = lambda s, u, n: {"tasks": [{"id": "task-01", "units": ["U01"]}, {"id": "task-02", "units": []}]} if n == 0 else None  # noqa: E731
    state, _, llm = go(s15_deliver=miss)
    assert state.status == "complete" and len(llm.users("s15_deliver")) == 2


def test_failed_walkthrough_needs_two_more_passes():
    fail = {"results": [{"n": 1, "passed": False}, {"n": 2, "passed": True}]}
    unit = go()[1].require("s15_build")["U01"].data
    for bad, want in (({0}, "verified"), ({0, 1}, "reference"), ({0, 2}, "reference")):
        _, ctx, _ = go()
        ctx.llm = Script(s15_v2=lambda s, u, n, bad=bad: fail if n in bad else None)
        [job] = [j for j in VerifyStage().jobs(ctx) if j.key == "U01"]
        out = VerifyStage().work(ctx, job, None)
        assert len(out["v2"]["tries"]) == 3 and s15.decide(unit, out)[0] == want


def test_unexplained_formula_is_not_walked_through():
    state, _, llm = go(s15_needs=lambda s, u, n: {"needs": [{"item": "修正系数", "explained": False}]})
    assert state.status == "stopped" and not llm.users("s15_perform")


def test_performer_sees_only_method_and_input():
    _, _, llm = go()
    [(s, u)] = [(s, u) for t, s, u in llm.log if t == "s15_perform"][:1]
    assert "有备选" not in s + u and "S01-c00" not in s + u and "我要给一家餐厅报价" in u


def test_wrong_rejection_is_sent_back():
    miss = lambda s, u, n: {"results": [{"n": 1, "passed": True}, {"n": 2, "passed": True}], "invented": [{"rule": "公式", "kind": "rule", "needed": True}]} if n < 6 else None  # noqa: E731
    disagree = lambda s, u, n: {"agree": False, "reason": "原文里有"} if n < 2 else None  # noqa: E731
    state, _, llm = go(s15_v2=miss, s15_review=disagree)
    assert state.status == "complete" and len(llm.users("s15_build")) == 4


def test_resume_does_not_repeat_finished_work():
    store = MemoryStore()
    go(store)
    _, _, llm = go(store)
    assert not llm.log


@pytest.mark.parametrize("stage", [s.name for s in READ_STAGES])
def test_no_stage_can_be_removed(stage):
    needed = any(stage in s.needs for s in READ_STAGES)
    if needed:
        with pytest.raises(ValueError, match="顺序"):
            run([s for s in READ_STAGES if s.name != stage], Context(run_id="r", store=MemoryStore()))
    else:
        assert stage == READ_STAGES[-1].name or stage == "s15_review"


def test_splitting_out_an_existing_task_adds_no_duplicate():
    def apart(s, u, n):
        f = json.loads(u.split("\n\n")[0])
        row = json.loads(re.search(r"\[\{.*\}\]", u.split("\n\n", 1)[1], re.S)[0])[0]
        return {"apart": [{"drafts": [row["drafts"][0]["id"]], "task": f["others"][-1], "deliverable": "换个说法"}, {"drafts": [row["drafts"][-1]["id"]], "task": "没有交付物", "deliverable": ""}]}

    _, ctx, _ = go(s0_apart=apart)
    names = [t["task"] for t in ctx.require("s0_tasks")["tasks"].data["tasks"]]
    assert len(names) == len(set(names)) and "没有交付物" not in names
