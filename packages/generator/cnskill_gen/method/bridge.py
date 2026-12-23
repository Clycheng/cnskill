"""跑完整条严格流程，把成品、报告和过程记录交给网站。"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from ..cost import Metered, price_for
from ..distill import clip_quote
from ..engine.runner import Context, run
from ..engine.store import MemoryStore
from ..llm import LLM, LLMError, build_judge_llm
from ..models import Candidate, Chunk, Event, Overview, Source, TaskCoverage, TaskPlan
from .base import Corpus, data
from .pipeline import METHOD_STAGES, audit
from .s1_extract import pool
from .s4_tests import RUNS, live
from .s5_compile import site_files
from .s15_verify import final_units

if TYPE_CHECKING:
    from ..pipeline import Distilled, Emit, PipelineConfig

NAMES = {
    "s0_voices": "阶段 0：分清谁在说话",
    "s0_notes": "阶段 0：逐节读完全部资料",
    "s0_read": "阶段 0：四次独立阅读",
    "s0_sections": "阶段 0：给每一节找去向",
    "s0_tasks": "阶段 0：定任务清单",
    "s0_review": "阶段 0：独立复核",
    "s1_extract": "阶段 1：五路提取",
    "s1_cover": "阶段 1：重要任务补读",
    "s15_merge": "阶段 1.5：合并同一方法",
    "s15_build": "阶段 1.5：对照原文整理做法",
    "s15_verify": "阶段 1.5：三重验证",
    "s15_review": "阶段 1.5：抽查没通过的",
    "s15_settle": "阶段 1.5：登记去向",
    "s16_answers": "阶段 1.6：五条晋级判据",
    "s16_promote": "阶段 1.6：确定入口",
    "s2_cards": "阶段 2：写能力卡",
    "s2_check": "阶段 2：逐项对照原文",
    "s3_propose": "阶段 3：找方法之间的关系",
    "s3_graph": "阶段 3：核对关系",
    "s3_book": "阶段 3：整理概览和术语表",
    "s3_entry": "阶段 3：写总入口",
    "s4_suite": "阶段 4：出题、审题、锁定",
    "s4_train_trigger": "阶段 4：测该用时会不会用",
    "s4_entry": "阶段 4：测总入口",
    "s4_train_output": "阶段 4：实际做题",
    "s4_hold_trigger": "阶段 4：用没见过的题验收触发",
    "s4_hold_output": "阶段 4：用没见过的题验收结果",
    "s4_compare": "阶段 4：和不装 Skill 对比",
    "s4_settle": "阶段 4：汇总成绩",
    "s5_prose": "阶段 5：写精华长文",
    "s5_digest": "阶段 5：整理长文",
    "s5_compile": "阶段 5：编译打包",
}
KIND = {"counter-example": "counter_example", "procedure": "framework", "troubleshooting": "framework", "calculation": "principle"}


class NotEnoughVerified(LLMError):
    """没有一个方法通过验证，或中途被关卡拦下。"""


@dataclass
class Strict:
    done: Distilled
    files: dict[str, str]
    tests: dict
    warnings: list[str]


def generate_strict(llm: LLM, plan: TaskPlan, requirement: str, sources: list[Source], chunks: list[Chunk], cfg: PipelineConfig, emit: Emit, version: str) -> Strict:
    from ..pipeline import Distilled

    order = list(NAMES)

    def say(stage: str, message: str) -> None:
        kind = "validate" if stage.startswith("s4") else "build" if stage.startswith("s5") else "distill"
        emit(Event(stage=kind, message=f"{NAMES[stage]}：{message}", progress=round(0.24 + 0.74 * order.index(stage) / len(order), 3)))

    config = {
        "corpus": Corpus(chunks), "requirement": requirement, "titles": {s.id: s.title for s in sources}, "plan": plan.model_dump(), "slug": plan.slug, "name": plan.name_zh,
        "sources": [s.metadata() for s in sources], "version": version, "mode": llm.mode, "model": llm.model, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    judge, independent = build_judge_llm(llm)
    if independent and isinstance(llm, Metered):  # 裁判花的钱也记在同一本账上
        judge = llm.beside(judge, price_for(judge.model, judge.config.base_url, "LLM_JUDGE_PRICE"))
    ctx = Context(run_id=uuid.uuid4().hex, store=MemoryStore(), llm=llm, judge_llm=judge, config=config, concurrency=cfg.concurrency, emit=say)
    state = run(list(METHOD_STAGES), ctx)
    if state.status not in ("complete", "draft"):
        raise NotEnoughVerified("资料没有通过检查，已停止，不凑数：" + "；".join(g.reason for g in state.gaps if g.severity == "stop")[:400])
    done = convert(ctx, [g.reason for g in state.gaps if g.severity == "high"], Distilled)
    report = ctx.require("s4_settle")["report"].data
    notes = [f"“{r['title']}”没有通过测试，已移出成品：{r['reason'][:200]}" for r in report["removed"].values()]
    notes += [] if independent else ["写作和评判用的是同一个模型，评判可能偏宽松"]
    if report["compare"]["better"] <= report["compare"]["worse"]:
        notes.append("和不装 Skill 的回答相比，没有显示出优势")
    return Strict(done, site_files(ctx), test_report(ctx), notes)


def first_try(ctx: Context) -> dict:
    """第一次就做对的比例。改过再通过的不算，免得成绩显得比实际好。"""
    first = {(k, r["id"]): r["passed"] for s in RUNS for k in data(ctx.require("s2_check")) for a in ctx.store.history(ctx.run_id, s, k)[::-1] for r in a.data["results"]}
    return {"passed": sum(first.values()), "total": len(first)}


def test_report(ctx: Context) -> dict:
    now, r = live(ctx), ctx.require("s4_settle")["report"].data
    names = {"should": "should_trigger", "not": "should_not_trigger", "sibling": "should_not_trigger", "edge": "should_trigger"}
    rows = [
        {"id": f"{k.lower()}-{x['id']}", "name": now[k]["title"], "kind": names.get(x["group"], "output"), "passed": x["passed"], "detail": x["why"] or "验收点全部达到", **({"answer_excerpt": x["attempt"][:400]} if x["group"] not in names else {}), **({"holdout": True} if x["split"] == "hold" else {})}
        for s in RUNS for k, a in sorted(ctx.require(s).items()) if k in now for x in a.data["results"]
    ]
    held = [x for x in rows if x.get("holdout")]
    revised = {k: ctx.store.history(ctx.run_id, "s2_cards", k)[-1].revision - 1 for k in now}
    items = [{"id": f"{k.lower()}-{x['id']}", "name": now[k]["title"], "outcome": x["outcome"], "reason": x["reason"], "plain_excerpt": x["plain"][:400]} for k, a in sorted(ctx.require("s4_compare").items()) for x in a.data["items"]]
    return {
        "total": r["planned"], "completed": r["completed"], "passed": r["passed"], "results": rows, "judge_score": None,
        "holdout": {"passed": sum(x["passed"] for x in held), "total": len(held)},
        "first_try": first_try(ctx),
        "repairs": [{"capability": now[k]["title"], "times": n} for k, n in revised.items() if n],
        "changed_cases": r["changes"], "removed": list(r["removed"].values()),
        "compare": {**{o: r["compare"][o] for o in ("better", "same", "worse")}, "skipped": sum(x["group"] == "normal" for n in RUNS if n.endswith("output") for k, a in ctx.require(n).items() if k in now for x in a.data["results"]) - len(items), "items": items},
    }


def convert(ctx: Context, gaps: list[str], cls: type) -> Distilled:
    book, cands, read = audit(ctx), pool(ctx), ctx.require("s0_read")
    built, checks = final_units(ctx), data(ctx.require("s15_verify"))
    simple = {
        i: Candidate(id=i, type=KIND.get(c["type"], c["type"]), title=c["title"], chunk_id=c["chunk_id"], source_quote=clip_quote(c["source_quote"]), summary=c["summary"], steps=c["steps"], conditions="；".join(f"原文没有交代：{x}" for x in c["missing_conditions"]))
        for i, c in cands.items()
    }
    units = []
    for row in book["units"]:
        if row["decision"] != "verified":
            continue
        u = built[row["id"]]
        first = u["steps"][0]
        rules = [p["text"] for g in ("conditions", "judgement") for p in u[g]]
        units.append(Candidate(id=row["id"], type="framework" if u["type"] != "principle" else "principle", title=u["title"], chunk_id=first["chunk_id"], source_quote=clip_quote(first["quote"]), summary=u["summary"], steps=[p["text"] for p in u["steps"]], conditions="；".join(rules), members=u["candidate_ids"]))
    critique = read["critique"].data
    names = {t["id"]: t["task"] for t in book["tasks"]}
    status = {"verified": "covered", "reference": "reference", "needs_review": "reference"}
    decision = {r["id"]: r["decision"] for r in book["units"]}
    home = {i: v["to"] for i, v in book["candidates"].items()}
    methodic = {i for i, c in cands.items() if simple[i].type in ("framework", "principle")}
    decided = {i: decision.get(home[i], "rejected") for i in methodic}
    dropped = [r for name in ("s1_extract", "s1_cover") for b in data(ctx.require(name)).values() for r in b["rejected"]]
    verdicts = []
    for r in book["units"]:
        c = checks.get(r["id"])
        verdicts.append({"candidate_id": r["id"], "title": r["title"], "decision": r["decision"], "reason": r["reason"], "merged_into": None, "v1_source": bool(c) and not c["v1"]["unsupported"] and not c["v1"]["conflicts"], "v2_executable": bool(c and c["v2"]["results"]) and all(x["passed"] for x in c["v2"]["results"]) and not c["v2"]["missing_from_source"], "v3_gain": bool(c) and c["v3"]["benefit"] != "none"})
    return cls(
        overview=Overview(thesis=read["structure"].data["thesis"], skeleton=[p["point"] for p in read["structure"].data["skeleton"]], key_tasks=list(names.values()), limits=[v["text"] if v["status"] == "found" else f"待核查：{v['text']}" for v in critique.values()]),
        candidates=list(simple.values()),
        kept=list(simple.values()),
        units=units,
        coverage=[TaskCoverage(task=t["task"], candidate_ids=t["units"], status=status.get(t["status"], "gap"), reread=t["id"] in data(ctx.require("s1_cover"))) for t in book["tasks"]],
        decided=decided,
        verdicts=verdicts,
        owner={i: home[i] for i in methodic if decision.get(home[i]) == "verified"},
        rejected=len(dropped),
        passed=len(units),
        gaps=gaps,
        audit={**book, "links": ctx.require("s3_graph")["links"].data["links"], "output": ctx.require("s5_compile")["package"].data["decision"]},
    )
