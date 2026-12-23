"""试跑测试用例：触发用例看路由会不会选中本 Skill；输出用例按规则核对，并可用 LLM 裁判打分。"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

from ..llm import LLM, LLMError, ask_json
from ..prompts import compare_prompt, judge_prompt, pick_prompt, points_prompt, trigger_prompt

# 触发测试时和本 Skill 放在一起的干扰项
DISTRACTORS = {
    "meeting-notes": "把会议录音或文字整理成会议纪要、待办事项和决议。",
    "code-review": "审查代码改动，找出缺陷、安全问题和可读性问题。",
    "translate-polish": "中英互译，并按目标读者润色文字。",
    "data-charts": "根据表格数据选择合适的图表并生成可视化。",
    "email-writer": "撰写和回复工作邮件，调整语气与格式。",
    "travel-planner": "根据预算和时间规划旅行路线、住宿和交通。",
}


def _frontmatter(pkg: Path) -> dict:
    text = (pkg / "SKILL.md").read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    return yaml.safe_load(m.group(1)) if m else {}


def skill_system_prompt(pkg: Path) -> str:
    """试用和测试时使用的系统提示词：SKILL.md 正文 + prompt.md + steps.md。"""
    skill = (pkg / "SKILL.md").read_text(encoding="utf-8")
    body = re.sub(r"^---\n.*?\n---\n", "", skill, flags=re.S)
    prompt = (pkg / "prompt.md").read_text(encoding="utf-8")
    steps = (pkg / "steps.md").read_text(encoding="utf-8")
    return f"{prompt}\n\n# Skill 说明\n{body}\n\n# 执行计划\n{steps}\n\n用中文回答，按工作流程逐步完成，最后给出明确的结论或交付物。"


def _with_cards(pkg: Path, llm: LLM, body: str, user_input: str) -> str:
    """像真实使用时一样，先按说明里的路由挑出要读的能力卡，再把内容附上。"""
    files = sorted(p.relative_to(pkg).as_posix() for p in (pkg / "references").rglob("*.md"))
    if not files:
        return body
    data = ask_json(llm, "pick", pick_prompt(), f"Skill 说明：\n{body}\n\n可读文件：\n" + "\n".join(files) + f"\n\n用户任务：{user_input}", context={"files": files})
    wanted = data.get("files") if isinstance(data, dict) else None
    picked = [f for f in (wanted if isinstance(wanted, list) else []) if f in files][:3]  # 只读清单里的文件
    refs = "\n\n".join(f"# 参考文件 {f}\n{(pkg / f).read_text(encoding='utf-8')}" for f in picked)
    return f"{body}\n\n{refs}\n\n参考文件已附在上面。" if refs else body


def run_skill(pkg: Path, llm: LLM, user_input: str, task: str = "run") -> str:
    return llm.complete(task, _with_cards(pkg, llm, skill_system_prompt(pkg), user_input), user_input, context={"pkg": str(pkg), "input": user_input})


def try_run(pkg: Path, llm: LLM, user_input: str) -> str:
    """网页试用。生成的 Skill 用自带的提示词；人工收录的没有 prompt.md，直接用 SKILL.md 正文。"""
    if (pkg / "prompt.md").is_file():
        return run_skill(pkg, llm, user_input, task="try")
    body = re.sub(r"^---\n.*?\n---\n", "", (pkg / "SKILL.md").read_text(encoding="utf-8"), flags=re.S)
    system = _with_cards(pkg, llm, body, user_input) + "\n\n用中文回答，按说明完成任务，最后给出明确的结论或交付物。"
    return llm.complete("try", system, user_input, context={"pkg": str(pkg), "input": user_input})


def _includes(answer: str, item: str) -> bool:
    return any(alt.strip() and alt.strip().lower() in answer.lower() for alt in item.split("|"))


def _plain(text: str) -> str:
    return re.sub(r"[\s*_`#>|]", "", text)


def _expressed(llm: LLM, answer: str, missing: list[str]) -> dict[str, str]:
    """字面没命中的要点再按意思核对一次。模型必须给出证据原句，原句不在回答里就不算。"""
    data = ask_json(llm, "points", points_prompt(), f"要点（“|”两侧是同义词）：{json.dumps(missing, ensure_ascii=False)}\n\n回答：\n{answer}", context={"answer": answer, "missing": missing})
    found: dict[str, str] = {}
    for item in (data.get("points") if isinstance(data, dict) else None) or []:
        if not isinstance(item, dict) or item.get("expressed") is not True or item.get("point") not in missing:
            continue
        quote = str(item.get("quote", "")).strip()
        if len(_plain(quote)) >= 4 and _plain(quote) in _plain(answer):
            found[item["point"]] = quote[:80]
    return found


def run_tests(pkg: Path, llm: LLM, *, judge: bool = False, concurrency: int = 4, holdout: bool | None = None) -> dict:
    """holdout：None 跑全部；False 只跑返工时可见的题；True 只跑保留题。answers 是完整回答，不写进报告。"""
    fm = _frontmatter(pkg)
    name = fm.get("name", "skill")
    catalog = {name: fm.get("description", ""), **DISTRACTORS}
    catalog_text = "\n".join(f"- {k}：{v}" for k, v in catalog.items())
    cases = json.loads((pkg / "tests" / "cases.json").read_text(encoding="utf-8"))
    expected = json.loads((pkg / "tests" / "expected.json").read_text(encoding="utf-8"))
    if holdout is not None:
        cases = [c for c in cases if bool(expected.get(c["id"], {}).get("holdout")) == holdout]
    answers: dict[str, str] = {}

    def run_case(case: dict) -> dict:
        rule = expected.get(case["id"], {})
        result = {"id": case["id"], "name": case["name"], "kind": case["kind"], "passed": False, "detail": ""}
        if rule.get("holdout"):
            result["holdout"] = True
        try:
            if case["kind"] in ("should_trigger", "should_not_trigger"):
                data = ask_json(llm, "trigger", trigger_prompt(), f"可用 Skill：\n{catalog_text}\n\n用户说：{case['input']}", context={"skill": name, "catalog": catalog, "input": case["input"]})
                chose = str(data.get("choice", "none")).strip() == name
                want = case["kind"] == "should_trigger"
                result["passed"] = chose == want
                result["detail"] = f"路由选择：{data.get('choice')}（{data.get('reason', '')}）"
            else:
                answer = answers[case["id"]] = run_skill(pkg, llm, case["input"], task="test:output")
                missing = [x for x in rule.get("must_include", []) if not _includes(answer, x)]
                forbidden = [x for x in rule.get("must_not_include", []) if _includes(answer, x)]
                notes = []
                if missing:
                    found = _expressed(llm, answer, missing)
                    missing = [x for x in missing if x not in found]
                    notes += [f"按意思核对通过：{k}（原句：{v}）" for k, v in found.items()]
                result["passed"] = not missing and not forbidden
                if missing:
                    notes.append("缺少：" + "、".join(missing))
                if forbidden:
                    notes.append("出现了不该有的：" + "、".join(forbidden))
                if judge and rule.get("rubric"):
                    verdict = ask_json(llm, "judge", judge_prompt(), f"评分要点：{rule['rubric']}\n\n任务：{case['input']}\n\n回答：\n{answer}", context={"answer": answer, "rubric": rule["rubric"]})
                    score = float(verdict.get("score", 0))
                    result["judge_score"] = score
                    notes.append(f"裁判 {score:g} 分：{verdict.get('reason', '')}")
                    if score < 3:
                        result["passed"] = False
                result["detail"] = "；".join(notes) or "规则全部满足"
                result["answer_excerpt"] = answer[:400]
        except LLMError as exc:
            result["detail"] = f"运行出错：{exc}"
        return result

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        results = list(pool.map(run_case, cases))
    return {**summarize(results), "answers": answers}


def summarize(results: list[dict]) -> dict:
    scores = [r["judge_score"] for r in results if "judge_score" in r]
    return {
        "total": len(results),
        "passed": sum(r["passed"] for r in results),
        "results": results,
        "judge_score": round(sum(scores) / len(scores), 2) if scores else None,
    }


PLAIN_PROMPT = "你是一个能力很强的中文助手。认真完成用户的任务，最后给出明确的结论或交付物。"


def compare_with_plain(pkg: Path, llm: LLM, answers: dict[str, str], *, concurrency: int = 4) -> dict:
    """同一道题，不装 Skill 再答一遍，匿名对比。正反两种顺序各判一次，结论不一致就算差不多。"""
    cases = {c["id"]: c for c in json.loads((pkg / "tests" / "cases.json").read_text(encoding="utf-8"))}

    def judge(task: str, a: str, b: str) -> tuple[str, str]:
        data = ask_json(llm, "compare", compare_prompt(), f"任务：{task}\n\n【A 的回答】\n{a}\n\n【B 的回答】\n{b}", context={"a": a, "b": b})
        return str(data.get("winner", "tie")).strip().upper(), str(data.get("reason", ""))

    def run(cid: str) -> dict | None:
        task, with_skill = cases[cid]["input"], answers[cid]
        try:
            plain = llm.complete("plain", PLAIN_PROMPT, task, context={"input": task})
            first, why = judge(task, with_skill, plain)
            second, _ = judge(task, plain, with_skill)
        except LLMError:
            return None
        outcome = "better" if (first, second) == ("A", "B") else "worse" if (first, second) == ("B", "A") else "same"
        return {"id": cid, "name": cases[cid]["name"], "outcome": outcome, "reason": why if outcome != "same" else "两种顺序的判断不一致，或认为差不多", "plain_excerpt": plain[:400]}

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        items = [r for r in pool.map(run, sorted(answers)) if r]
    return {"better": sum(r["outcome"] == "better" for r in items), "same": sum(r["outcome"] == "same" for r in items), "worse": sum(r["outcome"] == "worse" for r in items), "skipped": len(answers) - len(items), "items": items}
