"""调度：按顺序执行阶段，过关才放行，不合格只退回有问题的那一件。"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Literal, Protocol

from pydantic import BaseModel

from ..llm import LLMError, LLMUnavailable
from .store import Artifact, GateResult, Store, Violation, digest

Status = Literal["running", "complete", "draft", "stopped"]
WHOLE = "*"


class Job(BaseModel):
    """一件小活。inputs 要包含会影响结果的全部内容，续跑时靠它判断要不要重做。"""

    key: str
    inputs: dict


class Gap(BaseModel):
    stage: str
    key: str
    rule_id: str
    severity: Literal["low", "high", "stop"]
    reason: str


class RunState(BaseModel):
    status: Status
    stage: str | None = None
    gaps: list[Gap] = []


@dataclass
class Context:
    run_id: str
    store: Store
    llm: Any = None
    judge_llm: Any = None
    config: dict = field(default_factory=dict)
    concurrency: int = 4
    emit: Callable[[str, str], None] = lambda stage, message: None

    def require(self, stage: str) -> dict[str, Artifact]:
        return self.store.require(self.run_id, stage)

    def withdrawn(self, stage: str) -> set[str]:
        """已移出成品的编号。关卡核对“每一项都有去向”时要把它们算进去。"""
        return {g["key"] for g in self.store.state(self.run_id).get("gaps", []) if g["stage"] == stage and g["key"] != WHOLE}


class Stage(Protocol):
    name: str
    version: str
    needs: tuple[str, ...]
    max_redo: int

    def jobs(self, ctx: Context) -> list[Job]: ...
    def work(self, ctx: Context, job: Job, feedback: list[str]) -> dict: ...
    def gate(self, ctx: Context, artifacts: dict[str, Artifact]) -> list[GateResult]: ...
    def severity(self, ctx: Context, violation: Violation) -> Literal["low", "high", "stop"]: ...


def check_refs(rule_id: str, artifacts: dict[str, Artifact], refs: Callable[[dict], Iterable[str]], allowed: Iterable[str]) -> GateResult:
    """产物里引用的编号必须真实存在。编造的编号是违规，不是可以忽略的小问题。"""
    known = set(allowed)
    return GateResult(rule_id=rule_id, violations=[Violation(rule_id=rule_id, key=k, reason=f"引用了不存在的编号：{r}") for k, a in artifacts.items() for r in refs(a.data) if r not in known])


def _target(stage: str, key: str) -> str:
    return f"{stage}|{key}"


def _check_order(stages: list[Stage]) -> None:
    seen: set[str] = set()
    for s in stages:
        missing = set(s.needs) - seen
        if missing or s.name in seen:
            raise ValueError(f"阶段 {s.name} 的顺序不对，缺少上游：{sorted(missing)}")
        seen.add(s.name)


def _execute(ctx: Context, stage: Stage, jobs: list[Job], state: dict) -> list[Violation]:
    """做完还没做的活。每完成一件立刻存档；模型服务中断时抛出，下次从断点继续。"""
    def feedback(key: str) -> list[str]:
        return state["feedback"].get(_target(stage.name, key), [])

    def input_hash(job: Job) -> str:
        return digest([stage.name, stage.version, job.inputs, feedback(job.key)])

    def todo(job: Job) -> bool:
        past = ctx.store.history(ctx.run_id, stage.name, job.key)
        return not past or past[-1].input_hash != input_hash(job)

    def do(job: Job) -> Violation | None:
        try:
            data = stage.work(ctx, job, feedback(job.key))
        except LLMUnavailable:
            raise
        except LLMError as exc:
            return Violation(rule_id="ENG-03", key=job.key, reason=f"没有按要求交出结果：{exc}")
        ctx.store.put(ctx.run_id, stage.name, job.key, data, input_hash(job))
        return None

    pending = [j for j in jobs if todo(j)]
    together = getattr(stage, "work_many", None)  # 有些活合并着做更省，由阶段自己安排
    if together:
        done = together(ctx, pending) if pending else {}
        for j in pending:
            ctx.store.put(ctx.run_id, stage.name, j.key, done[j.key], input_hash(j))
        return []
    with ThreadPoolExecutor(max_workers=max(1, ctx.concurrency)) as pool:
        futures = [pool.submit(do, j) for j in pending]
        try:
            step, begun = max(1, len(pending) // 8), time.monotonic()
            for n, f in enumerate(as_completed(futures), 1):
                f.result()
                if len(pending) >= 10 and n % step == 0 and n < len(pending) and time.monotonic() - begun > 3:
                    ctx.emit(stage.name, f"已完成 {n}/{len(pending)}")
            return [v for v in (f.result() for f in futures) if v]
        except BaseException:
            for f in futures:
                f.cancel()
            raise


def run(stages: list[Stage], ctx: Context) -> RunState:
    _check_order(stages)
    position = {s.name: i for i, s in enumerate(stages)}
    state = {"feedback": {}, "attempts": {}, "gaps": [], "stopped": False, **ctx.store.state(ctx.run_id)}
    i = 0
    while i < len(stages) and not state["stopped"]:
        stage = stages[i]
        jobs = stage.jobs(ctx)
        keys = [j.key for j in jobs]
        if len(set(keys)) != len(keys) or WHOLE in keys:
            raise ValueError(f"阶段 {stage.name} 的应交清单有重复或保留编号")
        out = ctx.withdrawn(stage.name)
        jobs = [j for j in jobs if j.key not in out]
        ctx.store.activate(ctx.run_id, stage.name, [j.key for j in jobs])
        violations = _execute(ctx, stage, jobs, state)
        failed = {v.key for v in violations}
        artifacts = {k: a for k, a in ctx.store.current(ctx.run_id, stage.name).items() if k not in failed}
        absent = [Violation(rule_id="ENG-02", key=j.key, reason="没有交出结果") for j in jobs if j.key not in artifacts and j.key not in failed]
        results = [GateResult(rule_id="ENG-02", violations=absent), GateResult(rule_id="ENG-03", violations=violations)]
        if not violations and not absent:  # 没交齐就不进入内容关卡，免得把缺件误判成别的问题
            results += stage.gate(ctx, artifacts)
        ctx.store.log_gate(ctx.run_id, stage.name, results)
        problems = [v for r in results for v in r.violations]
        if not problems:
            ctx.store.pass_stage(ctx.run_id, stage.name, results)
            ctx.emit(stage.name, f"过关：{len(artifacts)} 件")
            i += 1
            continue
        back = i
        grouped: dict[str, list[Violation]] = {}
        for v in problems:
            name, key = v.redo or (stage.name, v.key)
            if position.get(name, len(stages)) > i:
                raise ValueError(f"规则 {v.rule_id} 要求退回到不在上游的阶段：{name}")
            grouped.setdefault(_target(name, key), []).append(v)
        for target, items in grouped.items():
            name, key = target.split("|", 1)
            used = state["attempts"].get(target, 0)
            if used < stages[position[name]].max_redo:
                state["attempts"][target] = used + 1
                # 整阶段的问题要让每一件都看到
                affected = [key] if key != WHOLE else [j.key for j in stages[position[name]].jobs(ctx)]
                for k in affected:
                    state["feedback"].setdefault(_target(name, k), []).extend(v.reason for v in items)
                back = min(back, position[name])
                ctx.emit(name, f"退回重做 {key}：{'；'.join(v.reason for v in items)[:200]}")
                continue
            for v in items:
                severity = "stop" if v.key == WHOLE else stage.severity(ctx, v)
                state["gaps"].append(Gap(stage=stage.name, key=v.key, rule_id=v.rule_id, severity=severity, reason=v.reason).model_dump())
                state["stopped"] |= severity == "stop"
                ctx.emit(stage.name, f"{'停止' if severity == 'stop' else '移出'} {v.key}：{v.reason[:200]}")
        ctx.store.save_state(ctx.run_id, state)
        i = back
    return final_state(stages, ctx)


def final_state(stages: list[Stage], ctx: Context) -> RunState:
    """最终状态只由关卡记录和缺口算出，不看产物里写了什么。"""
    state = ctx.store.state(ctx.run_id)
    gaps = [Gap(**g) for g in state.get("gaps", [])]
    waiting = next((s.name for s in stages if not ctx.store.is_passed(ctx.run_id, s.name)), None)
    if state.get("stopped"):
        return RunState(status="stopped", stage=waiting, gaps=gaps)
    if waiting:
        return RunState(status="running", stage=waiting, gaps=gaps)
    return RunState(status="draft" if any(g.severity == "high" for g in gaps) else "complete", gaps=gaps)
