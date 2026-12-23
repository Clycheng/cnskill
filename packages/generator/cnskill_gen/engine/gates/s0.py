"""阶段 0 的关卡：读懂整本书。read 是四种阅读的产物，按 structure / interpret / critique / apply 取。"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from ..store import GateResult
from . import blank, result

CRITIQUE = {"era": "时代局限", "stance": "立场盲点", "assumptions": "未证明假设", "objections": "最强反对意见"}
IMPORTANCE = ("critical", "high", "medium", "low")


class TaskListView(BaseModel):
    """建任务清单时模型能看到的全部内容。没有放用户需求的地方，多传就报错。"""

    model_config = ConfigDict(extra="forbid")
    notes: str


def _bad_refs(rows: list[dict], known: set[str]) -> list[str]:
    return [f"第 {i} 条没有写真实存在的原文位置" for i, r in enumerate(rows, 1) if not r.get("chunk_ids") or set(r["chunk_ids"]) - known]


def S0_01(structure: dict) -> GateResult:
    t = structure.get("thesis", "").strip()
    many = len([x for x in t.replace("！", "。").replace("？", "。").split("。") if x.strip()]) > 1
    return result("S0-01", [("structure", "主旨必须是一句话，不超过 120 字")] if not t or len(t) > 120 or many else [])


def S0_02(structure: dict, known: set[str]) -> GateResult:
    rows = structure.get("skeleton", [])
    faults = []
    if len(rows) > 7 or len(rows) < 3 and blank(structure.get("short_reason")) or not rows:
        faults.append(f"骨架要 3–7 条，现在 {len(rows)} 条；资料太短达不到时要在 short_reason 写明原因")
    faults += [f"骨架第 {i} 条没有写和其他论点的关系" for i, r in enumerate(rows, 1) if blank(r.get("relation"))]
    return result("S0-02", [("structure", f) for f in faults + _bad_refs(rows, known)])


def S0_03(interpret: dict, known: set[str]) -> GateResult:
    rows = interpret.get("claims", [])
    faults = _bad_refs(rows, known)
    if not rows or len(rows) > 15 or len(rows) < 5 and blank(interpret.get("short_reason")):
        faults.append(f"核心主张要 5–15 条，现在 {len(rows)} 条；资料太短达不到时要在 short_reason 写明原因")
    return result("S0-03", [("interpret", f) for f in faults])


def S0_04(interpret: dict, known: set[str]) -> GateResult:
    rows = interpret.get("terms", [])
    faults = _bad_refs(rows, known) + [f"术语“{r.get('term')}”没有写作者的用法" for r in rows if blank(r.get("definition"))]
    return result("S0-04", [("interpret", f) for f in faults])


def S0_05(interpret: dict) -> GateResult:
    faults = [f"主张第 {i} 条没有写作者用什么证据支撑" for i, r in enumerate(interpret.get("claims", []), 1) if blank(r.get("evidence"))]
    if blank(interpret.get("argument")):
        faults.append("没有说明主张之间如何推导")
    return result("S0-05", [("interpret", f) for f in faults])


def S0_06(critique: dict) -> GateResult:
    faults = []
    for key, name in CRITIQUE.items():
        item = critique.get(key) or {}
        if blank(item.get("text")):
            faults.append(f"没有回答{name}；没有证据就写待核查")
        elif item.get("status") not in ("found", "unverified") or item["status"] == "found" and blank(item.get("basis")):
            faults.append(f"{name}要写明依据；没有依据就标 unverified")
    return result("S0-06", [("critique", f) for f in faults])


def S0_07(tasks: dict, known: set[str]) -> GateResult:
    rows = tasks.get("tasks", [])
    faults = _bad_refs(rows, known) or ([] if rows else ["一项任务都没有"])
    for r in rows:
        if blank(r.get("task")) or blank(r.get("deliverable")) or r.get("importance") not in IMPORTANCE or blank(r.get("rationale")):
            faults.append(f"{r.get('id')} 缺任务、交付物、重要性或依据")
    ids = [r.get("id") for r in rows]
    if len(set(ids)) != len(ids):
        faults.append("任务编号重复")
    return result("S0-07", [("tasks", f) for f in faults])


S0_08 = TaskListView


def S0_09(tasks: dict, sections: set[str]) -> GateResult:
    """每一节要么对应任务，要么写明为什么没有可做的内容。"""
    where, ids = tasks.get("section_map", {}), {r["id"] for r in tasks.get("tasks", [])}
    faults = [f"{s} 没有去向" for s in sorted(sections) if not where.get(s)]
    faults += [f"{s} 指向不存在的任务" for s, v in where.items() if isinstance(v, list) and set(v) - ids]
    return result("S0-09", [("tasks", f) for f in faults])


def S0_10(reviews: dict[str, dict]) -> GateResult:
    """独立裁判的意见：骨架不是作者的，或漏了重要任务。"""
    target = {"skeleton": ("s0_read", "structure"), "tasks": ("s0_tasks", "tasks")}
    return result("S0-10", [(k, f"独立复核：{p}", target[k]) for k, r in reviews.items() for p in r.get("problems", [])])
