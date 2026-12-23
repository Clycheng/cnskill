"""阶段 1 的关卡：五路提取。单条候选的检查集中在 faults，提取时用它自查，过关时再独立查一遍。"""
from __future__ import annotations

from typing import Callable

from pydantic import BaseModel, ConfigDict

from ...distill import quote_in_source, quote_too_long
from ...models import Chunk
from ..store import GateResult
from . import blank, result

FULL_READ = ("framework", "principle")
EXTRACTORS = (*FULL_READ, "case", "counter_example", "term")
TYPES = {
    "framework": {"framework", "procedure", "troubleshooting"},
    "principle": {"principle", "calculation"},
    "case": {"case"},
    "counter_example": {"counter-example"},
    "term": {"term"},
}
ACTIONS = {"procedure", "troubleshooting", "calculation"}


class ExtractView(BaseModel):
    """一路提取能看到的全部内容。没有放其他几路结果的地方，多传就报错。"""

    model_config = ConfigDict(extra="forbid")
    overview: dict
    chunks: str


def faults(c: dict, kind: str, chunks: dict[str, Chunk], tasks: set[str]) -> list[tuple[str, str]]:
    out = []
    need = ("id", "title", "type", "source_chapter", "summary")
    if any(blank(c.get(k)) for k in need) or c.get("type") not in TYPES[kind] or not c.get("tags"):
        out.append(("S1-04", "缺编号、标题、类型、位置、说明或标签"))
    if set(c.get("task_ids") or []) - tasks or not c.get("task_ids") and blank(c.get("no_task_reason")):
        out.append(("S1-04", "没有对应真实存在的任务，也没有解释原因"))
    if not quote_in_source(c.get("source_quote", ""), chunks.get(c.get("chunk_id", ""))):
        out.append(("S1-05", "引文和原文对不上"))
    elif quote_too_long(c["source_quote"]):
        out.append(("S1-05", "引文太长：中文最多 150 字，英文最多 100 词"))
    if c.get("type") in ACTIONS - {"calculation"} and not c.get("steps") and not c.get("missing_conditions"):
        out.append(("S1-08", "流程没有步骤，也没有标明缺什么"))
    if c.get("type") == "calculation" and any(blank(c.get(k)) for k in ("inputs", "formula", "units", "output")) and not c.get("missing_conditions"):
        out.append(("S1-09", "计算规则缺输入、公式、单位或输出，也没有标明缺口"))
    if kind == "case":
        if c.get("experience") not in ("亲历", "转述", "例题") or not c.get("bound_to"):
            out.append(("S1-10", "案例没有标明性质，或没有写它说明哪个方法"))
        if blank(c.get("outcome")):
            out.append(("S1-11", "案例没有写结果；原书没说就写未说明"))
    if kind == "counter_example" and (blank(c.get("failure_mode")) or blank(c.get("mechanism")) or not c.get("bound_to")):
        out.append(("S1-12", "反例缺失败表现、机制，或没有写它限制哪个方法"))
    return out


def _per_item(rule_id: str) -> Callable[..., GateResult]:
    def check(batches: dict[str, dict], chunks: dict[str, Chunk], tasks: set[str]) -> GateResult:
        return result(rule_id, [(key, f"{c.get('id')}：{why}") for key, b in batches.items() for c in b["candidates"] for rid, why in faults(c, b["kind"], chunks, tasks) if rid == rule_id])

    return check


S1_04, S1_05, S1_08, S1_09, S1_10, S1_11, S1_12 = (_per_item(f"S1-{n}") for n in ("04", "05", "08", "09", "10", "11", "12"))
S1_03 = ExtractView


def ledger(batches: dict[str, dict], chunk_ids: list[str]) -> dict[str, dict[str, str]]:
    """阅读账本：每一路读过哪些块。由交上来的批次算出，不由模型申报。"""
    seen = {k: {i for b in batches.values() if b["kind"] == k for i in b["read"]} for k in EXTRACTORS}
    return {k: {i: "read" if i in seen[k] else "not_selected" for i in chunk_ids} for k in EXTRACTORS}


def S1_01(batches: dict[str, dict], chunk_ids: list[str]) -> GateResult:
    book = ledger(batches, chunk_ids)
    unread = {k: [i for i, s in book[k].items() if s != "read"] for k in FULL_READ}
    return result("S1-01", [("*", f"{k} 有 {len(v)} 块没有读：{v[:5]}") for k, v in unread.items() if v])


def S1_02(batches: dict[str, dict], chunks: list[Chunk]) -> GateResult:
    """检索取材的几路，命中块的前后相邻块必须一起读到。"""
    out = []
    for kind in EXTRACTORS[2:]:
        mine = {k: b for k, b in batches.items() if b["kind"] == kind}
        read = {i for b in mine.values() for i in b["read"]}
        for key, b in mine.items():
            for hit in b["hits"]:
                at = next(i for i, c in enumerate(chunks) if c.id == hit)
                near = {chunks[j].id for j in (at - 1, at + 1) if 0 <= j < len(chunks) and chunks[j].source_id == chunks[at].source_id}
                if near - read:
                    out.append((key, f"{hit} 没有连同前后文一起读"))
    return result("S1-02", out)


def S1_06(important: set[str], covered: set[str], reread: dict[str, dict]) -> GateResult:
    """重要任务没有候选时，必须补读；通读后仍没有才能记为缺口。"""
    out = []
    for t in sorted(important - covered):
        r = reread.get(t)
        if r is None:
            out.append(("*", f"{t} 没有候选，也没有补读"))
        elif not r["candidates"] and not r["read_all"]:
            out.append((t, "扩大范围没找到，还没有通读全文就放弃了"))
    return result("S1-06", out)


def S1_07(batches: dict[str, dict]) -> GateResult:
    """本阶段不筛选：模型交上来多少，就得有多少条候选或写明原因的剔除记录。"""
    return result("S1-07", [(k, f"交了 {b['offered']} 条，只剩 {len(b['candidates'])} 条，另有剔除记录 {len(b['rejected'])} 条") for k, b in batches.items() if b["offered"] != len(b["candidates"]) + len(b["rejected"]) or any(blank(r.get("reason")) for r in b["rejected"])])
