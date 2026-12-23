"""各阶段的提示词。方法说明直接取自随附的 cangjie-skill 文档，这里只补充“网站自动执行”的约束和 JSON 输出格式。"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

CANGJIE = Path(__file__).parent / "cangjie"

EXTRACTOR_FILES = {
    "framework": "framework-extractor.md",
    "principle": "principle-extractor.md",
    "case": "case-extractor.md",
    "counter_example": "counter-example-extractor.md",
    "term": "glossary-extractor.md",
}


@lru_cache(maxsize=None)
def cangjie_doc(relative: str) -> str:
    return (CANGJIE / relative).read_text(encoding="utf-8")


AUTOMATION = """
# 运行环境（覆盖方法文档中与此冲突的部分）
- 你运行在 CNskill 网站的自动流水线里，没有人可以中途确认；方法文档里“写入文件”“展示给用户确认”的步骤一律改为：把结果按下面的 JSON 格式输出。
- 只输出一个 JSON 对象，不要输出解释、Markdown 或代码块。
- 全部内容用简体中文；专有名词可以保留原文。
- 不编造资料里没有的事实。资料不足时如实写出缺口。
- 引用原文必须逐字照抄、每段不超过 150 字（英文不超过 100 词）。
""".strip()


def plan_prompt() -> str:
    return f"""你是 CNskill 的需求分析师。用户想要一个可以给 AI 助手直接使用的中文 Skill。请把需求拆解成生成计划。

{AUTOMATION}

输出 JSON：
{{
  "name_zh": "中文名称，2–16 字",
  "slug": "英文短横线标识，例如 invoice-check",
  "goal": "这个 Skill 要帮用户完成什么，一两句话",
  "inputs": ["用户会提供什么"],
  "outputs": ["Skill 交付什么"],
  "knowledge_needs": ["需要哪些方法论或领域知识"],
  "search_queries": ["适合用来搜索资料的中文或英文查询，最多 4 条"],
  "needs_scripts": false,
  "tools": [{{"name": "英文函数名", "description": "中文说明", "parameters": {{"type": "object", "properties": {{}}}}}}],
  "agent_form": "适合的 Agent 形态，例如对话式助手、批处理脚本、代码审查助手",
  "permissions": ["read_only | write_files | run_commands | network | external_api 中需要的项"],
  "questions": ["只有缺少关键信息、而且无法合理假设时才追问，最多 3 个；信息够用就输出空数组"]
}}

权限从严：能只读就只读；需要执行命令或联网时才加对应权限。"""


def overview_prompt() -> str:
    return f"""{cangjie_doc('methodology/01-stage0-adler.md')}

{AUTOMATION}

本次任务的资料是多篇片段，不一定是一本完整的书。请结合用户需求理解这些资料的骨架。

输出 JSON：
{{
  "thesis": "这些资料共同回答的核心问题和答案，一两句话",
  "skeleton": ["主要论点或步骤，按逻辑顺序，3–8 条"],
  "key_tasks": ["读者用这些资料能完成的具体任务，3–10 条。每条写清要做出什么；只列资料里真有做法的"],
  "limits": ["资料的局限、适用前提、可能的偏见，2–5 条"]
}}"""


def overview_merge_prompt() -> str:
    return f"""一批长资料已经分段读完，每段都有一份理解。请合并成对全部资料的整体理解。

{AUTOMATION}

- 骨架按整体逻辑重排，不是把各段依次抄下来。
- 任务清单合并同义项，保留与用户需求最相关的 6–12 条；只在某一段出现过一次的重要任务也要保留。
- 各段说法冲突时写进 limits。

输出 JSON：
{{"thesis": "一两句话", "skeleton": ["3–8 条"], "key_tasks": ["6–12 条"], "limits": ["2–6 条"]}}"""


def coverage_prompt() -> str:
    return f"""你负责查漏。逐项检查：每个关键任务，候选做法里有没有真正能用来完成它的条目？只是沾边不算。

{AUTOMATION}

没有对应条目的任务，给出 search_terms：回原文查找时该用的词。原文可能是英文，中英文说法都要给，用原文作者可能使用的具体词语。

输出 JSON：
{{"tasks": [{{"index": 1, "candidate_ids": ["f01"], "search_terms": []}}]}}
每个任务都要有一行。"""


def group_prompt() -> str:
    return f"""下面的候选都已通过验证，但很多在讲同一件事。请合并成最终的方法清单。

{AUTOMATION}

- 讲同一个方法、只是措辞或侧重点不同的，合成一组：id 填说得最完整的一条，其余放进 members。
- 输入、步骤或产出明显不同的，不要硬合成一组。
- 最多 {{max_units}} 组，按对用户需求的用处从大到小排。宁可少而准，不为凑数保留口号式的内容。
- 每个有对应候选的关键任务，尽量至少有一组能完成它。

输出 JSON：
{{"groups": [{{"id": "f01", "title": "方法名，动词开头或名词短语，≤16 字", "members": ["p03"], "tasks": [1, 2]}}]}}
tasks 填这组方法能完成的关键任务编号。"""


def extractor_prompt(kind: str) -> str:
    return f"""{cangjie_doc('extractors/' + EXTRACTOR_FILES[kind])}

{AUTOMATION}

每块资料前面有块编号，例如 [S01-c003]。每条候选必须填写它来自哪一块（chunk_id），source_quote 必须是那一块里逐字存在的原文。

输出 JSON：
{{
  "candidates": [
    {{
      "title": "简短中文标题",
      "chunk_id": "S01-c003",
      "source_quote": "逐字原文，≤150 字",
      "summary": "用自己的话说明它是什么、怎么用，2–4 句",
      "steps": ["如果是流程或方法，列出步骤；否则留空数组"],
      "conditions": "适用条件或前提，没有就留空"
    }}
  ]
}}
没有符合你职责范围的内容就输出 {{"candidates": []}}。"""


def verify_prompt() -> str:
    return f"""{cangjie_doc('methodology/03-stage1.5-triple-verify.md')}

{AUTOMATION}

V1（来源充分性）的“引文是否逐字存在”已由程序检查过，送来的候选都通过了这一项；你需要判断引文和上下文是否足以支持这个方法。
每条单独判断，不要因为和别的候选重复就降级，去重由下一步完成；也不要考虑数量。
缺少关键条件、来源互相冲突的，标 needs_review 并写明缺什么。

输出 JSON：
{{
  "verdicts": [
    {{
      "candidate_id": "f01",
      "decision": "verified | reference | needs_review | rejected",
      "v1_source": true,
      "v2_executable": true,
      "v3_gain": true,
      "reason": "一句话说明理由"
    }}
  ]
}}"""


def card_prompt() -> str:
    return f"""{cangjie_doc('methodology/04-stage2-ria-plus.md')}

{AUTOMATION}

为给定的一个已验证方法写 RIA++ 能力卡。所有出处里的条件、步骤和判断标准都要合并进来，具体到照着就能做；不要写“保持客观”这类没有动作的步骤。A1 优先用资料里的真实案例（标明来源编号）；资料没有案例时，写一个明确标注“合成演练”的示例。
R 段的 quote 必须原样使用给定的引文。

输出 JSON：
{{
  "slug": "英文短横线标识",
  "title": "中文标题",
  "r_quote": "原样给定的引文",
  "r_source": "来源编号和章节，例如 S01 · 第 2 章",
  "interpretation": "I 段：用自己的话解释它解决什么问题、为什么有效，3–6 句",
  "a1_cases": ["A1 段：案例，每条写清问题→怎么用→结果，并标明来源编号或“合成演练”"],
  "a2_triggers": ["A2 段：什么情况下应该调用这张卡，用用户会说的话描述"],
  "a2_not_for": ["A2 段：容易混淆但不该用这张卡的情况"],
  "e_inputs": ["E 段：执行需要的输入"],
  "e_steps": [{{"title": "步骤名", "detail": "具体怎么做", "check": "怎么判断这一步做对了"}}],
  "e_outputs": ["E 段：交付物"],
  "e_done_when": "完成标准",
  "boundaries": ["B 段：边界、失效条件、资料没覆盖的地方，2–5 条"]
}}"""


def assemble_prompt() -> str:
    return f"""你是 CNskill 的 Skill 编辑。请把需求计划、资料概览和能力卡组装成一个可以直接给 AI 助手使用的中文 Skill。

{AUTOMATION}

要求：
- description_zh 写清“什么时候调用、什么时候不调用”，用户可能说的关键词要出现，150–400 字。
- steps 是使用这个 Skill 的整体工作流，每步写清怎么做和怎么检查；需要某张能力卡时在 detail 里写出卡的 slug。
- prompt_system 是给 AI 助手的系统提示词；prompt_workflow 是分步工作流提示词。
- principles 是常驻原则，3–7 条，每条一句话。
- example_input / example_output 写一组完整示例，输出要真的按步骤做出来。
- permission_notes：计划里每个非 read_only 权限写一句为什么需要。

输出 JSON：
{{
  "name_zh": "", "description_zh": "",
  "triggers": [""], "not_for": [""], "scenarios": [""], "limits": [""], "principles": [""],
  "steps": [{{"title": "", "detail": "", "check": ""}}],
  "prompt_system": "", "prompt_workflow": "",
  "inputs": [{{"name": "英文字段名", "type": "string", "description": "中文说明", "required": true}}],
  "outputs": [{{"name": "英文字段名", "type": "string", "description": "中文说明", "required": true}}],
  "example_input": "", "example_output": "",
  "tags": [""], "permission_notes": {{}}
}}"""


def tests_prompt() -> str:
    return f"""{cangjie_doc('methodology/06-stage4-pressure-test.md')}

{AUTOMATION}

为这个 Skill 设计测试：
- should_trigger 4 条：用户会怎么说，表述要多样，不要照抄 description。
- should_not_trigger 3 条：和这个 Skill 相邻、容易误触发但不该触发的请求。
- output 5 条：真实任务输入（自带足够的材料），彼此的场景要明显不同，其中 1 条故意缺少关键信息，看它会不会先问而不是硬编。每条给出校验规则。must_include 里的每一项是答案里必须出现的词，可以用“|”写同义词，例如“竞争替代方案|替代方案”；只放真正关键、措辞稳定的短词（2–4 字，如“重复”“不一致”），不要放整句或带修饰的长词。

输出 JSON：
{{
  "cases": [
    {{"id": "t01", "name": "中文用例名", "kind": "should_trigger | should_not_trigger | output", "input": "",
      "must_include": [], "must_not_include": [], "rubric": "给裁判的中文评分要点（output 用例必填）"}}
  ]
}}"""


def trigger_prompt() -> str:
    return f"""你是 AI 助手的 Skill 路由器。下面列出可用的 Skill（名称和描述），请判断用户这句话应该调用哪一个；都不合适就选 none。

{AUTOMATION}

输出 JSON：{{"choice": "skill 名称或 none", "reason": "一句话"}}"""


def pick_prompt() -> str:
    return f"""按 Skill 说明里的路由规则，为用户任务选出回答前必须读的参考文件，最多 3 个，只能从可读文件里选。

{AUTOMATION}

输出 JSON：{{"files": ["references/..."]}}"""


def points_prompt() -> str:
    return f"""你负责核对一段回答有没有表达出指定的要点。措辞可以不同，但意思必须明确说到；含糊、相反或只是沾边都算没有。
每个判定为已表达的要点，必须从回答里逐字照抄一小段作为证据（4–80 字），程序会核对这段文字是否真的出现在回答里。

{AUTOMATION}

输出 JSON：{{"points": [{{"point": "要点原文", "expressed": true, "quote": "回答里的原句"}}]}}"""


def judge_prompt() -> str:
    return f"""你是严格的评审。根据评分要点，给 Skill 对一个任务的回答打 1–5 分：
5 完全满足要点且可直接使用；4 基本满足、小瑕疵；3 及格；2 缺关键内容；1 答非所问或有明显错误。

{AUTOMATION}

输出 JSON：{{"score": 1, "reason": "一句话"}}"""


def repair_prompt() -> str:
    return f"""这个 Skill 有测试没通过。找出 Skill 本身哪里写得不清楚或缺了什么，只改需要改的部分。

{AUTOMATION}

- 改的是通用规则，不是给某道题写答案：不得把测试里的公司名、数据或原话写进 Skill。
- 该触发没触发、不该触发却触发：改 description_zh、triggers、not_for。
- 回答漏了要点：改对应能力卡的步骤、完成标准，或整体工作流。
- 不得编造资料里没有的方法；不得为了通过而删掉边界。

输出 JSON（没改的字段不要输出）：
{{
  "analysis": "一两句话说明原因和改法",
  "spec": {{"description_zh": "", "triggers": [], "not_for": [], "principles": [], "steps": [{{"title": "", "detail": "", "check": ""}}], "prompt_system": "", "prompt_workflow": ""}},
  "cards": [{{"slug": "要改的卡", "a2_triggers": [], "a2_not_for": [], "e_inputs": [], "e_steps": [{{"title": "", "detail": "", "check": ""}}], "e_done_when": "", "boundaries": []}}]
}}
列表字段一旦输出就要给完整的新列表。"""


def compare_prompt() -> str:
    return f"""两位助手回答了同一个任务。请判断哪一个对用户更有用。

{AUTOMATION}

看：有没有真正完成任务、判断是否有依据、缺信息时有没有说明而不是编造、用户能不能直接照着做。
篇幅长、术语多、格式整齐都不加分。差不多就选 tie。

输出 JSON：{{"winner": "A | B | tie", "reason": "一句话"}}"""
