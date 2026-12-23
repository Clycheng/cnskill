"""阶段 1.5 的关卡：先合并，再过三关。去向由 decide 计算，模型只提供各项事实。"""
from __future__ import annotations

from typing import Iterable, Literal

from ..store import GateResult, digest
from . import blank, result

Decision = Literal["verified", "reference", "needs_review", "rejected"]
BENEFITS = ("fewer_omissions", "consistent_measure", "stable_delivery", "better_decision", "known_failure", "less_repetition")
GROUPS = ("conditions", "steps", "judgement")


def parts(unit: dict) -> list[dict]:
    return [p for g in GROUPS for p in unit.get(g, [])]


def trim(unit: dict, check: dict | None) -> dict:
    """去掉裁判认定没有原文依据的句子。演练和后面各步用的都是去掉之后的版本。"""
    gone = {r["id"] for r in (check or {"v1": {"removed": []}})["v1"]["removed"]}
    return {**unit, **{g: [p for p in unit.get(g, []) if p["id"] not in gone] for g in GROUPS}}


def retold_only(unit: dict, second: Iterable[str]) -> bool:
    """每一步的依据都只来自转述的资料。"""
    return bool(unit["steps"]) and {p["chunk_id"].split("-")[0] for p in unit["steps"]} <= set(second)


def walked(v2: dict) -> bool:
    return bool(v2["results"]) and all(r["passed"] for r in v2["results"]) and not v2["missing_from_source"]


def majority(tries: list[dict]) -> bool:
    return sum(map(walked, tries)) * 2 > len(tries)


def decide(unit: dict, check: dict) -> tuple[Decision, str]:
    """仓颉阶段 1.5 的去向表。三关都过才算通过。"""
    v1, v2, v3 = check["v1"], check["v2"], check["v3"]
    if unit.get("in_source") is False:
        return "rejected", "原文没有讲过这件事：" + (unit.get("not_executable") or "找不到依据")
    if not parts(unit) and not unit.get("not_executable") or v1["unsupported"]:
        return "rejected", "原文不支持：" + "；".join(v1["unsupported"] or ["没有任何有原文依据的内容"])
    if v1["conflicts"]:
        return "needs_review", "来源有冲突：" + "；".join(v1["conflicts"])
    if unit.get("not_executable") or not unit.get("steps"):
        return "reference", unit.get("not_executable") or "有依据，但没有可执行的步骤"
    if v1.get("retold"):
        return "needs_review", "只有别人的转述，没有找到作者原话：" + "、".join(v1["retold"])
    if v1["missing"]:
        return "needs_review", "原文没有交代关键信息：" + "；".join(v1["missing"])
    if v2.get("tries") and walked(v2) != majority(v2["tries"]):
        return "needs_review", "演练记录和结论对不上"
    if v2["missing_from_source"]:
        return "needs_review", "照着做时缺关键信息：" + "；".join(v2["missing_from_source"])
    if not v2["results"] or not all(r["passed"] for r in v2["results"]):
        return "reference", "照着做没有得到合格结果"
    if v3["benefit"] not in BENEFITS or blank(v3["detail"]):
        return "reference", v3["detail"] or "说不出具体能带来什么帮助"
    return "verified", v3["detail"]


def S15_01(merge: dict, candidates: Iterable[str]) -> GateResult:
    """每条候选恰好有一个去处；判定为同一做法的必须在同一个方法里。"""
    homes = [i for u in merge["units"] for i in u["candidate_ids"]] + [d["id"] for d in merge["dropped"]]
    want = set(candidates)
    faults = [f"{i} 没有归入任何方法，也没有说明原因" for i in sorted(want - set(homes))]
    faults += [f"{i} 出现了 {homes.count(i)} 次" for i in sorted(set(homes)) if homes.count(i) > 1] + [f"{i} 不存在" for i in sorted(set(homes) - want)]
    units = {u["id"] for u in merge["units"]}
    faults += [f"{p['a']} 和 {p['b']} 的输入、步骤、产出都相同，必须合并" for p in merge["pairs"] if p["same_input"] and p["same_steps"] and p["same_output"] and {p["a"], p["b"]} <= units]
    return result("S15-01", [("merge", f) for f in faults])


def S15_02(checks: dict[str, dict], units: dict[str, dict]) -> GateResult:
    """条件、步骤、判断标准逐项核对；去掉没有依据的以后做不成事，就退回重写这个方法。"""
    out = []
    for k, c in checks.items():
        ids = {p["id"] for p in parts(units[k])}
        if set(c["v1"]["judged"]) != ids:
            out.append((k, "没有逐项核对完"))
        if any(blank(r["reason"]) for r in c["v1"]["removed"]):
            out.append((k, "去掉的内容没有写理由"))
        if c["v1"]["unsupported"]:
            out.append((k, "原文不支持，删掉或改成原文说的：" + "；".join(c["v1"]["unsupported"]), ("s15_build", k)))
    return result("S15-02", out)


def S15_03(checks: dict[str, dict], decisions: dict[str, dict]) -> GateResult:
    return result("S15-03", [(k, "来源冲突没有解决，不能判为通过") for k, c in checks.items() if c["v1"]["conflicts"] and decisions[k]["decision"] != "needs_review" and not c["v1"]["unsupported"]])


def S15_04(checks: dict[str, dict]) -> GateResult:
    """先固定输入和验收点，再演练。验收点在演练后改过，指纹就对不上。"""
    out = []
    for k, c in checks.items():
        v2 = c["v2"]
        if v2.get("skipped"):
            continue
        if digest([v2["input"], v2["checks"]]) != v2["locked"]:
            out.append((k, "输入或验收点在演练之后被改过"))
        elif blank(v2["input"]) or blank(v2["attempt"]) or len(v2["checks"]) < 2 or [r["n"] for r in v2["results"]] != list(range(1, len(v2["checks"]) + 1)):
            out.append((k, "演练记录不完整"))
    return result("S15-04", out)


def S15_05(checks: dict[str, dict], decisions: dict[str, dict]) -> GateResult:
    return result("S15-05", [(k, "演练靠补造原书没有的规则才完成，不能判为通过") for k, c in checks.items() if c["v2"]["missing_from_source"] and decisions[k]["decision"] == "verified"])


def S15_06(checks: dict[str, dict], decisions: dict[str, dict]) -> GateResult:
    return result("S15-06", [(k, "没有说明一种可检查的价值") for k, c in checks.items() if decisions[k]["decision"] == "verified" and (c["v3"]["benefit"] not in BENEFITS or blank(c["v3"]["detail"]))])


def S15_07(units: dict[str, dict], checks: dict[str, dict], decisions: dict[str, dict]) -> GateResult:
    """重新算一遍去向，和记录的不一致就是违规。"""
    out = [(k, f"记录为 {d['decision']}，按规则应为 {decide(units[k], checks[k])[0]}") for k, d in decisions.items() if k in checks and d["decision"] != decide(units[k], checks[k])[0]]
    return result("S15-07", out + [(k, "没有验证记录却判为通过") for k, d in decisions.items() if k not in checks and d["decision"] != "needs_review"])


def S15_08(settle: dict, candidates: Iterable[str]) -> GateResult:
    """每条候选都查得到去向和理由。"""
    where = settle["candidates"]
    return result("S15-08", [("ledger", f"{i} 查不到去向或理由") for i in sorted(candidates) if blank(where.get(i, {}).get("to")) or blank(where[i].get("reason"))])


def S15_09(settle: dict, tasks: list[dict]) -> GateResult:
    """每项任务逐项记录；重要任务没有通过的方法，只能交草稿。"""
    out = []
    for t in tasks:
        row = settle["tasks"].get(t["id"])
        if not row or blank(row.get("status")) or blank(row.get("reason")):
            out.append((t["id"], "没有记录去向"))
        elif t["importance"] in ("critical", "high") and row["status"] != "verified":
            out.append((t["id"], f"重要任务“{t['task']}”没有通过验证的方法：{row['reason']}"))
    return result("S15-09", out)


def S15_10(decisions: dict[str, dict]) -> GateResult:
    return result("S15-10", [] if any(d["decision"] == "verified" for d in decisions.values()) else [("*", "没有一个方法通过验证，停止，不凑数")])


def S15_11(reviews: dict[str, dict]) -> GateResult:
    """独立裁判抽查没通过的，认为判错就退回重验。"""
    return result("S15-11", [(k, f"复核认为判错：{r['reason']}", ("s15_merge", "merge") if k == "dropped" else ("s15_build", k)) for k, r in reviews.items() if not r["agree"]])


def S15_12(decisions: dict[str, dict], units: dict[str, dict], checks: dict[str, dict], second: Iterable[str]) -> GateResult:
    """转述不能冒充作者原话。"""
    return result("S15-12", [(k, "依据全部来自转述，不能判为通过") for k, d in decisions.items() if d["decision"] == "verified" and retold_only(trim(units[k], checks.get(k)), second)])
