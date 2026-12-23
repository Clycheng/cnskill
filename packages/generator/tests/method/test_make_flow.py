"""用假模型走完全部阶段：写卡片、找关系、测试返工、编译。"""
import json
import re

import pytest

from cnskill_gen.engine.runner import Context, run
from cnskill_gen.engine.store import MemoryStore
from cnskill_gen.method import s5_compile
from cnskill_gen.method.base import Corpus
from cnskill_gen.method.bridge import convert, first_try, test_report as report_of
from cnskill_gen.method.pipeline import METHOD_STAGES
from cnskill_gen.method.s4_tests import has_number, live, suites
from cnskill_gen.method.s5_compile import compile_package, site_files
from cnskill_gen.pipeline import Distilled

from .test_flow import CHUNKS, NEED, Script


class Maker(Script):
    def uid(self, u):
        return "U01" if "先问客户" in u.split('"others"')[0] else "U02"

    def s15_build(self, u):
        out = super().s15_build(u)
        return {**out, "title": "问清客户" if "先问客户" in out["steps"][0]["text"] else "准备报价", "inputs": ["客户"]}

    def s2_cards(self, u):
        f = json.loads(u.split("\n\n上一稿")[0])
        one = "先问客户" in f["method"]
        kinds = [("warning", f["warnings"]), ("blind_spot", list(f["limits"])), ("confusable", list(f["others"]))]
        bounds = [{"kind": "not_for", "text": "写合同"}] + [{"kind": k, "text": f"{k} 说明", "basis": v[0]["id"] if isinstance(v[0], dict) else v[0]} for k, v in kinds if v]
        case = {"kind": "原书案例", "id": f["cases"][0]["id"]} if f["cases"] else {"kind": "合成演练"}
        name = "问清客户" if one else "准备报价"
        return {
            "slug": "Ask First" if one else "quote plan", "one_liner": f"{name}再说", "intents": [name], "quote_id": f["quotes"][0]["id"], "i": [f"{name}第{n}行" for n in range(5)],
            "a1": [{**case, "situation": "餐厅", "action": "照做", "outcome": "未说明"}], "triggers": [{"scene": "报价前", "says": "怎么办"}] * 3, "keywords_zh": ["报价"], "keywords_en": ["quote"],
            "description": f"{name}时用。不用于写合同。", "inputs": [{"name": "客户", "ask": "客户是谁？"}], "steps": [{"action": name, "done_when": "写下来了"}], "branches": ["如果没有客户就先问"], "outputs": ["清单"], "boundaries": bounds,
        }

    def s2_fix(self, u):
        return {"description": "改过了，报价时用。不用于写合同。", "triggers": [{"scene": "新场景", "says": "新说法"}] * 3, "keywords_zh": ["报价"], "keywords_en": ["quote"], "inputs": [{"name": "客户", "ask": "是谁？"}], "steps": [{"action": "改过的步骤", "done_when": "好了"}], "branches": ["如果缺信息就先问"], "outputs": ["清单"], "boundaries": [{"kind": "not_for", "text": "写合同"}, {"kind": "blind_spot", "text": "局限", "basis": "L1"}, {"kind": "confusable", "text": "区别", "basis": self.uid_other(u)}]}

    def uid_other(self, u):
        return next(iter(json.loads(u.split("\n\n上一稿")[0])["others"]))

    def s2_check(self, u):
        return {"items": [{"id": i, "verdict": "supported"} for i in re.findall(r'"id": "((?:I|E|B|A1-)\d+)"', u)]}

    def s2_readable(self, u):
        return {"readable": True}

    def s3_links(self, u):
        f = json.loads(u)
        return {"links": [{"to": f["others"][0]["id"], "kind": "contrasts", "reason": "二选一", "use_this_when": f"需要{f['this']['title']}时", "use_other_when": f"需要{f['others'][0]['title']}时"}]}

    def s3_real(self, u):
        return {"links": [{"id": i, "real": True} for i in dict.fromkeys(re.findall(r'"id": "(U\d+>U\d+:\w+)"', u))]}

    def s3_entry(self, u):
        return {"description": "帮第一次报价的人准备报价：先问清客户现在怎么解决问题，再写出两个备选方案，最后做成报价。不用于写合同。", "principles": [{"text": t, "from": [i]} for t, i in (("先问", "U01"), ("备选", "U02"), ("少猜", "U01"))], "out_of_scope": ["写合同"], "stop_conditions": ["没有客户信息"]}

    def s4_suite(self, u):
        f, self.made = json.loads(u), getattr(self, "made", 0)
        me, rows = self.uid(f["this"]), []
        for g, n in f["need"].items():
            for _ in range(n):
                self.made += 1
                rows.append({"group": g, "prompt": f"{me} {g} 题 {self.made}", "expect": True, "target": f["others"][0]["id"] if g == "sibling" else "", "why": "条件符合", "checks": ["有清单", "有备选"] if g == "normal" else [], "given": [{"input": "客户", "text": f"{me} {g} 题"}] if g == "normal" else [], "lacks": "客户" if g == "missing" else ""})
        return {"cases": rows}

    def s4_fair(self, u):
        return {"cases": [{"n": int(n), "fair": True} for n in re.findall(r'"n": (\d+)', u)]}

    s4_fault = s4_fair

    def s4_have(self, u):
        return {"cases": [{"n": int(n), "absent": ["客户"] if g == "missing" else []} for n, g in re.findall(r'"n": (\d+), "用户说": "U0\d (\w+)', u)]}

    def s4_label(self, u):
        rows = re.findall(r'"n": (\d+), "用户说": "(U0\d) (\w+)', u)
        return {"labels": [{"n": int(n), "use": "none" if g == "not" else {"U01": "U02", "U02": "U01"}[me] if g == "sibling" else me} for n, me, g in rows]}

    def s4_pick(self, u):
        """一次问很多道。逐道交给 pick 或 pick_one，方便测试只改某一道的回答。"""
        listing, asked = u.split("用户说：", 1)
        out = []
        for q in json.loads(re.search(r"\[.*\]", asked, re.S)[0]):
            one = f"{listing}用户说：\n{q['用户说']}"
            fn = self.over.get("pick")
            out.append({"n": q["n"], **((fn(self, one, 0) if fn else None) or self.pick_one(one))})
        return {"picks": out}

    def pick_one(self, u):
        say = u.split("用户说：")[1]
        slug = {"U01": "ask-first", "U02": "quote-plan"}[re.search(r"U0\d", say)[0]]
        if "this-skill" in u:
            return {"first": "none" if " not " in say else "this-skill"}
        other = {"ask-first": "quote-plan", "quote-plan": "ask-first"}[slug]
        return {"first": "none" if " not " in say else other if " sibling " in say else slug}

    def s4_perform(self, u):
        return "清单和备选都写好了"

    def s4_grade(self, u):
        return {"results": [{"n": 1, "passed": True}, {"n": 2, "passed": True}]}

    def s4_plain(self, u):
        return "随便写写"

    def s4_compare(self, u):
        return {"winner": "A" if u.index("清单和备选") < u.index("随便写写") else "B", "reason": "更完整"}

    def s5_prose(self, u):
        return {"text": "这一节讲怎么做。"}

    def s5_facts(self, u):
        return {"problems": []}

    def s5_outline(self, u):
        return {"sections": [{"n": 1, "ids": ["U01"]}]}


PLAN = {"goal": "准备报价", "name_zh": "报价助手"}


def go(store=None, **over):
    llm = Maker(**over)
    cfg = {"corpus": Corpus(CHUNKS), "requirement": NEED, "titles": {"S01": "报价手册"}, "plan": PLAN, "slug": "quote-helper", "name": "报价助手", "sources": [], "version": "0.1.0", "mode": "llm", "model": "m", "created_at": "2026-12-22"}
    ctx = Context(run_id="r", store=store or MemoryStore(), llm=llm, config=cfg, concurrency=3)
    return run(list(METHOD_STAGES), ctx), ctx, llm


def test_whole_flow_makes_a_package_that_passes_every_check(tmp_path):
    from cnskill_gen.validate import check_static

    state, ctx, _ = go()
    assert state.status == "complete", state.gaps
    files = site_files(ctx)
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    assert check_static(tmp_path, CHUNKS)[0] == []
    assert "references/capabilities/ask-first.md" in files["SKILL.md"] and "改用“准备报价”" in files["references/capabilities/ask-first.md"]
    r = report_of(ctx)
    assert r["passed"] == r["total"] == r["completed"] == 26 and r["holdout"]["total"] == 10 and r["first_try"] == {"passed": 26, "total": 26}
    assert r["compare"]["better"] == 4 and convert(ctx, [], Distilled).audit["output"]["selected"] == "single"


def test_compile_is_byte_identical_and_leaves_nothing_behind(monkeypatch, tmp_path):
    _, ctx, _ = go()
    job = s5_compile.CompileStage().jobs(ctx)[0].inputs
    book = {p.split("/")[1]: t for p, t in job["book"].items()}
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    assert compile_package(job["bundle"], job["cards"], book) == compile_package(job["bundle"], job["cards"], book)
    monkeypatch.setattr(s5_compile.subprocess, "run", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        compile_package(job["bundle"], job["cards"], book)
    assert not list(tmp_path.iterdir())
    assert compile_package({**job["bundle"], "capabilities": []}, {}, book)["errors"]


def test_unsupported_line_is_removed_but_unsupported_step_is_rewritten():
    def check(s, u, n):
        rows = s.s2_check(u)["items"]
        bad = {"B3"} if n >= 0 else set()
        return {"items": [{**r, "verdict": "unsupported", "reason": "没说"} if r["id"] in bad or r["id"] == "E1" and "改过的步骤" not in u else r for r in rows]}

    state, ctx, llm = go(s2_check=check)
    assert state.status == "complete" and llm.users("s2_fix") and all("【E】" in u for u in llm.users("s2_fix"))
    assert all(c["steps"][0]["action"] == "改过的步骤" and c["title"] in ("问清客户", "准备报价") for c in live(ctx).values())


def test_tests_survive_card_repairs_and_failures_go_to_the_right_part():
    """做题做错只改 E；题目不变。"""
    grade = lambda s, u, n: {"results": [{"n": 1, "passed": "改过" in s.skill or "U01" not in u, "reason": "没列清单"}, {"n": 2, "passed": True}]}  # noqa: E731

    class Watch(Maker):
        def complete(self, task, system, user, **k):
            if task == "s4_perform":
                self.skill = system
            return super().complete(task, system, user, **k)

    llm = Watch(s4_grade=grade)
    ctx = go()[1]
    first = {k: s["locked"] for k, s in suites(ctx).items()}
    ctx = Context(run_id="r", store=MemoryStore(), llm=llm, config=ctx.config, concurrency=1)
    state = run(list(METHOD_STAGES), ctx)
    assert state.status == "complete", state.gaps
    [fix] = llm.users("s2_fix")
    assert "【E】" in fix and "没列清单" in fix and "【A2】" not in fix
    assert suites(ctx)["U01"]["locked"] == first["U01"] and report_of(ctx)["repairs"] == [{"capability": "问清客户", "times": 1}]
    assert first_try(ctx)["passed"] < first_try(ctx)["total"]


def test_failed_holdout_becomes_regression_and_is_replaced():
    seen = {}

    def grade(s, u, n):
        q = re.search(r"U01 normal 题 \d+", u)
        bad = q and seen.setdefault("q", q[0]) and "hold" == seen.get("phase") and q[0] == seen["held"] and not llm.users("s2_fix")
        return {"results": [{"n": 1, "passed": not bad, "reason": "漏了"}, {"n": 2, "passed": True}]}

    llm = Maker(s4_grade=grade)
    ctx = Context(run_id="r", store=MemoryStore(), llm=llm, config=go()[1].config, concurrency=1)

    def note(stage, message):
        if stage == "s4_train_output" and "过关" in message and "held" not in seen:
            seen.update(phase="hold", held=next(c["prompt"] for c in suites(ctx)["U01"]["cases"] if c["group"] == "normal" and c["split"] == "hold"))

    ctx.emit = note
    state = run(list(METHOD_STAGES), ctx)
    assert state.status == "complete", state.gaps
    cases = suites(ctx)["U01"]["cases"]
    [old] = [c for c in cases if c["regression"]]
    assert old["prompt"] == seen["held"] and old["split"] == "train"
    assert [c["prompt"] for c in cases if c["group"] == "normal" and c["split"] == "hold"] != [seen["held"]]
    assert suites(ctx)["U01"]["changes"][0]["what"] == "验收题"


def test_never_passing_capability_is_removed_and_reported_as_draft():
    pick = lambda s, u, n: {"first": "ask-first"} if "U01 sibling" in u and "this-skill" not in u else None  # noqa: E731
    state, ctx, _ = go(pick=pick)
    assert state.status == "draft" and set(live(ctx)) == {"U02"}
    r = report_of(ctx)
    assert r["removed"][0]["title"] == "问清客户" and any("已移出" in g.reason for g in state.gaps if g.severity == "high")
    files = site_files(ctx)
    assert not any("ask-first" in p or "ask-first" in t for p, t in files.items()) and "问清客户" not in files["DIGEST.md"]


def test_unfair_case_is_replaced_with_a_reason_not_the_card():
    fault = lambda s, u, n: {"cases": [{"n": 1, "fair": False, "reason": "验收点没有依据"}]}  # noqa: E731
    grade = lambda s, u, n: {"results": [{"n": 1, "passed": bool(s.users("s4_fault")), "reason": "x"}, {"n": 2, "passed": True}]}  # noqa: E731
    llm = Maker(s4_grade=grade, s4_fault=fault)
    ctx = Context(run_id="r", store=MemoryStore(), llm=llm, config=go()[1].config, concurrency=1)
    state = run(list(METHOD_STAGES), ctx)
    assert state.status == "complete" and not llm.users("s2_fix")
    assert {c["reason"] for s in suites(ctx).values() for c in s["changes"]} == {"验收点没有依据"}


def test_wrong_answer_key_is_caught_before_locking():
    """裁判不看答案，自己判断；对不上的题在锁定前就换掉。"""
    def label(s, u, n):
        assert "expect" not in u and "条件符合" not in u
        rows = s.s4_label(u)["labels"]
        return {"labels": [{**r, "use": "unclear"} if n == 0 and r["n"] == 1 else r for r in rows]}

    state, ctx, _ = go(s4_label=label)
    assert state.status == "complete" and sum(len(s["rejected"]) for s in suites(ctx).values()) == 1


def test_removed_sibling_does_not_drag_others_down():
    state, ctx, _ = go(pick=lambda s, u, n: {"first": "ask-first"} if "U01 sibling" in u and "this-skill" not in u else None)
    assert set(live(ctx)) == {"U02"} and any(c["target"] == "U01" for c in suites(ctx)["U02"]["cases"])
    assert not [g for g in state.gaps if g.key == "U02"]


def test_chinese_file_name_is_asked_again_in_english():
    _, ctx, _ = go(s2_cards=lambda s, u, n: {**s.s2_cards(u), "slug": "先问客户"}, s2_slug=lambda s, u, n: {"slug": "Ask Client" if "问清" in u else "Make Quote"})
    assert {a.data["slug"] for a in ctx.store.current("r", "s2_cards").values()} == {"ask-client", "make-quote"}



def test_wrong_key_number_gets_no_second_chance():
    assert has_number("总价 1,200 元", 1200) and not has_number("总价 1210 元", 1200)
    cases = lambda s, u, n: {"cases": [{**c, "numbers": [1200]} if c["group"] == "normal" else c for c in s.s4_suite(u)["cases"]]}  # noqa: E731
    state, ctx, llm = go(s4_suite=cases)
    assert state.status == "stopped" and not llm.users("s4_fault")


def test_answering_side_never_sees_the_marking_scheme():
    _, _, llm = go()
    asked = [s + u for t, s, u in llm.log if t in ("s4_perform", "s4_pick", "s4_plain")]
    assert asked and not any("有备选" in x or "条件符合" in x or "sibling 题" in x and "expect" in x for x in asked)


def test_missing_answer_counts_as_failure():
    from cnskill_gen.llm import LLMError

    def silent(s, u, n):
        if "U01" in u:
            raise LLMError("超时")

    state, ctx, _ = go(s4_perform=silent)
    assert state.status == "draft" and set(live(ctx)) == {"U02"}
    past = ctx.store.history("r", "s4_train_output", "U01")[0].data["results"]
    assert past and all(not r["passed"] and r["missing"] for r in past)


def test_extra_facts_in_digest_fall_back_to_the_card():
    _, ctx, _ = go(s5_facts=lambda s, u, n: {"problems": ["编了一个数字"]})
    assert all(a.data["fallback"] and "第0行" in a.data["text"] for a in ctx.require("s5_prose").values())


def test_made_up_links_are_dropped():
    _, ctx, _ = go(s3_real=lambda s, u, n: {"links": [{**x, "real": False, "reason": "只是相近"} for x in s.s3_real(u)["links"]]})
    d = ctx.require("s3_graph")["links"].data
    assert not d["links"] and d["dropped"][0]["why"] == "只是相近"


def test_resume_repeats_nothing():
    store = MemoryStore()
    go(store)
    assert not go(store)[2].log


def test_english_quote_is_cut_to_the_package_limit():
    _, ctx, _ = go()
    text = "Positioning defines how your product is the best in the world at something. " * 4
    for a in ctx.store._items["r", "s15_build", "U01"]:
        a.data["steps"][0]["quote"] = text
    ctx.store._passed = {k: ctx.store._fingerprint(*k) for k in ctx.store._passed}
    quote = convert(ctx, [], Distilled).units[0].source_quote
    assert len(re.sub(r"\s", "", quote)) <= 150 and quote in text


def test_site_gets_the_trace_and_coverage():
    d = convert(go()[1], [], Distilled)
    assert [u.title for u in d.units] == ["问清客户", "准备报价"] and not d.gaps
    assert {c.status for c in d.coverage} == {"covered"} and set(d.owner) == {c.id for c in d.candidates if c.type != "case"}


@pytest.mark.parametrize("lose", [False, True])
def test_pipeline_ships_the_strict_package_and_never_passes_a_draft(tmp_path, lose):
    """走网站用的入口。丢了重要方法时，测试全过也只能标为没通过。"""
    from cnskill_gen import pipeline as p

    pick = lambda s, u, n: {"first": "ask-first"} if lose and "U01 sibling" in u and "this-skill" not in u else None  # noqa: E731
    plan = p.TaskPlan(goal="准备报价", name_zh="报价助手", slug="quote-helper", description_zh="帮人准备报价")
    llm = Maker(pick=pick)
    llm.mode, llm.model = "llm", "fake"
    out, said = tmp_path / "out", []
    job = p.JobInput(requirement=NEED, uploads=[], skip_questions=True)
    r = p._strict(job, plan, [], CHUNKS, llm=llm, cfg=p.PipelineConfig(data_dir=tmp_path / "d", engine="strict"), allocate=lambda plan: (out, "0.1.0"), emit=said.append)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert r.stats["engine"] == "strict" and r.stats["audit"]["tasks"] and r.stats["cards"] == (1 if lose else 2)
    assert r.report.passed == manifest["validation"]["passed"] == (not lose), r.report.errors
    assert [e.progress for e in said] == sorted(e.progress for e in said) or lose
    assert not lose or any("已移出成品" in w for w in r.report.warnings) and any("没有通过验证的方法" in e for e in r.report.errors)


OPTIONAL = {"s3_links": "s3_propose", "s4_compare": "s4_compare"}  # 没有关系、没做成对比都允许，但要留下记录


@pytest.mark.parametrize("task", ["s0_voices", "s0_notes", "s0_sections", "s0_tasks", "s0_rank", "s15_merge", "s15_build", "s15_v1", "s15_v2", "s15_v3", "s16_answers", "s2_cards", "s2_check", "s2_readable", "s3_links", "s3_real", "s3_entry", "s4_suite", "s4_fair", "s4_label", "s4_have", "s4_pick", "s4_grade", "s4_compare", "s5_prose", "s5_facts", "s5_outline"])
def test_garbage_in_any_step_never_ends_as_a_clean_result(task):
    state, ctx, _ = go(**{task: lambda s, u, n: {"x": 1}})
    if task in OPTIONAL:
        assert {g.stage for g in state.gaps} == {OPTIONAL[task]} and report_of(ctx)["compare"]["skipped"] == (4 if task == "s4_compare" else 0)
    else:
        assert state.status == "stopped" and state.gaps


@pytest.mark.parametrize("stage", [s.name for s in METHOD_STAGES if s.name not in ("s15_review", "s5_compile")])
def test_no_stage_can_be_skipped(stage):
    with pytest.raises(ValueError, match="顺序"):
        run([s for s in METHOD_STAGES if s.name != stage], Context(run_id="r", store=MemoryStore()))


def test_entry_repair_touches_only_the_description_and_keeps_it_short():
    pick = lambda s, u, n: {"first": "none"} if "this-skill" in u and " should " in u and not s.users("s3_about") else None  # noqa: E731
    about = lambda s, u, n: {"description": "长" * 700 if n == 0 else "帮第一次报价的人问清客户并准备方案。不用于写合同。" * 3}  # noqa: E731
    state, ctx, llm = go(pick=pick, s3_about=about)
    d = ctx.require("s3_entry")["entry"].data
    assert state.status == "complete" and len(llm.users("s3_entry")) == 1 and len(d["description"]) < 500 and len(d["principles"]) == 3
    assert "700 字" in llm.users("s3_about")[1]


def test_entry_that_never_passes_ends_as_a_draft():
    pick = lambda s, u, n: {"first": "none"} if "this-skill" in u and "U01 should" in u else None  # noqa: E731
    state, ctx, _ = go(pick=pick, s3_about=lambda s, u, n: {"description": "帮第一次报价的人问清客户并准备方案。不用于写合同。" * 3 + str(n)})
    assert state.status == "draft" and {g.stage for g in state.gaps} == {"s4_entry"} and len(live(ctx)) == 2


def test_normal_case_must_really_contain_what_the_method_needs():
    from cnskill_gen.method.s4_tests import CaseIn, incomplete

    c = {"group": "normal", "prompt": "客户是一家三店餐厅，请做报价", "checks": ["a", "b"]}
    assert not incomplete(CaseIn(**c, given=[{"input": "客户", "text": "客户是一家三店餐厅"}]), ["客户"])
    assert incomplete(CaseIn(**c, given=[{"input": "客户", "text": "客户是一家酒店"}]), ["客户"])
    assert incomplete(CaseIn(**c, given=[{"input": "客户", "text": "客户是一家三店餐厅"}]), ["客户", "预算"])
    assert incomplete(CaseIn(group="missing", prompt="x", lacks="天气"), ["客户"])


def test_reading_a_second_card_is_not_misuse():
    state, ctx, _ = go(pick=lambda s, u, n: {"first": "quote-plan", "second": "ask-first"} if "U01 sibling" in u and "this-skill" not in u else None)
    assert state.status == "complete" and set(live(ctx)) == {"U01", "U02"}


def test_missing_info_case_that_lacks_nothing_is_replaced():
    have = lambda s, u, n: {"cases": [{**c, "absent": []} for c in s.s4_have(u)["cases"]]} if n == 0 else None  # noqa: E731
    state, ctx, _ = go(s4_have=have)
    assert state.status == "complete" and sum(any("不算缺" in r for r in s["rejected"]) for s in suites(ctx).values()) == 1


def test_same_question_is_never_used_twice():
    def same(s, u, n):
        rows = s.s4_suite(u)["cases"]
        return {"cases": [rows[0], *rows]}

    _, ctx, _ = go(s4_suite=same)
    for s in suites(ctx).values():
        assert len({c["prompt"] for c in s["cases"]}) == len(s["cases"])


def test_description_gets_its_not_for_line_from_the_card():
    _, ctx, _ = go(s2_cards=lambda s, u, n: {**s.s2_cards(u), "description": "要报价时用"})
    assert all("要报价时用。不用于写合同。" in c["description"] for c in live(ctx).values())


def test_title_does_not_promise_more_than_is_left():
    from cnskill_gen.method.s15_verify import honest_title

    assert honest_title("现代定位三大原则", 1) == "现代定位原则" and honest_title("现代定位三大原则", 3) == "现代定位三大原则"
    assert honest_title("梳理10步流程", 10) == "梳理10步流程" and honest_title("统一术语", 2) == "统一术语"


def test_long_description_keeps_its_first_and_not_for_sentences():
    from cnskill_gen.method.s2_cards import shorten

    got = shorten("要报价时用。" + "关键词很多。" * 60 + "不用于写合同。")
    assert len(got) <= 300 and got.startswith("要报价时用。") and got.endswith("不用于写合同。") and shorten("短。") == "短。"


def picks(llm):
    return [json.loads(re.search(r"\[.*\]", u.split("用户说：", 1)[1], re.S)[0]) for u in llm.users("s4_pick")]


def test_choice_questions_are_asked_together():
    """选择题最费钱：每问一次都要重发全部能力清单，所以合并着问。"""
    _, _, llm = go()
    asked = picks(llm)
    assert len(asked) <= 5 and sum(map(len, asked)) >= 20 and max(map(len, asked)) <= 12
    assert all(set(q) == {"n", "用户说"} for batch in asked for q in batch)


def test_skipped_choice_is_asked_again_and_only_that_one():
    def drop(s, u, n):
        got = s.s4_pick(u)["picks"]
        return {"picks": got[1:]} if n == 0 else {"picks": got}

    state, _, llm = go(s4_pick=drop)
    assert state.status == "complete" and [len(b) for b in picks(llm)][1] == 1


def test_removing_a_capability_does_not_retest_the_others():
    pick = lambda s, u, n: {"first": "ask-first"} if "U01 sibling" in u and "this-skill" not in u else None  # noqa: E731
    _, ctx, llm = go(pick=pick)
    assert set(live(ctx)) == {"U02"}
    entry = lambda u: "this-skill" in u  # noqa: E731
    counts = {}
    for u, batch in zip(llm.users("s4_pick"), picks(llm)):
        for q in batch:
            if not entry(u) and q["用户说"].startswith("U02"):
                counts[q["用户说"]] = counts.get(q["用户说"], 0) + 1
    changed = len({u.split("用户说：")[0] for u in llm.users("s4_pick") if not entry(u) and "ask-first" in u})
    assert counts and max(counts.values()) <= changed


def test_new_description_retests_everything_it_could_affect():
    bad = lambda s, u, n: {"first": "none"} if "U01 should" in u and "this-skill" not in u and not s.users("s2_fix") else None  # noqa: E731
    state, ctx, llm = go(pick=bad)
    assert state.status == "complete" and llm.users("s2_fix")
    after = [q["用户说"] for u, b in zip(llm.users("s4_pick"), picks(llm)) if "改过了" in u.split("用户说：")[0] and "this-skill" not in u for q in b]
    assert any(x.startswith("U02") for x in after) and any(x.startswith("U01") for x in after)


@pytest.mark.parametrize(("text", "value"), [("从四成提到八成", 8), ("员工两百人以下", 200), ("五百万到两千万", 5_000_000), ("约 1.5 万元", 15000), ("一共十二家", 12), ("三千零五十元", 3050), ("200万", 2_000_000)])
def test_numbers_written_in_chinese_count(text, value):
    assert has_number(text, value)


def test_chinese_numbers_are_not_matched_loosely():
    assert not has_number("员工两百人", 300) and not has_number("总价一千二百一十元", 1200) and not has_number("没有数字", 4)


def test_number_the_user_already_gave_is_not_a_calculation():
    """题目里写着的数，照抄一遍不算计算，答案没重复它不能判算错。"""
    cases = lambda s, u, n: {"cases": [{**c, "prompt": c["prompt"] + "，从四成提到八成", "numbers": [4, 8]} if c["group"] == "normal" else c for c in s.s4_suite(u)["cases"]]}  # noqa: E731
    state, ctx, _ = go(s4_suite=cases)
    assert state.status == "complete" and all(not c["numbers"] for s in suites(ctx).values() for c in s["cases"])
