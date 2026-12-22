"""需求拆解与追问。"""
from __future__ import annotations

import hashlib
import re

from .llm import LLM, ask_json
from .models import SLUG_RE, TaskPlan, ToolSpec
from .prompts import plan_prompt

_PERMS = {"read_only", "write_files", "run_commands", "network", "external_api"}


def _slugify(raw: str, requirement: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (raw or "").lower()).strip("-")[:48].strip("-")
    if slug and SLUG_RE.match(slug):
        return slug
    return "skill-" + hashlib.sha1(requirement.encode()).hexdigest()[:8]


def make_plan(llm: LLM, requirement: str, answers: dict[str, str] | None = None, materials: list[str] | None = None) -> TaskPlan:
    answers = answers or {}
    lines = [f"用户需求：{requirement.strip()}"]
    if materials:
        lines.append("用户已提供的资料：" + "；".join(materials))
    if answers:
        lines.append("用户对追问的回答：")
        lines += [f"- 问：{q}\n  答：{a}" for q, a in answers.items()]
        lines.append("用户已经回答过追问，这次 questions 必须输出空数组。")
    data = ask_json(llm, "plan", plan_prompt(), "\n".join(lines), context={"requirement": requirement, "answers": answers, "materials": materials or []})
    tools = []
    for t in data.get("tools") or []:
        if isinstance(t, dict) and t.get("name") and t.get("description"):
            name = re.sub(r"[^a-zA-Z0-9_-]", "_", str(t["name"]))[:64]
            params = t.get("parameters") if isinstance(t.get("parameters"), dict) else {}
            params.setdefault("type", "object")
            params["type"] = "object"
            tools.append(ToolSpec(name=name, description=str(t["description"]), parameters=params))
    perms = [p for p in data.get("permissions") or [] if p in _PERMS] or ["read_only"]
    if len(perms) > 1 and "read_only" in perms:
        perms.remove("read_only")
    return TaskPlan(
        name_zh=str(data.get("name_zh") or "未命名技能")[:40],
        slug=_slugify(str(data.get("slug") or ""), requirement),
        goal=str(data.get("goal") or requirement),
        inputs=[str(x) for x in data.get("inputs") or []],
        outputs=[str(x) for x in data.get("outputs") or []],
        knowledge_needs=[str(x) for x in data.get("knowledge_needs") or []],
        search_queries=[str(x) for x in data.get("search_queries") or []][:4],
        needs_scripts=bool(data.get("needs_scripts")),
        tools=tools,
        agent_form=str(data.get("agent_form") or "对话式助手"),
        permissions=perms,
        questions=[] if answers else [str(q) for q in data.get("questions") or []][:3],
    )
