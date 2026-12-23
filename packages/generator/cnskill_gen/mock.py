"""离线演示用的确定性“模型”：不调用任何服务，按规则从输入里拼出结构化结果。

只用于开发、测试和没有配置 API key 时体验流程；产出会在 manifest 和 SKILL.md 中标注为演示模式。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

SIGNALS = {
    "framework": re.compile(r"首先|其次|然后|最后|步骤|第[一二三四五六七八九十\d]+步|流程|先.{1,12}再"),
    "principle": re.compile(r"应该|应当|必须|原则|要求|关键是|务必"),
    "case": re.compile(r"例如|比如|案例|举例"),
    "counter_example": re.compile(r"不要|避免|切忌|错误|千万别|常见问题"),
    "term": re.compile(r"是指|指的是|叫做|称为|定义为"),
}
DISTRACTOR_WORDS = {
    "meeting-notes": ("会议", "纪要"),
    "code-review": ("代码", "审查", "review"),
    "translate-polish": ("翻译", "润色", "英文"),
    "data-charts": ("图表", "可视化"),
    "email-writer": ("邮件",),
    "travel-planner": ("旅行", "旅游", "行程"),
}


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[。！？!?；;])|\n", text) if 8 <= len(s.strip()) <= 120]


def _bigrams(text: str) -> set[str]:
    cjk = re.findall(r"[\u4e00-\u9fff]", text)
    return {"".join(cjk[i : i + 2]) for i in range(len(cjk) - 1)}


def _name_from(requirement: str) -> str:
    name = re.sub(r"^(请|帮我|给我|麻烦)?(做|生成|写|创建|搞|蒸馏)?(一个|一份|个)?", "", requirement.strip())
    name = re.split(r"[，。,；;]", name)[0]
    name = re.sub(r"(的)?\s*(skill|Skill|SKILL|技能)\s*$", "", name).strip("，。 ")
    return (name[:12] or "演示技能")


class MockLLM:
    mode = "mock"
    model = "mock"

    def complete(self, task: str, system: str, user: str, *, json_mode: bool = False, context: dict | None = None) -> str:
        ctx = context or {}
        kind = task.split(":", 1)[1] if task.startswith("extract:") else None
        if kind:
            return json.dumps(self._extract(kind, ctx), ensure_ascii=False)
        handler = getattr(self, "_" + task.replace(":", "_"), None)
        if handler is None:
            raise ValueError(f"mock 不支持的阶段：{task}")
        result = handler(ctx)
        return result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)

    # 需求拆解
    def _plan(self, ctx):
        req = ctx.get("requirement", "")
        name = _name_from(req)
        questions = [] if ctx.get("answers") or len(req) >= 8 else ["这个 Skill 主要给谁用、在什么场景下用？"]
        return {
            "name_zh": name,
            "slug": "",
            "goal": f"帮助用户完成{name}",
            "inputs": ["任务描述和相关材料"],
            "outputs": [f"{name}的结果和检查清单"],
            "knowledge_needs": [name],
            "search_queries": [f"{name} 方法", f"{name} 步骤"],
            "needs_scripts": False,
            "tools": [],
            "agent_form": "对话式助手",
            "permissions": ["read_only"],
            "questions": questions,
        }

    def _notes(self, ctx):
        name = ctx["plan"]["name_zh"]
        return {
            "sections": [
                {"title": f"{name}的基本流程", "text": f"做{name}时，首先明确任务目标和交付标准。然后收集需要的材料并逐项核对。最后整理结论，并写出还没确认的地方。"},
                {"title": "判断标准", "text": f"{name}的结果必须能被别人复核。关键是每个结论都要对应到具体材料。应该把不确定的地方单独列出来。"},
                {"title": "常见错误", "text": f"不要在材料不全时直接下结论。避免只看个别样例就推广到全部。例如只核对了一部分数据，就不能说全部无误。"},
            ]
        }

    # 阶段 0
    def _overview(self, ctx):
        chunks = ctx.get("chunks", [])
        titles = list(dict.fromkeys(c["section"] for c in chunks))[:6]
        first = _sentences(chunks[0]["text"])[:1] if chunks else []
        return {
            "thesis": first[0] if first else ctx["plan"]["goal"],
            "skeleton": titles or [ctx["plan"]["goal"]],
            "key_tasks": [ctx["plan"]["goal"]],
            "limits": ["演示模式：没有经过真实模型理解，只按关键词抽取"],
        }

    # 阶段 1
    def _extract(self, kind, ctx):
        out = []
        for c in ctx.get("chunks", []):
            sents = _sentences(c["text"])
            for i, s in enumerate(sents):
                if not SIGNALS[kind].search(s):
                    continue
                steps = []
                if kind == "framework":
                    steps = [x for x in sents[i : i + 4] if SIGNALS["framework"].search(x)] or [s]
                out.append({"title": re.sub(r"[，。,].*$", "", s)[:14] or s[:14], "chunk_id": c["id"], "source_quote": s, "summary": f"资料提出的做法：{s[:30]}", "steps": steps, "conditions": ""})
                if len(out) >= 3:
                    return {"candidates": out}
        if not out and kind == "principle":  # 保证至少有一个可用单元
            for c in ctx.get("chunks", [])[:1]:
                sents = _sentences(c["text"])
                if sents:
                    out.append({"title": sents[0][:14], "chunk_id": c["id"], "source_quote": sents[0], "summary": f"资料提出的做法：{sents[0][:30]}", "steps": [sents[0]], "conditions": ""})
        return {"candidates": out}

    # 查漏：演示模式把候选平均算给每项任务
    def _coverage(self, ctx):
        ids = [c["id"] for c in ctx["candidates"]]
        return {"tasks": [{"index": i, "candidate_ids": ids, "search_terms": _sentences(t)[:1] or [t]} for i, t in enumerate(ctx["tasks"], 1)]}

    # 阶段 1.5
    def _verify(self, ctx):
        verdicts = []
        for c in ctx.get("candidates", []):
            ok = bool(c.get("steps") or c.get("summary"))
            verdicts.append({"candidate_id": c["id"], "decision": "verified" if ok else "reference", "v1_source": True, "v2_executable": ok, "v3_gain": ok, "reason": "演示模式：有步骤或可执行说明即通过"})
        return {"verdicts": verdicts}

    def _group(self, ctx):
        return {"groups": [{"id": c["id"], "title": c["title"], "members": [], "tasks": [1]} for c in ctx["candidates"][: ctx["max_units"]]]}

    # 阶段 2
    def _card(self, ctx):
        u = ctx["unit"]
        steps = u.get("steps") or [u["summary"]]
        return {
            "slug": f"method-{u['id']}",
            "title": u["title"],
            "interpretation": f"这条方法来自资料，用来{ctx['plan']['goal']}。演示模式下只做了关键词抽取，解释需要真实模型补全。",
            "a1_cases": ["合成演练：拿一份真实材料，按下面的步骤走一遍，记录每一步的检查结果。"],
            "a2_triggers": [f"需要“{u['title']}”时"],
            "a2_not_for": ["与这条方法无关的请求"],
            "e_inputs": ctx["plan"]["inputs"] or ["任务材料"],
            "e_steps": [{"title": f"执行要点 {i}", "detail": f"按资料要求：{s[:40]}", "check": "这一步的结果有材料支撑"} for i, s in enumerate(steps, 1)],
            "e_outputs": ctx["plan"]["outputs"] or ["结果"],
            "e_done_when": "每个步骤都有检查记录",
            "boundaries": ["演示模式生成，未经真实模型核验", "资料覆盖范围以外的情况需要人工判断"],
        }

    # 组装
    def _assemble(self, ctx):
        plan, cards = ctx["plan"], ctx["cards"]
        name = plan["name_zh"]
        steps = [{"title": "确认任务和材料", "detail": "复述用户目标，列出已有材料和缺少的材料。", "check": "目标和材料清单都已写出"}]
        steps += [{"title": f"应用方法：{c['title']}", "detail": f"读取能力卡 {c['slug']}，按其中的步骤处理。", "check": "能力卡的完成标准已满足"} for c in cards]
        steps.append({"title": "整理结论", "detail": "给出结论、依据和还需确认的事项。", "check": "每个结论都有依据"})
        return {
            "name_zh": name,
            "description_zh": f"当用户需要{name}、想按成熟方法完成“{plan['goal']}”时调用。关键词：{name}、{'、'.join(plan['knowledge_needs'])}。不适用于与{name}无关的请求。",
            "triggers": [f"用户要{name}", f"用户问{name}怎么做"],
            "not_for": ["会议纪要、翻译、旅行规划等无关任务"],
            "scenarios": [plan["goal"]],
            "limits": ["演示模式生成，内容需要真实模型重新生成后才能使用"],
            "principles": ["先确认目标和材料，再动手", "每个结论都要有依据", "不确定的地方单独列出"],
            "steps": steps,
            "prompt_system": f"你是“{name}”助手，按工作流程逐步完成任务，用中文回答。",
            "prompt_workflow": "\n".join(f"{i}. {s['title']}：{s['detail']}" for i, s in enumerate(steps, 1)),
            "inputs": [{"name": "request", "type": "string", "description": "任务描述和相关材料", "required": True}],
            "outputs": [{"name": "result", "type": "string", "description": "结论、依据和待确认事项", "required": True}],
            "example_input": f"请帮我完成一次{name}，材料如下：……",
            "example_output": "\n".join(f"{i}. {s['title']}：……" for i, s in enumerate(steps, 1)),
            "tags": [name, "演示"],
            "permission_notes": {},
        }

    def _tests(self, ctx):
        spec = ctx["spec"]
        name = spec["name_zh"]
        first, last = spec["steps"][0]["title"], spec["steps"][-1]["title"]
        cases = [
            {"kind": "should_trigger", "name": "直接提需求", "input": f"帮我做一下{name}"},
            {"kind": "should_trigger", "name": "问做法", "input": f"{name}应该怎么做？"},
            {"kind": "should_trigger", "name": "带材料", "input": f"这是我的材料，请按{name}的方法处理"},
            {"kind": "should_trigger", "name": "换个说法", "input": f"我需要有人帮我完成{name}"},
            {"kind": "should_not_trigger", "name": "会议纪要", "input": "帮我把这段会议录音整理成纪要"},
            {"kind": "should_not_trigger", "name": "旅行规划", "input": "帮我规划一次三天的旅行"},
            {"kind": "should_not_trigger", "name": "翻译", "input": "把这段话翻译成英文"},
        ]
        for i in range(1, 6):
            cases.append({"kind": "output", "name": f"完整任务 {i}", "input": f"请完成一次{name}，材料：示例材料 {i}。", "must_include": [first, last], "must_not_include": [], "rubric": "按工作流程逐步完成，结论有依据"})
        return {"cases": cases}

    def _trigger(self, ctx):
        text = ctx["input"]
        for skill, words in DISTRACTOR_WORDS.items():
            if any(w in text for w in words):
                return {"choice": skill, "reason": "关键词匹配"}
        overlap = _bigrams(text) & _bigrams(ctx["catalog"][ctx["skill"]])
        return {"choice": ctx["skill"] if len(overlap) >= 2 else "none", "reason": f"与描述重合 {len(overlap)} 个词"}

    def _run(self, ctx):
        steps_file = Path(ctx["pkg"]) / "steps.md"
        steps = re.findall(r"^## 第 \d+ 步：(.+)$", steps_file.read_text(encoding="utf-8") if steps_file.is_file() else "", re.M)
        lines = ["【演示模式回答，未调用真实模型】"] + [f"{i}. {s}：已根据输入完成这一步（演示）。" for i, s in enumerate(steps, 1)]
        return "\n".join(lines)

    _test_output = _run
    _try = _run

    def _pick(self, ctx):
        return {"files": ctx.get("files", [])[:1]}

    def _points(self, ctx):
        return {"points": []}

    def _judge(self, ctx):
        return {"score": 4, "reason": "演示模式固定评分"}

    def _plain(self, ctx):
        return "【演示模式回答，未调用真实模型】"

    def _compare(self, ctx):
        return {"winner": "tie", "reason": "演示模式不做真实比较"}

    def _repair(self, ctx):
        return {"analysis": "演示模式不做真实返工", "spec": {}, "cards": []}
