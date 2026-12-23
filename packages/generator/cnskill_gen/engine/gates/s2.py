"""阶段 2 的关卡：能力卡六段。每个函数收一批卡片，坏的那张单独退回。"""
from __future__ import annotations

import re
from typing import Iterable

from ...distill import quote_too_long
from ..store import GateResult
from . import blank, result

NO_CASE = "资料没有提供案例"
KINDS = {"not_for": "不适用场景", "warning": "作者警告", "blind_spot": "作者盲点", "confusable": "易混方法"}
HAN = re.compile(r"[\u4e00-\u9fff]")
NOT_USE = re.compile(r"不(要|能|可|适)?(用于|适用|适合|处理|负责|用)")


def S2_01(cards: dict[str, dict]) -> GateResult:
    need = {"r": "R 原文", "i": "I 解释", "a1": "A1 案例", "triggers": "A2 触发", "steps": "E 执行", "boundaries": "B 边界"}
    return result("S2-01", [(k, f"缺少{name}") for k, c in cards.items() for f, name in need.items() if not c.get(f)])


def S2_02(cards: dict[str, dict], corpus) -> GateResult:
    """corpus 提供 locate（引文在不在原文里）。"""
    out = []
    for k, c in cards.items():
        for q in c["r"]:
            if quote_too_long(q["quote"]):
                out.append((k, "原文引用太长"))
            if corpus.locate(q["quote"].rstrip("…"), [q["chunk_id"]]) != q["chunk_id"] or blank(q["source"]):
                out.append((k, "原文引用对不上，或没有出处"))
            if not HAN.search(q["quote"]) and not HAN.search(q.get("zh") or ""):
                out.append((k, "【R】外文原文缺中文翻译 quote_zh"))
    return result("S2-02", out)


def S2_03(cards: dict[str, dict], checks: dict[str, dict]) -> GateResult:
    out = [(k, f"【I】解释写了 {len(c['i'])} 行，要 5–15 行") for k, c in cards.items() if not 5 <= len(c["i"]) <= 15]
    out += [(k, f"【I】没读过原书的人看不懂：{v['unclear']}", ("s2_cards", k)) for k, v in checks.items() if not v["readable"]]
    return result("S2-03", out)


def S2_04(cards: dict[str, dict], cases: dict[str, set[str]]) -> GateResult:
    """cases：每张卡可用的案例编号。"""
    out = []
    for k, c in cards.items():
        real = [a for a in c["a1"] if a["kind"] != "合成演练"]
        out += [(k, f"【A1】案例 {a['id']} 不存在") for a in real if a["id"] not in cases[k]]
        if not real and c["case_note"] != NO_CASE:
            out.append((k, "【A1】资料没有案例，要如实写明"))
        if any(a["kind"] == "合成演练" and a.get("id") for a in c["a1"]):
            out.append((k, "【A1】合成演练不能挂书里的案例编号"))
        out += [(k, "【A1】案例要写清情境、做法和结果") for a in c["a1"] if any(blank(a[f]) for f in ("situation", "action", "outcome"))]
    return result("S2-04", out)


def S2_05(cards: dict[str, dict]) -> GateResult:
    out = []
    for k, c in cards.items():
        if not 3 <= len(c["triggers"]) <= 5 or any(blank(t["scene"]) or blank(t["says"]) for t in c["triggers"]):
            out.append((k, "【A2】要 3–5 个场景，每个都写用户会怎么说"))
        if not c["keywords_zh"] or not c["keywords_en"]:
            out.append((k, "【A2】缺中文或英文关键词"))
    return result("S2-05", out)


def S2_06(cards: dict[str, dict]) -> GateResult:
    return result("S2-06", [(k, f"【E】第 {n} 步缺动作或完成标准") for k, c in cards.items() for n, s in enumerate(c["steps"], 1) if blank(s["action"]) or blank(s["done_when"])])


def S2_07(cards: dict[str, dict]) -> GateResult:
    out = []
    for k, c in cards.items():
        if not c["inputs"] or any(blank(i["name"]) or blank(i["ask"]) for i in c["inputs"]):
            out.append((k, "【E】每项输入都要写缺了先问什么"))
        if not c["outputs"]:
            out.append((k, "【E】没有写交付格式"))
        if not c["branches"]:
            out.append((k, "【E】没有写分支：至少写明信息不够时怎么办"))
    return result("S2-07", out)


def S2_08(cards: dict[str, dict], known: dict[str, dict[str, set[str]]]) -> GateResult:
    """known：每张卡能引用的依据，warning 是反例，blind_spot 是作者局限，confusable 是相邻方法。"""
    out = []
    for k, c in cards.items():
        have = {b["kind"] for b in c["boundaries"]}
        want = {"not_for"} | {x for x in KINDS if known[k].get(x)}
        out += [(k, f"【B】缺少{KINDS[x]}") for x in KINDS if x in want - have]
        out += [(k, f"【B】{KINDS[b['kind']]}的依据 {b['basis'] or '（空）'} 不存在") for b in c["boundaries"] if b["kind"] != "not_for" and b["basis"] not in known[k].get(b["kind"], set())]
    return result("S2-08", out)


def S2_09(cards: dict[str, dict]) -> GateResult:
    out = []
    for k, c in cards.items():
        d = c["description"]
        if len(d) > 300:
            out.append((k, f"【A2】description 有 {len(d)} 字，超过 300 字"))
        if blank(d) or not NOT_USE.search(d):
            out.append((k, "【A2】description 要写清什么时候用、什么时候不用于"))
    return result("S2-09", out)


def S2_10(cards: dict[str, dict], checks: dict[str, dict]) -> GateResult:
    """裁判逐项对照原文。可以去掉的已经去掉，剩下还不成立的退回重写。"""
    out = []
    for k, v in checks.items():
        if set(v["judged"]) != set(v["asked"]):
            out.append((k, "没有逐项核对完"))
        out += [(k, f"【{u['part']}】原文没有这么说：{u['text']}（{u['reason']}）", ("s2_cards", k)) for u in v["unsupported"]]
    return result("S2-10", out + [(k, "没有核对记录") for k in set(cards) - set(checks)])


def tags(feedback: Iterable[str]) -> set[str]:
    """退回意见点名了哪几段。没有点名的要整张重写。"""
    found = [re.match(r"【(R|I|A1|A2|E|B)】", f) for f in feedback]
    return {m[1] for m in found} if found and all(found) else set()
