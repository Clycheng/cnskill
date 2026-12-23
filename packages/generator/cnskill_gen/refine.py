"""返工：测试没过就改 Skill 再测，改差了就退回；最后用没见过的题验收，并和不装 Skill 的回答对比。"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from pydantic import ValidationError

from .llm import LLM, LLMError, ask_json
from .models import Card, Chunk, Event, SkillSpec, TestCase
from .prompts import repair_prompt
from .validate import Report, check_static, make_report
from .validate.testrun import compare_with_plain, run_tests, summarize

SPEC_FIELDS = ("description_zh", "triggers", "not_for", "principles", "steps", "prompt_system", "prompt_workflow")
CARD_FIELDS = ("a2_triggers", "a2_not_for", "e_inputs", "e_steps", "e_done_when", "boundaries")


@dataclass
class Draft:
    spec: SkillSpec
    cards: list[Card]


def _changes(raw, fields: tuple[str, ...]) -> dict:
    """只接受允许改的字段，空值视为没改。"""
    return {k: raw[k] for k in fields if raw.get(k)} if isinstance(raw, dict) else {}


def propose_repair(llm: LLM, draft: Draft, tests: list[TestCase], results: list[dict], answers: dict[str, str]) -> tuple[Draft, str]:
    by_id = {t.id: t for t in tests}
    failed = []
    for r in results:
        if r["passed"]:
            continue
        case = by_id[r["id"]]
        failed.append({"类型": case.kind, "用户输入": case.input, "评分要点": case.rubric, "没通过的原因": r["detail"], "当时的回答": answers.get(case.id, "")[:1500]})
    user = (
        f"Skill 内容：\n{draft.spec.model_dump_json(include=set(SPEC_FIELDS))}\n\n"
        f"能力卡：\n{json.dumps([c.model_dump(include={'slug', 'title', 'interpretation', *CARD_FIELDS}) for c in draft.cards], ensure_ascii=False)}\n\n"
        f"没通过的测试：\n{json.dumps(failed, ensure_ascii=False)}"
    )
    data = ask_json(llm, "repair", repair_prompt(), user, context={"failed": failed, "spec": draft.spec.model_dump()})
    if not isinstance(data, dict):
        raise LLMError("返工结果不是对象")
    try:
        spec = SkillSpec(**{**draft.spec.model_dump(), **_changes(data.get("spec"), SPEC_FIELDS)})
        edits = {c["slug"]: _changes(c, CARD_FIELDS) for c in data.get("cards") or [] if isinstance(c, dict) and c.get("slug")}
        cards = [Card(**{**c.model_dump(), **edits.get(c.slug, {})}) for c in draft.cards]
    except ValidationError as exc:
        raise LLMError("返工结果的格式不对") from exc
    return Draft(spec, cards), str(data.get("analysis") or "")


def _score(tests: dict) -> tuple[int, float]:
    return tests["passed"], tests["judge_score"] or 0.0


def test_and_refine(
    pkg: Path, draft: Draft, tests: list[TestCase], *, llm: LLM, build: Callable[[Draft], None], chunks: list[Chunk],
    emit: Callable[[Event], None], judge: bool = True, max_rounds: int = 2, compare: bool = True, min_pass_rate: float = 0.8, concurrency: int = 4,
) -> tuple[Draft, Report]:
    errors, warnings = check_static(pkg, chunks)
    if errors:
        return draft, make_report(errors, warnings, {}, min_pass_rate)
    best = run_tests(pkg, llm, judge=judge, concurrency=concurrency, holdout=False)
    emit(Event(stage="validate", message=f"第一次测试：{best['passed']}/{best['total']} 通过", progress=0.87))
    rounds: list[dict] = []
    for n in range(1, max_rounds + 1):
        if best["passed"] == best["total"]:
            break
        try:
            candidate, why = propose_repair(llm, draft, tests, best["results"], best["answers"])
        except LLMError as exc:
            emit(Event(stage="validate", message=f"第 {n} 次返工没有完成：{exc}", progress=0.88 + n * 0.02, level="warning"))
            break
        emit(Event(stage="validate", message=f"第 {n} 次返工：{why}", progress=0.87 + n * 0.02))
        build(candidate)
        broken, _ = check_static(pkg, chunks)
        after = None if broken else run_tests(pkg, llm, judge=judge, concurrency=concurrency, holdout=False)
        kept = after is not None and _score(after) > _score(best)
        rounds.append({"round": n, "analysis": why, "before": best["passed"], "after": after["passed"] if after else None, "total": best["total"], "kept": kept})
        if kept:
            draft, best = candidate, after
            emit(Event(stage="validate", message=f"重测：{best['passed']}/{best['total']} 通过，采用这次修改", progress=0.88 + n * 0.02))
        else:
            build(draft)
            emit(Event(stage="validate", message="改完没有变好，退回上一版" + (f"（{broken[0]}）" if broken else ""), progress=0.88 + n * 0.02, level="warning"))
    held = run_tests(pkg, llm, judge=judge, concurrency=concurrency, holdout=True)
    if held["total"]:
        emit(Event(stage="validate", message=f"用没见过的题验收：{held['passed']}/{held['total']} 通过", progress=0.94))
    order = {t.id: i for i, t in enumerate(tests)}
    final = summarize(sorted(best["results"] + held["results"], key=lambda r: order[r["id"]]))
    final["repairs"] = rounds
    final["holdout"] = {"passed": held["passed"], "total": held["total"]}
    if compare:
        final["compare"] = c = compare_with_plain(pkg, llm, {**best["answers"], **held["answers"]}, concurrency=concurrency)
        emit(Event(stage="validate", message=f"和不装 Skill 的回答对比：更好 {c['better']} 题，差不多 {c['same']} 题，更差 {c['worse']} 题", progress=0.97))
    errors, warnings = check_static(pkg, chunks)
    return draft, make_report(errors, warnings, final, min_pass_rate)
