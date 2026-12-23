"""阶段 1.6 的关卡：哪些方法值得成为独立入口。"""
from __future__ import annotations

from typing import Iterable

from ..store import GateResult
from . import blank, result

CRITERIA = {"intent": "独立意图", "contract": "独立契约", "standalone": "独立运行", "reuse": "独立复用", "testable": "独立评测"}
BUDGET = 8  # 含 1 个总入口


def qualifies(answers: dict[str, dict]) -> bool:
    ok = {k: answers[k]["passed"] for k in CRITERIA}
    return ok["intent"] and ok["contract"] and ok["standalone"] and (ok["reuse"] or ok["testable"])


def settle(answers: dict[str, dict], rank: list[str]) -> dict[str, dict]:
    """按判据和预算算去向。rank 是从重要到次要的编号顺序。超出预算的回到总入口，不删除。"""
    out, used = {}, 1
    for k in rank:
        if not qualifies(answers[k]):
            failed = [CRITERIA[c] for c in CRITERIA if not answers[k][c]["passed"]]
            out[k] = {"destination": "router", "reason": "没过：" + "、".join(failed)}
        elif used >= BUDGET:
            out[k] = {"destination": "router", "reason": f"合格，但入口已满 {BUDGET} 个"}
        else:
            used += 1
            out[k] = {"destination": "promoted", "reason": "五条判据达标"}
    return out


def S16_01(answers: dict[str, dict]) -> GateResult:
    return result("S16-01", [(k, f"{name}没有写是非和理由") for k, a in answers.items() for c, name in CRITERIA.items() if not isinstance((a.get(c) or {}).get("passed"), bool) or blank(a[c].get("reason"))])


def S16_02(destinations: dict[str, dict]) -> GateResult:
    n = 1 + sum(d["destination"] == "promoted" for d in destinations.values())
    return result("S16-02", [("destinations", f"入口有 {n} 个，超过 {BUDGET} 个")] if n > BUDGET else [])


def S16_03(destinations: dict[str, dict], answers: dict[str, dict], verified: Iterable[str]) -> GateResult:
    want = set(verified)
    faults = [f"{k} 没有去向" for k in sorted(want - set(destinations))] + [f"{k} 没有通过验证，不该出现" for k in sorted(set(destinations) - want)]
    faults += [f"{k} 的去向不对" for k, d in destinations.items() if d["destination"] not in ("promoted", "router") or d["destination"] == "promoted" and k in answers and not qualifies(answers[k])]
    return result("S16-03", [("destinations", f) for f in faults])
