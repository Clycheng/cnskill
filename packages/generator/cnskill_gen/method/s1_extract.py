"""阶段 1：五路独立提取。方法和原则通读全文，案例、反例、术语按线索取块并带前后文。"""
from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..chunk import search_chunks, with_neighbors
from ..distill import SIGNALS, clip_quote, quote_too_long
from ..engine.gates import s1
from ..engine.roles import author
from ..engine.runner import Context, Job, check_refs
from ..engine.store import digest
from .base import CANGJIE, HIGH, STYLE, Corpus, MethodStage, corpus, data, split, text_hash
from .s0_overview import brief

BATCH_CHARS = 12_000
PREFIX = {"framework": "f", "principle": "p", "case": "c", "counter_example": "x", "term": "g"}
FILES = {k: f"extractors/{k.replace('_', '-') if k != 'term' else 'glossary'}-extractor.md" for k in PREFIX}


class Candidate(BaseModel):
    model_config = ConfigDict(extra="ignore", coerce_numbers_to_str=True)
    id: str = ""
    title: str
    type: str
    chunk_id: str
    source_chapter: str = ""
    source_quote: str
    summary: str
    tags: list[str] = Field(min_length=1)
    task_ids: list[str] = []
    no_task_reason: str = ""
    steps: list[str] = []
    missing_conditions: list[str] = []
    inputs: str = ""
    formula: str = ""
    units: str = ""
    output: str = ""
    experience: str = ""
    outcome: str = ""
    bound_to: list[str] = []
    failure_mode: str = ""
    mechanism: str = ""
    warning_signs: list[str] = []


class Raw(BaseModel):
    candidates: list[dict[str, Any]]


class Quote(BaseModel):
    n: int
    chunk_id: str = ""
    quote: str = ""


class Quotes(BaseModel):
    quotes: list[Quote]


BASE_FIELDS = '"title":"","type":"","chunk_id":"S01-c001","source_quote":"逐字原文","summary":"自己的话，写清怎么做","tags":[""],"task_ids":["task-01"],"no_task_reason":""'
EXTRA = {
    "framework": ('framework、procedure、troubleshooting', '"steps":[""],"missing_conditions":["原文没交代的步骤或条件"]'),
    "principle": ('principle、calculation', '"steps":[],"missing_conditions":[],"inputs":"","formula":"","units":"","output":""（后四项只有 calculation 要填）'),
    "case": ("case", '"experience":"亲历、转述或例题","outcome":"结果；原文没说就写未说明","bound_to":["它说明的方法"]'),
    "counter_example": ("counter-example", '"failure_mode":"怎么失败","mechanism":"为什么会失败","warning_signs":[""],"bound_to":["它限制的方法"]'),
    "term": ("term", '"bound_to":[]（summary 写作者自己的用法）'),
}
LIMIT = "引文必须逐字复制，不能改字、不能用省略号拼接，中文不超过 150 字，英文不超过 100 词。"


def prompt(kind: str) -> str:
    types, extra = EXTRA[kind]
    return f"""{(CANGJIE / FILES[kind]).read_text(encoding="utf-8")}

---
以上是职责说明。本次由程序调用，按下面的格式交结果，不写文件：
- 资料已经按你的上下文策略取好，每一块都要读完。只提取资料里的内容；overview 只用来理解全书。
- {LIMIT}{STYLE}
- type 只能是：{types}。task_ids 填 overview 里对应的任务编号；没有对应的留空，在 no_task_reason 写原因。
- 不做筛选，不设数量；没有就返回空列表。
输出 JSON：{{"candidates":[{{{BASE_FIELDS},{extra}}}]}}"""


REQUOTE = f"""有几条摘录和原文对不上。请在资料里重新找到支持这条内容的原句。{LIMIT}确实找不到就把 quote 留空。
输出 JSON：{{"quotes":[{{"n":1,"chunk_id":"S01-c001","quote":""}}]}}"""


def shorten(c: Corpus, item: dict, field: str, near: list[str]) -> str | None:
    """程序能修的先修：太长的截到完整句子，用省略号拼接的取最长一段。修完仍须逐字在原文里。"""
    whole = item[field].strip()
    for part in [whole, *sorted((p.strip() for p in re.split(r"\.{3,}|…+|\[\s*\]", whole)), key=len, reverse=True)][:2]:
        home = c.locate(part, near) if part else None
        if home and quote_too_long(part):
            part = clip_quote(part).rstrip("…")
            home = c.locate(part, [home])
        if home and not quote_too_long(part):
            item[field] = part
            return home
    return None


def requote(ctx: Context, items: list[dict], chunks: list, field: str = "source_quote") -> None:
    """对不上的引文退回重找一次，就地改正。找不到的保持原样，由检查函数剔除。"""
    c, near = corpus(ctx), [x.id for x in chunks]
    bad = []
    for it in items:
        home = shorten(c, it, field, [it["chunk_id"], *near])
        if home:
            it["chunk_id"] = home
        else:
            bad.append(it)
    if not bad:
        return
    ask = [{"n": n, "content": it.get("summary") or it.get("text", ""), "wrong_quote": it[field][:400]} for n, it in enumerate(bad, 1)]
    for q in author(ctx.llm, "requote", REQUOTE, Quotes, facts={"items": ask}, source=c.render(chunks)).quotes:
        home = c.locate(q.quote, [q.chunk_id, *near]) if q.quote else None
        if home and 1 <= q.n <= len(bad) and not quote_too_long(q.quote):
            bad[q.n - 1].update({field: q.quote, "chunk_id": home, "requoted": True})


def read_batch(ctx: Context, kind: str, key: str, chunks: list, hits: list[str], *, focus: str = "", feedback: list[str] | None = None) -> dict:
    """读一批，交出合格候选和写明原因的剔除记录，两者相加必须等于模型交上来的条数。"""
    c, over = corpus(ctx), brief(ctx)
    view = s1.ExtractView(overview=over, chunks=c.render(chunks))
    facts = {"overview": view.overview, **({"focus": focus} if focus else {})}
    offered = author(ctx.llm, f"s1_extract:{kind}", prompt(kind), Raw, facts=facts, source=view.chunks, feedback=feedback).candidates
    rows, rejected = [], []
    for n, item in enumerate(offered, 1):
        try:
            row = Candidate(**item).model_dump()
        except (ValidationError, TypeError):
            rejected.append({"id": f"{PREFIX[kind]}-{key}-{n:02d}", "title": str(item.get("title", ""))[:60], "quote": str(item.get("source_quote", ""))[:300], "reason": "字段不全"})
            continue
        row["id"], row["type"] = f"{PREFIX[kind]}-{key}-{n:02d}", row["type"].replace("_", "-")
        rows.append(row)
    requote(ctx, rows, chunks)
    tasks, kept = {t["id"] for t in over["tasks"]}, []
    for row in rows:
        row["task_ids"] = [t for t in row["task_ids"] if t in tasks]
        if not row["task_ids"] and not row["no_task_reason"].strip():
            row["no_task_reason"] = "提取时没有对应到任务"
        home = c.by_id.get(row["chunk_id"])
        row["source_chapter"] = f"{home.source_id} · {home.section}" if home else ""
        why = s1.faults(row, kind, c.by_id, tasks)
        if why:
            rejected.append({"id": row["id"], "title": row["title"], "quote": row["source_quote"][:300], "reason": "；".join(w for _, w in why)})
        else:
            kept.append(row)
    return {"kind": kind, "read": [x.id for x in chunks], "hits": hits, "offered": len(offered), "candidates": kept, "rejected": rejected}


class ExtractStage(MethodStage):
    name, needs, exhausted = "s1_extract", ("s0_read", "s0_tasks", "s0_review"), "stop"

    def _plan(self, ctx) -> dict[str, tuple[str, list, list[str]]]:
        """应读清单：编号 →（哪一路，哪些块，直接命中的块）。"""
        c, out = corpus(ctx), {}
        for kind in s1.EXTRACTORS:
            if kind in s1.FULL_READ:
                chosen, hits = c.chunks, []
            else:
                hits = [x.id for x in c.chunks if re.search(SIGNALS[kind], x.text, re.I)]
                chosen = with_neighbors([c.by_id[h] for h in hits], c.chunks) if hits else c.chunks
            for i, b in enumerate(split(chosen, BATCH_CHARS), 1):
                out[f"{kind}.{i:02d}"] = (kind, b, [x.id for x in b if x.id in set(hits)])
        return out

    def jobs(self, ctx):
        h = digest(brief(ctx))
        return [Job(key=k, inputs={"overview": h, "text": text_hash(b), "hits": hits}) for k, (_, b, hits) in self._plan(ctx).items()]

    def work(self, ctx, job, feedback):
        kind, chunks, hits = self._plan(ctx)[job.key]
        return read_batch(ctx, kind, job.key.split(".")[1], chunks, hits, feedback=feedback)

    def gate(self, ctx, artifacts):
        c, d = corpus(ctx), data(artifacts)
        tasks = {t["id"] for t in brief(ctx)["tasks"]}
        per_item = [check(d, c.by_id, tasks) for check in (s1.S1_04, s1.S1_05, s1.S1_08, s1.S1_09, s1.S1_10, s1.S1_11, s1.S1_12)]
        return [s1.S1_01(d, [x.id for x in c.chunks]), s1.S1_02(d, c.chunks), *per_item, s1.S1_07(d), check_refs("ENG-04", artifacts, lambda b: b["read"], c.by_id)]


def covered(batches_: dict[str, dict]) -> set[str]:
    return {t for b in batches_.values() if b["kind"] in s1.FULL_READ for x in b["candidates"] for t in x["task_ids"]}


class CoverStage(MethodStage):
    """重要任务没有候选：先扩大范围找，再不行带着问题通读，仍没有就如实记为缺口。"""

    name, needs, exhausted = "s1_cover", ("s0_read", "s0_tasks", "s1_extract"), "high"

    def _missing(self, ctx):
        have = covered(data(ctx.require("s1_extract")))
        return {t["id"]: t for t in ctx.require("s0_tasks")["tasks"].data["tasks"] if t["importance"] in HIGH and t["id"] not in have}

    def jobs(self, ctx):
        return [Job(key=k, inputs={"task": t}) for k, t in self._missing(ctx).items()]

    def work(self, ctx, job, feedback):
        c, t = corpus(ctx), job.inputs["task"]
        focus = f"只找能帮读者完成这件事的方法，并填 task_ids=[\"{job.key}\"]：{t['task']}，交付{t['deliverable']}"
        near = [c.by_id[i] for i in t["chunk_ids"] if i in c.by_id] + search_chunks(c.chunks, f"{t['task']} {t['deliverable']}", 8)
        first = [with_neighbors(list({x.id: x for x in near}.values()), c.chunks)] if near else []
        out = {"candidates": [], "rejected": [], "offered": 0, "read_all": False}
        for round_, plan in enumerate((first, split(c.chunks, BATCH_CHARS))):
            for i, chunks in enumerate(plan, 1):
                got = read_batch(ctx, "framework", f"{job.key[-2:]}r{round_}{i:02d}", chunks, [], focus=focus)
                out["candidates"] += [x for x in got["candidates"] if job.key in x["task_ids"]]
                out["rejected"] += got["rejected"]
                out["offered"] += got["offered"]
            if out["candidates"]:
                break
            out["read_all"] = round_ == 1
        return out

    def gate(self, ctx, artifacts):
        important = {t["id"] for t in ctx.require("s0_tasks")["tasks"].data["tasks"] if t["importance"] in HIGH}
        return [s1.S1_06(important, covered(data(ctx.require("s1_extract"))), data(artifacts))]


def pool(ctx: Context) -> dict[str, dict]:
    """阶段 1 交出的全部候选，按编号取。"""
    rows = [x for _, b in sorted(data(ctx.require("s1_extract")).items()) for x in b["candidates"]]
    rows += [x for _, b in sorted(data(ctx.require("s1_cover")).items()) for x in b["candidates"]]
    return {x["id"]: x for x in rows}


def methods(ctx: Context) -> dict[str, dict]:
    kinds = s1.TYPES["framework"] | s1.TYPES["principle"]
    return {k: v for k, v in pool(ctx).items() if v["type"] in kinds}


STAGES = (ExtractStage(), CoverStage())
