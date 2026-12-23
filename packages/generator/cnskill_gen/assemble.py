"""组装 Skill 内容并设计测试用例；没有外部资料时整理模型已有知识作为资料。"""
from __future__ import annotations

import json
import re

from pydantic import ValidationError

from .llm import LLM, LLMError, ask_json
from .models import Card, CardStep, IOField, Overview, SkillSpec, TaskPlan, TestCase
from .prompts import AUTOMATION, assemble_prompt, tests_prompt

NOTES_PROMPT = f"""你是领域专家。用户要做一个中文 Skill，但没有提供资料，也没有开启联网搜索。
请把完成这个任务所需的成熟方法、步骤、判断标准和常见错误整理成一份中文知识笔记，供后续蒸馏使用。

{AUTOMATION}

要求：分 3–6 节，每节有标题和 300–800 字正文；只写业内公认、你有把握的内容，不确定的写“需要核实”。
输出 JSON：{{"sections": [{{"title": "", "text": ""}}]}}"""


def knowledge_notes(llm: LLM, plan: TaskPlan) -> list[dict]:
    user = f"需求：{plan.goal}\n需要的知识：{'、'.join(plan.knowledge_needs) or plan.name_zh}"
    data = ask_json(llm, "notes", NOTES_PROMPT, user, context={"plan": plan.model_dump()})
    sections = [s for s in data.get("sections") or [] if isinstance(s, dict) and s.get("text")]
    if not sections:
        raise LLMError("模型没有整理出知识笔记")
    return sections


def _fields(items, fallback_name: str, fallback_desc: str) -> list[IOField]:
    out = []
    for i, item in enumerate(items or []):
        if not isinstance(item, dict):
            continue
        name = re.sub(r"[^a-zA-Z0-9_]", "_", str(item.get("name") or f"field_{i + 1}"))[:40]
        try:
            out.append(IOField(name=name, type=str(item.get("type") or "string"), description=str(item.get("description") or name), required=bool(item.get("required", True))))
        except ValidationError:
            continue
    return out or [IOField(name=fallback_name, description=fallback_desc)]


def assemble(llm: LLM, plan: TaskPlan, ov: Overview, cards: list[Card]) -> SkillSpec:
    cards_brief = [
        {"slug": c.slug, "title": c.title, "解释": c.interpretation, "何时用": c.a2_triggers, "不适用": c.a2_not_for, "步骤": [s.title for s in c.e_steps], "边界": c.boundaries}
        for c in cards
    ]
    user = (
        f"需求计划：{plan.model_dump_json()}\n\n资料概览：{ov.model_dump_json()}\n\n"
        f"能力卡：\n{json.dumps(cards_brief, ensure_ascii=False)}"
    )
    data = ask_json(llm, "assemble", assemble_prompt(), user, context={"plan": plan.model_dump(), "overview": ov.model_dump(), "cards": [c.model_dump() for c in cards]})
    steps = [CardStep(**s) for s in data.get("steps") or [] if isinstance(s, dict) and s.get("title") and s.get("detail")]
    if not steps:
        raise LLMError("组装阶段没有给出工作流步骤")

    def strs(key: str, fallback: list[str]) -> list[str]:
        vals = [str(x) for x in data.get(key) or [] if str(x).strip()]
        return vals or fallback

    notes = data.get("permission_notes") if isinstance(data.get("permission_notes"), dict) else {}
    return SkillSpec(
        name_zh=str(data.get("name_zh") or plan.name_zh)[:40],
        description_zh=str(data.get("description_zh") or plan.goal),
        triggers=strs("triggers", [plan.goal]),
        not_for=strs("not_for", ["与本 Skill 目标无关的请求"]),
        scenarios=strs("scenarios", [plan.goal]),
        limits=strs("limits", ov.limits or ["资料覆盖范围有限"]),
        principles=strs("principles", [c.interpretation.split("。")[0] for c in cards][:5] or [plan.goal]),
        steps=steps,
        prompt_system=str(data.get("prompt_system") or f"你是“{plan.name_zh}”助手。"),
        prompt_workflow=str(data.get("prompt_workflow") or "\n".join(f"{i}. {s.title}：{s.detail}" for i, s in enumerate(steps, 1))),
        inputs=_fields(data.get("inputs"), "request", "用户的任务描述和相关材料"),
        outputs=_fields(data.get("outputs"), "result", "按工作流产出的结果"),
        example_input=str(data.get("example_input") or ""),
        example_output=str(data.get("example_output") or ""),
        tags=strs("tags", [plan.name_zh])[:12],
        permission_notes={str(k): str(v) for k, v in notes.items()},
    )


HOLDOUT = 2  # 最后几道输出题留作验收，返工时看不到


def make_tests(llm: LLM, plan: TaskPlan, spec: SkillSpec, cards: list[Card] | None = None) -> list[TestCase]:
    abilities = "\n".join(f"- {c.title}：{'；'.join(c.a2_triggers[:2])}；完成标准：{c.e_done_when}" for c in cards or [])
    user = f"Skill 名称：{spec.name_zh}\n描述：{spec.description_zh}\n工作流：{[s.title for s in spec.steps]}\n不适用：{spec.not_for}\n能力（输出题要尽量覆盖不同能力）：\n{abilities}"
    data = ask_json(llm, "tests", tests_prompt(), user, context={"plan": plan.model_dump(), "spec": spec.model_dump()})
    cases: list[TestCase] = []
    for i, item in enumerate((data.get("cases") if isinstance(data, dict) else data) or [], 1):
        if not isinstance(item, dict):
            continue
        try:
            case = TestCase(**{**item, "id": f"t{i:02d}"})
        except ValidationError:
            continue
        case.must_include = [x for x in case.must_include if x.strip()][:6]
        cases.append(case)
    kinds = {c.kind for c in cases}
    if not {"should_trigger", "output"} <= kinds:
        raise LLMError("测试设计缺少触发用例或输出用例")
    outputs = [c for c in cases if c.kind == "output"]
    for c in outputs[len(outputs) - HOLDOUT :] if len(outputs) > HOLDOUT else []:
        c.holdout = True
    return cases
