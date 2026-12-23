"""方法型 Skill 的固定阶段顺序。"""
from __future__ import annotations

from ..engine.runner import Context
from . import s0_overview, s1_extract, s2_cards, s3_links, s4_tests, s5_compile, s15_verify, s16_promote
from .base import data

READ_STAGES = (*s0_overview.STAGES, *s1_extract.STAGES, *s15_verify.STAGES, *s16_promote.STAGES)
METHOD_STAGES = (*READ_STAGES, *s2_cards.STAGES, *s3_links.STAGES, *s4_tests.STAGES, *s5_compile.STAGES)


def audit(ctx: Context) -> dict:
    """覆盖审计：每项任务、每个方法、每条候选各去了哪里。"""
    tasks = ctx.require("s0_tasks")["tasks"].data["tasks"]
    settled = data(ctx.require("s15_settle"))
    built, merge = s15_verify.final_units(ctx), {u["id"]: u for u in ctx.require("s15_merge")["merge"].data["units"]}
    homes = ctx.require("s16_promote")["destinations"].data["destinations"]
    gaps = {g["key"]: g["reason"] for g in ctx.store.state(ctx.run_id).get("gaps", [])}
    return {
        "tasks": [{**{k: t[k] for k in ("id", "task", "importance")}, **(settled.get(t["id"]) or {"status": "gap", "units": [], "reason": gaps.get(t["id"], "")})} for t in tasks],
        "units": [{"id": k, "title": (built.get(k) or merge[k])["title"], **d, "destination": homes.get(k, {}).get("destination", ""), "tasks": merge[k]["task_ids"], "sources": len(merge[k]["candidate_ids"])} for k, d in settled["units"]["decisions"].items()],
        "candidates": settled["ledger"]["candidates"],
    }
