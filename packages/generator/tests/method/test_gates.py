"""每条规则：好样本放行，坏样本拦下。"""
import copy

import pytest
from pydantic import ValidationError

from cnskill_gen.engine.gates import s0, s1, s15, s16
from cnskill_gen.engine.store import digest
from cnskill_gen.models import Chunk

from .samples_make import MAKE

CHUNKS = [Chunk(id=f"S01-c00{i}", source_id="S01", section="一", text=t) for i, t in enumerate(["先问客户现在怎么解决这个问题，再写报价单。", "有一次我们直接报价，客户当场拒绝。", "总额等于数量乘以单价。"], 1)]
BY = {c.id: c for c in CHUNKS}
KNOWN, TASKS = set(BY), {"task-01"}
REF = {"chunk_ids": ["S01-c001"]}


def structure(**k):
    return {"thesis": "先了解客户再报价。", "skeleton": [{"point": "p", "relation": "递进", **REF}] * 3, "short_reason": "", **k}


def interpret(**k):
    return {"terms": [{"term": "报价", "definition": "写给客户的价格", **REF}], "claims": [{"claim": "c", "evidence": "案例", **REF}] * 5, "argument": "先问后报", "short_reason": "", **k}


def tasks(**k):
    row = {"id": "task-01", "task": "写报价单", "deliverable": "报价单", "importance": "high", "rationale": "主线", **REF, **k}
    return {"tasks": [row], "section_map": {"S01#01": ["task-01"]}}


CRIT = {"text": "待核查", "status": "unverified", "basis": ""}


def cand(**k):
    return {"id": "f-01-01", "title": "报价", "type": "procedure", "chunk_id": "S01-c001", "source_chapter": "S01", "source_quote": "先问客户现在怎么解决这个问题", "summary": "先问再报", "tags": ["报价"], "task_ids": ["task-01"], "steps": ["问"], "missing_conditions": [], **k}


def batch(kind="framework", c=None, **k):
    rows = [c or cand()]
    return {"b": {"kind": kind, "read": list(BY), "hits": [], "offered": len(rows), "candidates": rows, "rejected": [], **k}}


CASE = cand(type="case", experience="亲历", outcome="被拒绝", bound_to=["报价"])
COUNTER = cand(type="counter-example", failure_mode="直接报价", mechanism="没了解需求", bound_to=["报价"])
CALC = cand(type="calculation", steps=[], inputs="数量、单价", formula="数量×单价", units="元", output="总额")

UNIT = {"id": "U01", "title": "写报价单", "summary": "s", "outputs": ["报价单"], "conditions": [], "steps": [{"id": "s1", "text": "先问", "chunk_id": "S01-c001", "quote": "先问客户"}], "judgement": [], "not_executable": "", "task_ids": ["task-01"]}


def check(v1=None, v2=None, v3=None):
    base = {"input": "我要报价", "checks": ["问了", "写了"], "attempt": "已写", "results": [{"n": 1, "passed": True}, {"n": 2, "passed": True}], "missing_from_source": []}
    base["locked"] = digest([base["input"], base["checks"]])
    return {"v1": {"judged": ["s1"], "removed": [], "unsupported": [], "conflicts": [], "missing": [], **(v1 or {})}, "v2": {**base, **(v2 or {})}, "v3": {"benefit": "fewer_omissions", "detail": "不会漏问", **(v3 or {})}}


OK = {"U01": {"decision": "verified", "reason": "好"}}
MERGE = {"units": [{"id": "U01", "candidate_ids": ["a"]}, {"id": "U02", "candidate_ids": ["b"]}], "dropped": [], "pairs": []}
SAME = {"a": "U01", "b": "U02", "same_input": True, "same_steps": True, "same_output": True}
YES = {k: {"passed": True, "reason": "是"} for k in s16.CRITERIA}


def no(*keys):
    return {**YES, **{k: {"passed": False, "reason": "否"} for k in keys}}


def item(fn, kind, c):
    return fn(batch(kind, c), BY, TASKS)


# 规则 →（好样本，一份或多份坏样本）
SAMPLES = {
    **MAKE,
    "S0-01": (lambda: s0.S0_01(structure()), [lambda: s0.S0_01(structure(thesis="")), lambda: s0.S0_01(structure(thesis="第一句。第二句。"))]),
    "S0-02": (lambda: s0.S0_02(structure(), KNOWN), [lambda: s0.S0_02(structure(skeleton=structure()["skeleton"][:2]), KNOWN), lambda: s0.S0_02(structure(skeleton=structure()["skeleton"] * 3), KNOWN), lambda: s0.S0_02(structure(skeleton=[{"point": "p", "relation": "", **REF}] * 3), KNOWN)]),
    "S0-03": (lambda: s0.S0_03(interpret(), KNOWN), [lambda: s0.S0_03(interpret(claims=interpret()["claims"][:2]), KNOWN), lambda: s0.S0_03(interpret(claims=[{"claim": "c", "chunk_ids": ["S99-c001"]}] * 5), KNOWN)]),
    "S0-04": (lambda: s0.S0_04(interpret(), KNOWN), [lambda: s0.S0_04(interpret(terms=[{"term": "报价", "definition": "", **REF}]), KNOWN)]),
    "S0-05": (lambda: s0.S0_05(interpret()), [lambda: s0.S0_05(interpret(argument="")), lambda: s0.S0_05(interpret(claims=[{"claim": "c", "evidence": "", **REF}]))]),
    "S0-06": (lambda: s0.S0_06(dict.fromkeys(s0.CRITIQUE, CRIT)), [lambda: s0.S0_06({**dict.fromkeys(s0.CRITIQUE, CRIT), "era": {**CRIT, "text": ""}}), lambda: s0.S0_06({**dict.fromkeys(s0.CRITIQUE, CRIT), "era": {"text": "过时", "status": "found", "basis": ""}})]),
    "S0-07": (lambda: s0.S0_07(tasks(), KNOWN), [lambda: s0.S0_07(tasks(deliverable=""), KNOWN), lambda: s0.S0_07(tasks(chunk_ids=["S99-c001"]), KNOWN), lambda: s0.S0_07({"tasks": []}, KNOWN)]),
    "S0-09": (lambda: s0.S0_09(tasks(), {"S01#01"}), [lambda: s0.S0_09(tasks(), {"S01#01", "S01#02"}), lambda: s0.S0_09({**tasks(), "section_map": {"S01#01": ["task-99"]}}, {"S01#01"})]),
    "S0-10": (lambda: s0.S0_10({"tasks": {"problems": []}}), [lambda: s0.S0_10({"tasks": {"problems": ["漏了复查"]}})]),
    "S1-01": (lambda: s1.S1_01({**batch(), **{"p": batch("principle")["b"]}}, list(BY)), [lambda: s1.S1_01({**batch(read=["S01-c001"]), **{"p": batch("principle")["b"]}}, list(BY)), lambda: s1.S1_01(batch(), list(BY))]),
    "S1-02": (lambda: s1.S1_02(batch("case", CASE, hits=["S01-c002"]), CHUNKS), [lambda: s1.S1_02(batch("case", CASE, hits=["S01-c002"], read=["S01-c002"]), CHUNKS)]),
    "S1-04": (lambda: item(s1.S1_04, "framework", cand()), [lambda: item(s1.S1_04, "framework", cand(tags=[])), lambda: item(s1.S1_04, "framework", cand(task_ids=["task-99"])), lambda: item(s1.S1_04, "framework", cand(task_ids=[])), lambda: item(s1.S1_04, "framework", cand(type="term"))]),
    "S1-05": (lambda: item(s1.S1_05, "framework", cand()), [lambda: item(s1.S1_05, "framework", cand(source_quote="先问客户预算有多少再报价")), lambda: item(s1.S1_05, "framework", cand(chunk_id="S01-c002"))]),
    "S1-06": (lambda: s1.S1_06({"t"}, set(), {"t": {"candidates": [], "read_all": True}}), [lambda: s1.S1_06({"t"}, set(), {}), lambda: s1.S1_06({"t"}, set(), {"t": {"candidates": [], "read_all": False}})]),
    "S1-07": (lambda: s1.S1_07(batch()), [lambda: s1.S1_07(batch(offered=3)), lambda: s1.S1_07(batch(offered=2, rejected=[{"id": "x", "reason": ""}]))]),
    "S1-08": (lambda: item(s1.S1_08, "framework", cand(steps=[], missing_conditions=["第二步"])), [lambda: item(s1.S1_08, "framework", cand(steps=[]))]),
    "S1-09": (lambda: item(s1.S1_09, "principle", CALC), [lambda: item(s1.S1_09, "principle", {**CALC, "units": ""})]),
    "S1-10": (lambda: item(s1.S1_10, "case", CASE), [lambda: item(s1.S1_10, "case", {**CASE, "bound_to": []}), lambda: item(s1.S1_10, "case", {**CASE, "experience": "听说"})]),
    "S1-11": (lambda: item(s1.S1_11, "case", {**CASE, "outcome": "未说明"}), [lambda: item(s1.S1_11, "case", {**CASE, "outcome": ""})]),
    "S1-12": (lambda: item(s1.S1_12, "counter_example", COUNTER), [lambda: item(s1.S1_12, "counter_example", {**COUNTER, "mechanism": ""})]),
    "S15-01": (lambda: s15.S15_01(MERGE, ["a", "b"]), [lambda: s15.S15_01(MERGE, ["a", "b", "c"]), lambda: s15.S15_01({**MERGE, "pairs": [SAME]}, ["a", "b"]), lambda: s15.S15_01({**MERGE, "dropped": [{"id": "a", "reason": "重复"}]}, ["a", "b"])]),
    "S15-02": (lambda: s15.S15_02({"U01": check()}, {"U01": UNIT}), [lambda: s15.S15_02({"U01": check({"judged": []})}, {"U01": UNIT}), lambda: s15.S15_02({"U01": check({"unsupported": ["多写了折扣"]})}, {"U01": UNIT})]),
    "S15-03": (lambda: s15.S15_03({"U01": check()}, OK), [lambda: s15.S15_03({"U01": check({"conflicts": ["两处说法相反"]})}, OK)]),
    "S15-04": (lambda: s15.S15_04({"U01": check()}), [lambda: s15.S15_04({"U01": check(v2={"checks": ["放宽了", "写了"]})}), lambda: s15.S15_04({"U01": check(v2={"results": [{"n": 1, "passed": True}]})})]),
    "S15-05": (lambda: s15.S15_05({"U01": check()}, OK), [lambda: s15.S15_05({"U01": check(v2={"missing_from_source": ["折扣公式"]})}, OK)]),
    "S15-06": (lambda: s15.S15_06({"U01": check()}, OK), [lambda: s15.S15_06({"U01": check(v3={"detail": ""})}, OK), lambda: s15.S15_06({"U01": check(v3={"benefit": "none"})}, OK)]),
    "S15-07": (lambda: s15.S15_07({"U01": UNIT}, {"U01": check()}, OK), [lambda: s15.S15_07({"U01": UNIT}, {"U01": check(v2={"results": [{"n": 1, "passed": False}, {"n": 2, "passed": True}]})}, OK), lambda: s15.S15_07({}, {}, OK)]),
    "S15-08": (lambda: s15.S15_08({"candidates": {"a": {"to": "U01", "reason": "r"}}}, ["a"]), [lambda: s15.S15_08({"candidates": {}}, ["a"]), lambda: s15.S15_08({"candidates": {"a": {"to": "rejected", "reason": ""}}}, ["a"])]),
    "S15-09": (lambda: s15.S15_09({"tasks": {"task-01": {"status": "verified", "reason": "r"}}}, tasks()["tasks"]), [lambda: s15.S15_09({"tasks": {}}, tasks()["tasks"]), lambda: s15.S15_09({"tasks": {"task-01": {"status": "needs_review", "reason": "缺公式"}}}, tasks()["tasks"])]),
    "S15-10": (lambda: s15.S15_10(OK), [lambda: s15.S15_10({"U01": {"decision": "reference"}})]),
    "S15-12": (lambda: s15.S15_12(OK, {"U01": UNIT}, {"U01": check()}, {"S02"}), [lambda: s15.S15_12(OK, {"U01": UNIT}, {"U01": check()}, {"S01"})]),
    "S15-11": (lambda: s15.S15_11({"U01": {"agree": True, "reason": ""}}), [lambda: s15.S15_11({"U01": {"agree": False, "reason": "原文有步骤"}})]),
    "S16-01": (lambda: s16.S16_01({"U01": YES}), [lambda: s16.S16_01({"U01": {**YES, "reuse": {"passed": True, "reason": ""}}}), lambda: s16.S16_01({"U01": {k: v for k, v in YES.items() if k != "reuse"}})]),
    "S16-02": (lambda: s16.S16_02({str(i): {"destination": "promoted"} for i in range(7)}), [lambda: s16.S16_02({str(i): {"destination": "promoted"} for i in range(8)})]),
    "S16-03": (lambda: s16.S16_03({"U01": {"destination": "router"}}, {"U01": YES}, ["U01"]), [lambda: s16.S16_03({}, {}, ["U01"]), lambda: s16.S16_03({"U01": {"destination": "promoted"}}, {"U01": no("intent")}, ["U01"]), lambda: s16.S16_03({"U09": {"destination": "router"}}, {}, [])]),
}
VIEWS = {"S0-08": lambda: s0.S0_08(notes="n", requirement="帮我写报价"), "S1-03": lambda: s1.S1_03(overview={}, chunks="c", other_candidates=[])}


@pytest.mark.parametrize("rule", SAMPLES)
def test_good_passes_and_bad_is_stopped(rule):
    good, bads = SAMPLES[rule]
    assert good().passed, good().violations
    for bad in bads:
        r = bad()
        assert not r.passed and r.rule_id == rule and all(v.reason for v in r.violations)


@pytest.mark.parametrize("rule", VIEWS)
def test_hidden_information_cannot_be_passed(rule):
    with pytest.raises(ValidationError):
        VIEWS[rule]()


def test_short_source_may_explain_fewer_points():
    few = structure(skeleton=structure()["skeleton"][:2], short_reason="资料只有三千字")
    assert s0.S0_02(few, KNOWN).passed


@pytest.mark.parametrize("unit,c,want", [
    (UNIT, check(), "verified"),
    (UNIT, check({"unsupported": ["编的"]}), "rejected"),
    ({**UNIT, "steps": []}, check({"judged": []}), "rejected"),
    ({**UNIT, "steps": [], "not_executable": "只有口号"}, check({"judged": []}), "reference"),
    (UNIT, check({"conflicts": ["相反"]}), "needs_review"),
    (UNIT, check({"missing": ["系数"]}), "needs_review"),
    ({**UNIT, "steps": [], "not_executable": "没讲过", "in_source": False}, check({"judged": []}), "rejected"),
    (UNIT, check(v2={"missing_from_source": ["缺系数"]}), "needs_review"),
    (UNIT, check(v2={"results": [{"n": 1, "passed": True}, {"n": 2, "passed": False}]}), "reference"),
    (UNIT, check(v3={"benefit": "none", "detail": ""}), "reference"),
])
def test_decide_table(unit, c, want):
    assert s15.decide(copy.deepcopy(unit), c)[0] == want


@pytest.mark.parametrize("failed,want", [((), "promoted"), (("intent",), "router"), (("contract",), "router"), (("standalone",), "router"), (("reuse",), "promoted"), (("testable",), "promoted"), (("reuse", "testable"), "router")])
def test_promotion_rule(failed, want):
    assert s16.settle({"U01": no(*failed)}, ["U01"])["U01"]["destination"] == want


def test_over_budget_goes_back_to_entry_not_deleted():
    ids = [f"U{i:02d}" for i in range(1, 10)]
    d = s16.settle(dict.fromkeys(ids, YES), ids)
    assert [d[i]["destination"] for i in ids] == ["promoted"] * 7 + ["router"] * 2 and "已满" in d["U09"]["reason"]
