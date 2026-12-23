"""阶段 2–5 每条规则的好样本和坏样本。"""
import copy

from cnskill_gen.engine.gates import s2, s3, s4, s5
from cnskill_gen.engine.store import digest
from cnskill_gen.method.base import Corpus
from cnskill_gen.models import Chunk

CORPUS = Corpus([Chunk(id="S01-c001", source_id="S01", section="一", text="先问客户现在怎么解决这个问题。Ask first, always ask."), Chunk(id="S01-c002", source_id="S01", section="二", text="长" * 200)])
CARD = {
    "slug": "ask-first", "title": "先问", "one_liner": "先问再报", "intents": ["问清客户"],
    "r": [{"quote": "先问客户现在怎么解决这个问题。", "zh": "", "chunk_id": "S01-c001", "source": "S01 · 一"}], "r_more": [],
    "i": ["一", "二", "三", "四", "五"], "case_note": "",
    "a1": [{"kind": "原书案例", "id": "c-1", "situation": "s", "action": "a", "outcome": "未说明"}],
    "triggers": [{"scene": "要报价", "says": "怎么报"}] * 3, "keywords_zh": ["报价"], "keywords_en": ["quote"], "description": "要报价时用。不用于写合同。",
    "inputs": [{"name": "客户", "required": True, "ask": "客户是谁？"}], "steps": [{"action": "问", "done_when": "有回答"}], "branches": ["如果没有客户就先问"], "outputs": ["清单"],
    "boundaries": [{"kind": "not_for", "text": "写合同", "basis": ""}, {"kind": "warning", "text": "直接报价", "basis": "x-1"}, {"kind": "blind_spot", "text": "只讲企业客户", "basis": "L1"}],
}
KNOWN = {"U01": {"warning": {"x-1"}, "blind_spot": {"L1"}, "confusable": set()}}
CHECK = {"asked": ["I1"], "judged": ["I1"], "removed": [], "unsupported": [], "readable": True, "unclear": ""}
DRILL = {"kind": "合成演练", "id": "", "situation": "s", "action": "a", "outcome": "o"}


def card(**k):
    return {"U01": {**copy.deepcopy(CARD), **k}}


def checked(**k):
    return {"U01": {**CHECK, **k}}


def quote(**k):
    return card(r=[{**CARD["r"][0], **k}])


LINK = {"id": "U01>U02:contrasts", "source": "U01", "target": "U02", "kind": "contrasts", "reason": "二选一"}
DEP = lambda a, b: {"id": f"{a}>{b}", "source": a, "target": b, "kind": "depends", "reason": "要先有结果"}  # noqa: E731
DIFF = {"U01": {"differs": [{"to": "U02", "text": "改用"}]}, "U02": {"differs": [{"to": "U01", "text": "改用"}]}}
ENTRY = {"description": "帮用户准备报价：先问清客户现在怎么解决问题，再写出备选方案，适合第一次报价的人。不用于写合同。", "principles": [{"text": "先问", "from": ["U01"]}] * 3, "out_of_scope": ["写合同"], "stop_conditions": ["没有客户"]}
FILES = {"references/overview.md": "**口号**", "references/glossary.md": "- 报价"}


def case(i, group, **k):
    return {"id": f"{group}-{i:02d}", "group": group, "prompt": f"{group} 的第 {i} 道题", "target": "", "split": "train", "regression": False, **k}


def suite(cases=None, **k):
    rows = cases if cases is not None else [*(case(i, "should") for i in (1, 2, 3)), case(4, "not"), case(5, "sibling", target="U02"), case(6, "edge"), case(7, "normal"), case(8, "missing", split="hold")]
    return {"U01": {"cases": rows, "locked": digest(rows), "changes": [], **k}}


def ran(group="normal", passed=True, **k):
    return {"U01": {"suite": suite()["U01"]["locked"], "results": [{"id": f"{group}-01", "group": group, "prompt": "题", "split": "train", "passed": passed, "why": "没做到", "attempt": "做了", **k}]}}


def without(group):
    return suite([c for c in suite()["U01"]["cases"] if c["group"] != group])


ALL = [{"key": "U01", "id": c["id"], "passed": True} for c in suite()["U01"]["cases"]]
FULL = {"planned": 8, "completed": 8, "passed": 8}
PAIR = {"U01": {"items": [{"id": "n", "votes": ["A", "B"], "plain": "答", "outcome": "better"}]}}
PATH = "references/capabilities/ask-first.md"
OUT = {"bundle_hash": "h", "single_from": "h", "pack_from": "h", "single": {"SKILL.md": f"| 问 | {PATH} |", PATH: "卡"}, "pack": {"r/SKILL.md": f"| 问 | {PATH} |", f"r/{PATH}": "卡"}, "errors": [], "checked": True}
DIGEST = {"sections": [{"title": "一", "ids": ["U01"]}], "text": "# 长文\n\n## 容易踩的坑\n\n- 直接报价\n\n## 作者的局限\n\n- 只讲企业客户\n"}
CHOICE = {"decision_policy": "single-first-v1", "requested": "auto", "selected": "single", "reasons": ["默认"]}

MAKE = {
    "S2-01": (lambda: s2.S2_01(card()), [lambda: s2.S2_01(card(boundaries=[])), lambda: s2.S2_01(card(a1=[]))]),
    "S2-02": (lambda: s2.S2_02(card(), CORPUS), [lambda: s2.S2_02(quote(quote="先问一问客户"), CORPUS), lambda: s2.S2_02(quote(quote="长" * 200, chunk_id="S01-c002"), CORPUS), lambda: s2.S2_02(quote(quote="Ask first, always ask."), CORPUS), lambda: s2.S2_02(quote(source=""), CORPUS)]),
    "S2-03": (lambda: s2.S2_03(card(), checked()), [lambda: s2.S2_03(card(i=["一"]), {}), lambda: s2.S2_03(card(), checked(readable=False, unclear="术语没解释"))]),
    "S2-04": (lambda: s2.S2_04(card(), {"U01": {"c-1"}}), [lambda: s2.S2_04(card(), {"U01": set()}), lambda: s2.S2_04(card(a1=[DRILL]), {"U01": set()}), lambda: s2.S2_04(card(a1=[{**DRILL, "id": "c-1"}], case_note=s2.NO_CASE), {"U01": {"c-1"}})]),
    "S2-05": (lambda: s2.S2_05(card()), [lambda: s2.S2_05(card(triggers=CARD["triggers"][:2])), lambda: s2.S2_05(card(keywords_en=[]))]),
    "S2-06": (lambda: s2.S2_06(card()), [lambda: s2.S2_06(card(steps=[{"action": "问", "done_when": ""}]))]),
    "S2-07": (lambda: s2.S2_07(card()), [lambda: s2.S2_07(card(inputs=[{"name": "客户", "required": True, "ask": ""}])), lambda: s2.S2_07(card(branches=[])), lambda: s2.S2_07(card(outputs=[]))]),
    "S2-08": (lambda: s2.S2_08(card(), KNOWN), [lambda: s2.S2_08(card(boundaries=CARD["boundaries"][:1]), KNOWN), lambda: s2.S2_08(card(), {"U01": {**KNOWN["U01"], "warning": {"x-9"}}}), lambda: s2.S2_08(card(), {"U01": {**KNOWN["U01"], "confusable": {"U02"}}})]),
    "S2-09": (lambda: s2.S2_09(card()), [lambda: s2.S2_09(card(description="长" * 301 + "不用于")), lambda: s2.S2_09(card(description="要报价时用"))]),
    "S2-10": (lambda: s2.S2_10(card(), checked()), [lambda: s2.S2_10(card(), checked(unsupported=[{"part": "E", "text": "打八折", "reason": "没说"}])), lambda: s2.S2_10(card(), checked(judged=[])), lambda: s2.S2_10(card(), {})]),
    "S3-01": (lambda: s3.S3_01([LINK, DEP("U01", "U02")], ["U01", "U02"]), [lambda: s3.S3_01([LINK], ["U01"]), lambda: s3.S3_01([{**LINK, "reason": ""}], ["U01", "U02"]), lambda: s3.S3_01([DEP("U01", "U02"), DEP("U02", "U01")], ["U01", "U02"])]),
    "S3-02": (lambda: s3.S3_02([], {}), [lambda: s3.S3_02([LINK], {LINK["id"]: False}), lambda: s3.S3_02([LINK], {})]),
    "S3-03": (lambda: s3.S3_03([LINK], DIFF), [lambda: s3.S3_03([LINK], {**DIFF, "U02": {"differs": []}})]),
    "S3-04": (lambda: s3.S3_04(FILES, {"U03": {"title": "口号", "file": "references/overview.md"}}), [lambda: s3.S3_04(FILES, {"U03": {"title": "愿景", "file": "references/overview.md"}}), lambda: s3.S3_04({}, {})]),
    "S3-05": (lambda: s3.S3_05(ENTRY, ["U01"]), [lambda: s3.S3_05({**ENTRY, "stop_conditions": []}, ["U01"]), lambda: s3.S3_05(ENTRY, ["U02"]), lambda: s3.S3_05({**ENTRY, "principles": []}, ["U01"])]),
    "S4-01": (lambda: s4.S4_01(suite()), [lambda: s4.S4_01(without("edge")), lambda: s4.S4_01(without("sibling")), lambda: s4.S4_01(suite([case(1, "should")]))]),
    "S4-02": (lambda: s4.S4_02(suite(), ["U01", "U02"]), [lambda: s4.S4_02(without("sibling"), ["U01", "U02"])]),
    "S4-03": (lambda: s4.S4_03(suite(), ran()), [lambda: s4.S4_03(without("missing")), lambda: s4.S4_03(suite(), ran(attempt=""))]),
    "S4-04": (lambda: s4.S4_04(suite(), ran()), [lambda: s4.S4_04(suite(locked="旧的")), lambda: s4.S4_04(suite(changes=[{"id": "x", "reason": ""}])), lambda: s4.S4_04(without("edge"), ran())]),
    "S4-05": (lambda: s4.S4_05(ran("not")), [lambda: s4.S4_05(ran("not", False)), lambda: s4.S4_05(ran("sibling", False))]),
    "S4-06": (lambda: s4.S4_06(FULL, suite(), ALL), [lambda: s4.S4_06({**FULL, "planned": 7}, suite(), ALL[:7]), lambda: s4.S4_06(FULL, suite(), [*ALL[:7], {**ALL[7], "passed": False}]), lambda: s4.S4_06(FULL, suite(), [{**ALL[0], "wrong_number": [12]}, *ALL[1:]])]),
    "S4-07": (lambda: s4.S4_07(suite(), {"U01": ["【E】用户说：“should 的第 1 道题”"]}), [lambda: s4.S4_07(suite(), {"U01": ["【B】用户说：“missing 的第 8 道题”"]})]),
    "S4-08": (lambda: s4.S4_08(PAIR, "更好"), [lambda: s4.S4_08({"U01": {"items": [{**PAIR["U01"]["items"][0], "votes": ["A"]}]}}), lambda: s4.S4_08({"U01": {"items": [{**PAIR["U01"]["items"][0], "outcome": "same"}]}}, "明显提升")]),
    "S4-09": (lambda: s4.S4_09(ran()), [lambda: s4.S4_09(ran("normal", False)), lambda: s4.S4_09(ran("missing", False))]),
    "S4-10": (lambda: s4.S4_10({"results": [{"prompt": "x", "expect": True, "passed": True}]}), [lambda: s4.S4_10({"results": [{"prompt": "x", "expect": False, "passed": False}]})]),
    "S5-01": (lambda: s5.S5_01(OUT), [lambda: s5.S5_01({**OUT, "pack_from": "别的"}), lambda: s5.S5_01({**OUT, "pack": {f"r/{PATH}": "改过的卡"}})]),
    "S5-02": (lambda: s5.S5_02(OUT), [lambda: s5.S5_02({**OUT, "errors": ["断链"]}), lambda: s5.S5_02({**OUT, "checked": False})]),
    "S5-03": (lambda: s5.S5_03(DIGEST, ["U01"]), [lambda: s5.S5_03(DIGEST, []), lambda: s5.S5_03(DIGEST, ["U01", "U02"]), lambda: s5.S5_03({**DIGEST, "text": "# 长文\n\n## 容易踩的坑\n\n- 直接报价\n"}, ["U01"])]),
    "S5-04": (lambda: s5.S5_04(OUT, {"U01": "ask-first"}), [lambda: s5.S5_04(OUT, {"U02": "lost"}), lambda: s5.S5_04({**OUT, "single": {PATH: "卡", "SKILL.md": ""}}, {"U01": "ask-first"})]),
    "S5-05": (lambda: s5.S5_05(CHOICE), [lambda: s5.S5_05({**CHOICE, "reasons": []}), lambda: s5.S5_05({})]),
}
