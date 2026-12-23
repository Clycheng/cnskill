"""把蒸馏结果渲染成标准中文 Skill 包（目录结构见 packages/skill-schema/README.md）。"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import yaml

from . import __version__
from .models import Card, Source, SkillSpec, TaskPlan, TestCase

PERMISSION_ZH = {
    "read_only": "只读",
    "write_files": "写文件",
    "run_commands": "执行命令",
    "network": "联网",
    "external_api": "访问外部 API",
}


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {x}" for x in items) if items else "- （无）"


def render_card(card: Card) -> str:
    cases = _bullets(card.a1_cases) if card.a1_cases else "- 资料中没有案例，使用前先用自己的材料演练一次。"
    steps = "\n".join(
        f"{i}. **{s.title}**：{s.detail}" + (f"\n   - 检查：{s.check}" if s.check else "") for i, s in enumerate(card.e_steps, 1)
    )
    return f"""<!-- capability: {card.slug} -->
# {card.title}

## R · 原文依据

> {card.r_quote}

来源：{card.r_source}{("；同一方法还见于：" + "、".join(card.r_more)) if card.r_more else ""}

## I · 解释

{card.interpretation}

## A1 · 案例

{cases}

## A2 · 什么时候用

**适用**：
{_bullets(card.a2_triggers)}

**不适用**：
{_bullets(card.a2_not_for)}

## E · 执行

**输入**：
{_bullets(card.e_inputs)}

**步骤**：
{steps}

**输出**：
{_bullets(card.e_outputs)}

**完成标准**：{card.e_done_when or "所有步骤的检查项都满足。"}

## B · 边界

{_bullets(card.boundaries)}
"""


def render_skill_md(plan: TaskPlan, spec: SkillSpec, cards: list[Card], sources: list[Source], mode: str) -> str:
    front = yaml.safe_dump({"name": plan.slug, "description": spec.description_zh}, allow_unicode=True, sort_keys=False, width=1000).strip()
    perms = "、".join(PERMISSION_ZH[p] for p in plan.permissions)
    perm_notes = "".join(f"\n- {PERMISSION_ZH.get(k, k)}：{v}" for k, v in spec.permission_notes.items() if k in PERMISSION_ZH and k != "read_only")
    routing = "\n".join(f"| {c.title} | {'；'.join(c.a2_triggers[:3])} | [references/capabilities/{c.slug}.md](references/capabilities/{c.slug}.md) |" for c in cards)
    steps = "\n".join(f"{i}. **{s.title}**：{s.detail}" + (f"（检查：{s.check}）" if s.check else "") for i, s in enumerate(spec.steps, 1))
    source_lines = "\n".join(f"- {s.id} {s.title}" + (f"（{s.url}）" if s.url else "") for s in sources)
    demo = "\n> ⚠️ 本 Skill 由演示模式（未接入大模型）生成，只用于体验流程，内容不可直接使用。\n" if mode == "mock" else ""
    return f"""---
{front}
---
# {spec.name_zh}
{demo}
{spec.description_zh}

## 什么时候用

{_bullets(spec.triggers)}

**不要用于**：
{_bullets(spec.not_for)}

## 适用场景

{_bullets(spec.scenarios)}

## 核心原则

{_bullets(spec.principles)}

## 工作流程

{steps}

## 能力路由（按意图读取 1 张能力卡）

| 能力 | 什么时候读 | 文件 |
|---|---|---|
{routing or '| （无） | | |'}

## 权限

需要的权限：{perms}。{perm_notes}
默认不执行任何危险命令；需要写文件或执行命令时，先向用户说明并取得确认。

## 限制

{_bullets(spec.limits)}

## 来源

{source_lines or '- 无'}

详见 `sources.json`。本 Skill 以结构化方法、步骤和测试为主，不包含资料原文的大段内容。
"""


def build_package(out_dir: Path, *, plan: TaskPlan, spec: SkillSpec, cards: list[Card], tests: list[TestCase], sources: list[Source], version: str, mode: str, model: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "references" / "capabilities").mkdir(parents=True, exist_ok=True)
    (out_dir / "tests").mkdir(exist_ok=True)
    (out_dir / "examples").mkdir(exist_ok=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    def write(rel: str, content: str) -> None:
        (out_dir / rel).write_text(content.rstrip() + "\n", encoding="utf-8")

    def write_json(rel: str, data) -> None:
        write(rel, json.dumps(data, ensure_ascii=False, indent=2))

    write("SKILL.md", render_skill_md(plan, spec, cards, sources, mode))
    for card in cards:
        write(f"references/capabilities/{card.slug}.md", render_card(card))
    write_json(
        "manifest.json",
        {
            "id": plan.slug,
            "version": version,
            "name_zh": spec.name_zh,
            "description_zh": spec.description_zh[:600],
            "tags": spec.tags[:12],
            "author": "CNskill 自动生成",
            "permissions": plan.permissions,
            "model_requirements": {
                "min_context_tokens": 16000 if len(cards) > 4 else 8000,
                "needs_tool_calling": bool(plan.tools),
                "notes": "支持中文的通用大模型即可" if not plan.tools else "需要支持函数调用（tools）的模型",
            },
            "generator": {"name": "cnskill-gen", "version": __version__, "mode": mode, "model": model},
            "capabilities": [{"slug": c.slug, "title": c.title} for c in cards],
            "created_at": now,
        },
    )

    def obj(fields):
        return {
            "type": "object",
            "properties": {f.name: {"type": f.type, "description": f.description} for f in fields},
            "required": [f.name for f in fields if f.required],
        }

    write_json("schema.json", {"input": obj(spec.inputs), "output": obj(spec.outputs)})
    write("prompt.md", f"# 系统提示词\n\n{spec.prompt_system}\n\n# 工作流提示词\n\n{spec.prompt_workflow}")
    write(
        "steps.md",
        f"# {spec.name_zh} · 执行计划\n\n"
        + "\n\n".join(f"## 第 {i} 步：{s.title}\n\n{s.detail}" + (f"\n\n**检查**：{s.check}" if s.check else "") for i, s in enumerate(spec.steps, 1)),
    )
    write_json("tools.json", [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}} for t in plan.tools])
    write_json("tests/cases.json", [{"id": t.id, "name": t.name, "kind": t.kind, "input": t.input} for t in tests])
    expected = {}
    for t in tests:
        rule: dict = {}
        if t.kind != "output":
            rule["trigger"] = t.kind == "should_trigger"
        if t.must_include:
            rule["must_include"] = t.must_include
        if t.must_not_include:
            rule["must_not_include"] = t.must_not_include
        if t.rubric:
            rule["rubric"] = t.rubric
        if t.holdout:
            rule["holdout"] = True
        expected[t.id] = rule
    write_json("tests/expected.json", expected)
    write("examples/input.md", spec.example_input or "（无示例）")
    write("examples/output.md", spec.example_output or "（无示例）")
    write_json("sources.json", [s.metadata() for s in sources])
    return out_dir
