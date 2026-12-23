"""阶段 1.5：先合并同一方法，再过三关：来源、可执行、增益。最后由代码算去向，独立裁判抽查没通过的。"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..engine.gates import result, s15
from ..engine.roles import JudgeCase, PublicCase, author, judge, performer
from ..engine.runner import Context, Job
from ..engine.store import digest
from .base import HIGH, STYLE, MethodStage, corpus, data, slim, source_of, text_hash
from .s0_overview import brief, retold
from .s1_extract import LIMIT, methods, pool, requote

MAX_CHUNKS = 14
ASSIGN_BATCH = 30


class Method(BaseModel):
    title: str
    purpose: str


class MethodList(BaseModel):
    methods: list[Method] = Field(min_length=1)


class Assign(BaseModel):
    id: str
    unit: str = ""
    new_title: str = ""
    drop_reason: str = ""


class Assigns(BaseModel):
    assign: list[Assign]


class Pair(BaseModel):
    a: str
    b: str
    same_input: bool
    same_steps: bool
    same_output: bool


class Pairs(BaseModel):
    pairs: list[Pair]


class Deliver(BaseModel):
    id: str
    units: list[str] = []


class Delivers(BaseModel):
    tasks: list[Deliver]


class Part(BaseModel):
    text: str
    chunk_id: str
    quote: str


class Built(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str
    type: Literal["framework", "principle", "procedure", "calculation", "troubleshooting"]
    summary: str
    inputs: list[str] = []
    outputs: list[str] = []
    conditions: list[Part] = []
    steps: list[Part] = []
    judgement: list[Part] = []
    conflicts: list[str] = []
    not_executable: str = ""
    in_source: bool = True


class PartVerdict(BaseModel):
    id: str
    verdict: Literal["supported", "unsupported"]
    reason: str = ""


class V1Out(BaseModel):
    parts: list[PartVerdict]
    conflicts: list[str] = []


class Need(BaseModel):
    item: str
    explained: bool
    quote: str = ""


class Needs(BaseModel):
    needs: list[Need]


class CaseOut(BaseModel):
    input: str
    checks: list[str] = Field(min_length=2, max_length=5)


class CheckResult(BaseModel):
    n: int
    passed: bool
    reason: str = ""


class Invented(BaseModel):
    rule: str
    kind: Literal["applied", "rule"]
    needed: bool


class V2Out(BaseModel):
    results: list[CheckResult]
    invented: list[Invented] = []


class V3Out(BaseModel):
    benefit: Literal["fewer_omissions", "consistent_measure", "stable_delivery", "better_decision", "known_failure", "less_repetition", "none"]
    detail: str


class Topic(BaseModel):
    on_topic: bool
    reason: str


class Agree(BaseModel):
    agree: bool
    reason: str


METHODS = f"""看完全部候选，列出它们一共讲了哪几个方法。{STYLE}
- 一个方法 = 读者能独立做完的一件事，有自己的交付物。tasks 是全书任务清单，照着它来划分。
- 步骤、原则、检查点、注意事项不单独成方法，它们属于所在的那件事。
- 交付物不同的分开列。通常 10–25 个。
输出 JSON：{{"methods":[{{"title":"动词开头，不超过 20 字","purpose":"读者用它做成什么，交付什么"}}]}}"""

ASSIGN = f"""给每条候选找归属，逐条处理，每条都要写。{STYLE}
- 它能帮人做好哪个方法（是其中的步骤、原则、判断标准、提醒，或另一种说法），就把方法编号填进 unit。说法重复也要归进去，多一个出处就多一份依据。
- 讲的是一件能做的事，但没有合适的方法：unit 填 new，new_title 写方法名。
- 只有纯观点、和做事无关的，才在 drop_reason 写具体原因。
输出 JSON：{{"assign":[{{"id":"","unit":"U01","new_title":"","drop_reason":""}}]}}"""

PAIRS = """逐对比较，找出其实是同一个方法的。只列有可能重复的对，分别判断：需要的输入是否相同、步骤是否基本相同、交付物是否相同。一个是另一个的其中一步，不算相同。没有就返回空列表。
输出 JSON：{"pairs":[{"a":"U01","b":"U02","same_input":true,"same_steps":true,"same_output":false}]}"""

DELIVER = f"""逐项任务判断：照着哪个方法做完，就能直接交出这项任务的交付物？{STYLE}
- 只填真正交出这份东西的方法，通常 1 个，最多 3 个。只是相关、提供材料、是前一步或后一步的，不算。
- 没有这样的方法就留空，不要凑。每项任务都要写。
输出 JSON：{{"tasks":[{{"id":"task-01","units":["U01"]}}]}}"""

BUILD = f"""把同一个方法的多条候选，对照原文写成一份完整做法。{STYLE}
- conditions 适用条件和必需输入，steps 按顺序的具体动作，judgement 怎么判断做对了、怎么选择。
- 每一项都要附一句原文 quote 和它所在的 chunk_id。{LIMIT}
- text 只能写这句原文支持的内容。原文没有的步骤、数字、条件一律不加，哪怕你觉得应该有。
- 来源互相矛盾的写进 conflicts，写清两处编号。
- 原文只有观点、口号或名称，排不出具体动作的：steps 留空，在 not_executable 写原因。不要硬凑。
- in_source：原文有没有讲到这个方法说的事。候选的说法在原文里完全找不到，写 false。
inputs 只写用户必须自己提供、每次都不一样的信息，例如产品功能、客户情况；原文已经给出的概念、清单、标准和例子不算 inputs，不需要用户提供任何信息就写空列表。
输出 JSON：{{"title":"","type":"framework|principle|procedure|calculation|troubleshooting","summary":"做什么、交付什么","inputs":[""],"outputs":[""],"conditions":[{{"text":"","chunk_id":"S01-c001","quote":""}}],"steps":[...],"judgement":[...],"conflicts":[],"not_executable":"","in_source":true}}"""

V1 = f"""你是独立审核员，核对一份做法是不是忠实于原文。依据是原文，待评内容是逐项列出的做法。{STYLE}
逐项判断：意思在原文里就是 supported，概括和换说法都可以；加了原文没有的动作、数字、条件，或说反了，就是 unsupported，reason 写哪里不对。每一项都要判断。
conflicts：原文里对同一问题互相矛盾、又没有解释的地方，写清编号。正常的分情况讨论不算冲突。
输出 JSON：{{"parts":[{{"id":"s1","verdict":"supported","reason":""}}],"conflicts":[]}}"""

NEEDS = f"""你是独立审核员。依据是原文，待评内容是照原文整理的做法。只检查一件事：做法里要靠计算或查表才能得到的东西（公式、系数、指标、评分），原文有没有说清怎么得到。{STYLE}
- 逐个列出，每个一条。做法里没有这类东西就返回空列表。
- explained：原文给了算法、取值、来源或判断方法，写 true，并在 quote 逐字抄那一句。
- 原文只提到名字，没说怎么算、怎么取值，写 false。例如只说“用系数调整”“计算指标”。
- 由用户自己提供或自己决定的，例如数量、单价、名单、目标、能接受的上限、停止的条件，不列。靠人观察、比较或判断的，也不列。
输出 JSON：{{"needs":[{{"item":"","explained":true,"quote":""}}]}}"""

CASE = f"""为这个方法出一道练习。{STYLE}
- input：一个虚构但具体的情境，方法需要的输入都要给全，用用户说话的口吻，不提书名和方法名，也不要直接给出答案。领域要和书里的案例不同，但仍在适用范围内。
- checks：2–5 条验收点，每条都能对着交付物判断对错。写“结果应该是什么样”，例如哪一项该选、哪一项该排除、数值是多少，不要把方法步骤抄一遍问做没做。涉及计算的写出正确数值。验收点只能来自方法本身和 input。
输出 JSON：{{"input":"","checks":[""]}}"""

V2 = f"""你是独立审核员。依据里有方法、用户输入和验收点，待评内容是照着方法做出的结果。{STYLE}
- results：逐条判断验收点有没有达到。
- invented：执行者自己补造了哪些方法里没有写的规则（例如公式、判断标准、分支）。用户没给的业务信息、常识性的整理、换个说法或单位名称、常规操作方式、多给的建议和解释都不算。
  kind：applied 是把方法用到这个情境得出的具体答案、取值、分类或举例；rule 是方法没写、换个情境也必须知道的通用规则。
  needed：没有这条补造的规则，验收点就达不到，写 true；只是多说了几句，写 false。
输出 JSON：{{"results":[{{"n":1,"passed":true,"reason":""}}],"invented":[{{"rule":"","kind":"applied","needed":false}}]}}"""

V3 = f"""你是独立审核员。判断把这个方法固定下来，能给做事的人带来什么具体帮助。{STYLE}
benefit 选一个：fewer_omissions 减少遗漏，consistent_measure 统一口径，stable_delivery 稳定交付格式，better_decision 改善决策，known_failure 避开已知的错误，less_repetition 省去重复劳动，none 说不出具体帮助。
detail 写清减少哪种遗漏、统一哪个口径或避开哪种错误。普通但有用的检查表也算有帮助，不要求独创。只能说出“有帮助”“更清晰”这类空话的选 none。
输出 JSON：{{"benefit":"","detail":""}}"""

TOPIC = f"""你是独立审核员。依据是这份资料的主旨和要解决的问题，待评内容是从中整理出的一个方法。{STYLE}
判断它是不是在解决这个问题（包括准备、应用、检查、沟通这些前后环节）。只是作者顺带聊到的个人经历、择业、交友、创业感想，换到别的主题的书里也一样成立的，写 on_topic=false。
输出 JSON：{{"on_topic":true,"reason":""}}"""

REVIEW = f"""你是独立审核员，抽查有没有判错。依据是原文摘录和各项检查记录，待评内容是没有通过的方法和理由。{STYLE}
只有理由明显站不住时才写 agree=false，例如：说缺信息但原文里明明有；说不能执行但原文给了完整步骤。因为“只有转述”没通过的，除非作者自己的材料里明明讲过，否则同意。拿不准就同意。
输出 JSON：{{"agree":true,"reason":""}}"""

REVIEW_DROPS = f"""你是独立审核员，抽查被丢弃的候选。{STYLE}
依据是保留下来的方法清单，待评内容是被丢弃的候选和理由。只有某条明确写了能照着做的步骤或规则、又没有被任何保留的方法覆盖时，才写 agree=false，并在 reason 写出编号。拿不准就同意。
输出 JSON：{{"agree":true,"reason":""}}"""


class MergeStage(MethodStage):
    name, needs = "s15_merge", ("s0_read", "s0_tasks", "s1_extract", "s1_cover")

    def jobs(self, ctx):
        return [Job(key="merge", inputs={"candidates": digest(methods(ctx)), "tasks": brief(ctx)["tasks"]})]

    def work(self, ctx, job, feedback):
        cands = methods(ctx)
        row = lambda c: {"id": c["id"], "title": c["title"], "summary": slim(c["summary"], 160), "steps": len(c["steps"]), "tasks": c["task_ids"]}  # noqa: E731
        listed = author(ctx.llm, "s15_merge", METHODS, MethodList, facts={"tasks": job.inputs["tasks"]}, source=json.dumps([row(c) for c in cands.values()], ensure_ascii=False), feedback=feedback).methods
        units: dict[str, dict] = {f"U{n:02d}": {"id": f"U{n:02d}", "title": m.title, "purpose": m.purpose, "candidate_ids": []} for n, m in enumerate(listed, 1)}
        facts = {"methods": [{k: u[k] for k in ("id", "title", "purpose")} for u in units.values()]}
        free, dropped, fresh = dict.fromkeys(cands), [], {}

        def ask(ids: list[str]) -> list[Assign]:
            return author(ctx.llm, "s15_assign", ASSIGN, Assigns, facts=facts, source=json.dumps([row(cands[i]) for i in ids], ensure_ascii=False)).assign

        for _ in range(3):  # 小批逐条归属；漏答的下一轮再问，不静默丢弃
            left = list(free)
            groups = [left[i : i + ASSIGN_BATCH] for i in range(0, len(left), ASSIGN_BATCH)]
            with ThreadPoolExecutor(max_workers=max(1, ctx.concurrency)) as workers:
                answers = [a for g in workers.map(ask, groups) for a in g]
            for a in answers:
                if a.id not in free:
                    continue
                if a.unit in units:
                    units[a.unit]["candidate_ids"].append(a.id)
                elif a.unit == "new":
                    fresh.setdefault(a.new_title.strip() or cands[a.id]["title"], []).append(a.id)
                elif len(a.drop_reason.strip()) > 1:
                    dropped.append({"id": a.id, "reason": a.drop_reason})
                else:
                    continue
                del free[a.id]
        for title, ids in fresh.items():
            k = f"U{len(units) + 1:02d}"
            units[k] = {"id": k, "title": title, "purpose": cands[ids[0]]["summary"], "candidate_ids": ids}
        units = {k: u for k, u in units.items() if u["candidate_ids"]}  # 没有任何出处的方法名不留
        found = author(ctx.llm, "s15_pairs", PAIRS, Pairs, source=json.dumps([{**{k: u[k] for k in ("id", "title", "purpose")}, "points": [cands[i]["title"] for i in u["candidate_ids"]][:12]} for u in units.values()], ensure_ascii=False)).pairs
        pairs = [p.model_dump() for p in found if p.a in units and p.b in units and p.a != p.b]
        for p in pairs:  # 三样都相同的由代码合并，保留两边的全部出处
            if p["same_input"] and p["same_steps"] and p["same_output"] and p["a"] in units and p["b"] in units:
                units[p["a"]]["candidate_ids"] += units.pop(p["b"])["candidate_ids"]
        brief_units = [{k: u[k] for k in ("id", "title", "purpose")} for u in units.values()]
        rows: dict[str, list[str]] = {}
        for _ in range(2):
            rest = [t for t in job.inputs["tasks"] if t["id"] not in rows]
            if rest:
                got = author(ctx.llm, "s15_deliver", DELIVER, Delivers, facts={"methods": brief_units}, source=json.dumps(rest, ensure_ascii=False)).tasks
                rows |= {r.id: [k for k in r.units if k in units][:3] for r in got if r.id in {t["id"] for t in rest}}
        important = {t["id"] for t in ctx.require("s0_tasks")["tasks"].data["tasks"] if t["importance"] in HIGH}
        for t in job.inputs["tasks"]:  # 重要任务说没有方法时，单独再确认一次，免得一次问太多漏看
            if t["id"] in important and rows.get(t["id"]) == []:
                again = author(ctx.llm, "s15_deliver", DELIVER, Delivers, facts={"methods": brief_units}, source=json.dumps([t], ensure_ascii=False)).tasks
                rows[t["id"]] = [k for r in again if r.id == t["id"] for k in r.units if k in units][:3]
        for u in units.values():  # 沾边不算：只有能交出成果的方法才算覆盖了这项任务
            u["task_ids"] = sorted(t for t, ks in rows.items() if u["id"] in ks)
        return {"units": list(units.values()), "dropped": dropped, "pairs": pairs, "asked": sorted(rows)}

    def gate(self, ctx, artifacts):
        d = artifacts["merge"].data
        silent = [("merge", f"{t['id']} 没有判断由哪个方法完成") for t in brief(ctx)["tasks"] if t["id"] not in d["asked"]]
        return [s15.S15_01(d, methods(ctx)), result("S15-09", silent)]


def merged(ctx: Context) -> dict[str, dict]:
    return {u["id"]: u for u in ctx.require("s15_merge")["merge"].data["units"]}


def _chunks(ctx: Context, unit: dict) -> list:
    """这个方法所有出处所在的原文；太多时，优先取候选最集中的块。"""
    c, cands, count, second = corpus(ctx), pool(ctx), {}, retold(ctx)
    for i in unit["candidate_ids"]:
        count[cands[i]["chunk_id"]] = count.get(cands[i]["chunk_id"], 0) + 1 + 2 * bool(cands[i]["steps"])
    keep = set(sorted(count, key=lambda k: (source_of(k) in second, -count[k], k))[:MAX_CHUNKS])  # 作者自己说的优先
    return [x for x in c.chunks if x.id in keep]


class BuildStage(MethodStage):
    name, needs, exhausted, max_redo = "s15_build", ("s0_voices", "s1_extract", "s1_cover", "s15_merge"), "low", 1

    def jobs(self, ctx):
        return [Job(key=k, inputs={"unit": u, "text": text_hash(_chunks(ctx, u))}) for k, u in merged(ctx).items()]

    def work(self, ctx, job, feedback):
        chunks, second = _chunks(ctx, merged(ctx)[job.key]), retold(ctx)
        built = self._build(ctx, job.key, chunks, feedback)
        own = [x for x in chunks if x.source_id not in second]
        if own and s15.retold_only(built, second):  # 有作者原话却只引了转述：只给作者的材料，再整理一次
            again = self._build(ctx, job.key, own, feedback)
            built = again if again["steps"] else built
        return built

    def _build(self, ctx, key, chunks, feedback):
        unit, cands = merged(ctx)[key], pool(ctx)
        keep = ("id", "title", "summary", "steps", "missing_conditions", "formula", "units", "chunk_id")
        rows = [{k: cands[i][k] for k in keep if cands[i][k]} for i in unit["candidate_ids"]]
        built = author(ctx.llm, "s15_build", BUILD, Built, facts={"method": {k: unit[k] for k in ("title", "purpose")}, "candidates": rows}, source=corpus(ctx).render(chunks), feedback=feedback).model_dump()
        flat = [p for g in s15.GROUPS for p in built[g]]
        requote(ctx, flat, chunks, field="quote")
        c, no_source = corpus(ctx), []
        for g in s15.GROUPS:
            good = []
            for n, p in enumerate(built[g], 1):
                if c.locate(p["quote"], [p["chunk_id"]]) == p["chunk_id"]:
                    good.append({"id": f"{g[0]}{n}", **{k: p[k] for k in ("text", "chunk_id", "quote")}})
                else:
                    no_source.append(p["text"])
            built[g] = good
        if not built["steps"] and built["not_executable"].strip():  # 做不成动作的只留说明，不留凑出来的条件
            built["conditions"], built["judgement"] = [], []
        return {**built, "id": key, "candidate_ids": unit["candidate_ids"], "task_ids": unit["task_ids"], "no_source": no_source}

    def gate(self, ctx, artifacts):
        c = corpus(ctx)
        bad = [(k, f"{p['id']} 的引文和原文对不上") for k, a in artifacts.items() for p in s15.parts(a.data) if c.locate(p["quote"], [p["chunk_id"]]) != p["chunk_id"]]
        empty = [(k, "没有一项内容能在原文找到依据") for k, a in artifacts.items() if not s15.parts(a.data) and not a.data["not_executable"].strip()]
        return [result("S15-02", bad + empty)]


def method_text(unit: dict) -> str:
    """给执行者看的做法，不带原文、不带评语。"""
    names = {"conditions": "适用条件和输入", "steps": "步骤", "judgement": "判断标准"}
    blocks = [f"## {names[g]}\n" + "\n".join(f"{n}. {p['text']}" for n, p in enumerate(unit[g], 1)) for g in s15.GROUPS if unit[g]]
    return f"# {unit['title']}\n{unit['summary']}\n\n" + "\n\n".join(blocks) + "\n\n交付：" + "；".join(unit["outputs"])


class VerifyStage(MethodStage):
    name, needs, exhausted, max_redo = "s15_verify", ("s0_voices", "s0_read", "s1_extract", "s1_cover", "s15_merge", "s15_build"), "low", 1

    def jobs(self, ctx):
        # 带上版本号：方法退回重写过，就算内容没变也要重新验证
        about = {k: ctx.require("s0_read")["structure"].data[k] for k in ("thesis", "problem")}
        return [Job(key=k, inputs={"unit": a.data, "revision": a.revision, "about": about, "retold": sorted(retold(ctx))}) for k, a in ctx.require("s15_build").items()]

    def work(self, ctx, job, feedback):
        unit, j, c = job.inputs["unit"], ctx.judge_llm or ctx.llm, corpus(ctx)
        items = s15.parts(unit)
        cited = [x for x in c.chunks if x.id in {p["chunk_id"] for p in items}]
        found, conflicts = {}, []
        for _ in range(3):  # 裁判常常只查前几条：没查到的单独再问
            rest = [p for p in items if p["id"] not in found]
            if not rest:
                break
            listing = json.dumps([{"id": p["id"], "text": p["text"], "quote": p["quote"]} for p in rest], ensure_ascii=False)
            one = judge(j, "s15_v1", V1, JudgeCase(question=f"逐项核对，共 {len(rest)} 项，每项都要给结论。", material=c.render(cited), work=listing), V1Out)
            found |= {p.id: p for p in one.parts if p.id in {x["id"] for x in rest}}
            conflicts += one.conflicts
        names = {p["id"]: p["text"] for p in items}
        removed = [{"id": k, "text": names[k], "reason": p.reason or "原文里没有"} for k, p in found.items() if p.verdict == "unsupported"]
        v1 = {"judged": list(found), "removed": removed, "unsupported": [], "conflicts": list(dict.fromkeys(conflicts)), "missing": []}
        had_steps, unit = bool(unit["steps"]), s15.trim(unit, {"v1": v1})
        if had_steps and not unit["steps"]:  # 去掉之后一步都不剩，才算这个方法不成立
            v1["unsupported"] = [f"{r['text']}（{r['reason']}）" for r in removed]
        v1["retold"] = sorted({source_of(p["chunk_id"]) for p in unit["steps"]}) if s15.retold_only(unit, job.inputs["retold"]) else []
        if unit["steps"] and not v1["retold"]:
            asked = judge(j, "s15_needs", NEEDS, JudgeCase(question="逐个检查。", material=c.render(cited), work=method_text(unit)), Needs).needs
            v1["missing"] = [n.item for n in asked if not n.explained]
        v2: dict[str, Any] = {"skipped": True, "input": "", "checks": [], "attempt": "", "results": [], "missing_from_source": []}
        v3 = {"benefit": "none", "detail": ""}
        text = method_text(unit)
        if unit["steps"] and not unit["not_executable"] and not any(v1[k] for k in ("unsupported", "conflicts", "missing", "retold")):
            tries = [self._walk(ctx, text)]
            if not s15.walked(tries[0]):  # 一次没过可能是判断波动：再换两道新题，两次都过才算过
                tries += [self._walk(ctx, text) for _ in range(2)]
            v2 = {**next((t for t in tries if s15.walked(t) == s15.majority(tries)), tries[0]), "tries": tries}
            v3 = judge(j, "s15_v3", V3, JudgeCase(question="判断具体帮助。", work=text), V3Out).model_dump()
            if v3["benefit"] != "none" and not unit["task_ids"]:  # 清单外的方法，先看是不是题外话
                topic = judge(j, "s15_topic", TOPIC, JudgeCase(question="判断是不是题外话。", material=json.dumps(job.inputs["about"], ensure_ascii=False), work=text), Topic)
                if not topic.on_topic:
                    v3 = {"benefit": "none", "detail": f"和资料主题无关：{topic.reason}"}
        return {"v1": v1, "v2": v2, "v3": v3}

    def _walk(self, ctx: Context, text: str) -> dict:
        """出题 → 锁定题目和验收点 → 只看方法去做 → 独立检查。"""
        case = author(ctx.llm, "s15_case", CASE, CaseOut, source=text)
        locked = digest([case.input, case.checks])  # 先锁定，再演练
        attempt = performer(ctx.llm, "s15_perform", PublicCase(prompt=case.input, skill_files={"SKILL.md": text}))
        material = json.dumps({"方法": text, "用户输入": case.input, "验收点": [f"{n}. {x}" for n, x in enumerate(case.checks, 1)]}, ensure_ascii=False)
        results, invented = {}, []
        for _ in range(3):  # 同上：漏查的验收点单独再问
            rest = [n for n in range(1, len(case.checks) + 1) if n not in results]
            if not rest:
                break
            two = judge(ctx.judge_llm or ctx.llm, "s15_v2", V2, JudgeCase(question=f"对照验收点检查。这次要给结论的是第 {'、'.join(map(str, rest))} 条，每条都要写。", material=material, work=attempt), V2Out)
            results |= {r.n: r.model_dump() for r in two.results if r.n in rest}
            invented += [x.rule for x in two.invented if x.needed and x.kind == "rule"]
        return {"input": case.input, "checks": case.checks, "locked": locked, "attempt": attempt, "results": [results[n] for n in sorted(results)], "missing_from_source": list(dict.fromkeys(invented))}

    def gate(self, ctx, artifacts):
        units, d = data(ctx.require("s15_build")), data(artifacts)
        ds = {k: dict(zip(("decision", "reason"), s15.decide(s15.trim(units[k], v), v))) for k, v in d.items()}
        return [s15.S15_02(d, units), s15.S15_03(d, ds), s15.S15_04(d), s15.S15_05(d, ds), s15.S15_06(d, ds), s15.S15_12(ds, units, d, retold(ctx))]


def final_units(ctx: Context) -> dict[str, dict]:
    """验证后的做法：已去掉没有依据的句子。后面各阶段都从这里取。"""
    checks = data(ctx.require("s15_verify"))
    left = {k: s15.trim(u, checks.get(k)) for k, u in data(ctx.require("s15_build")).items()}
    return {k: {**u, "title": honest_title(u["title"], len(u["steps"]))} for k, u in left.items()}


COUNT = re.compile(r"([一二两三四五六七八九十]|\d+)(大|个|步|条|项|种)(?=\D)")


def honest_title(title: str, steps: int) -> str:
    """没有依据的内容删掉以后，标题里的“三大”“五步”可能已经不成立；和实际步骤数对不上就去掉。"""
    m = COUNT.search(title)
    if not m:
        return title
    n = int(m[1]) if m[1].isdigit() else {"两": 2}.get(m[1]) or "一二三四五六七八九十".index(m[1]) + 1
    return title if n == steps else title.replace(m[0], "", 1)


def decisions(ctx: Context) -> dict[str, dict]:
    """每个方法的去向。中途退回次数用完的，按待核查处理，写明原因。"""
    out = {}
    built, checks = final_units(ctx), data(ctx.require("s15_verify"))
    gaps = {g["key"]: g["reason"] for g in ctx.store.state(ctx.run_id).get("gaps", []) if g["stage"] in ("s15_build", "s15_verify")}
    for k in merged(ctx):
        if k in checks:
            decision, reason = s15.decide(built[k], checks[k])
        else:
            decision, reason = "needs_review", f"多次退回仍没过：{gaps.get(k, '没有结论')}"
        out[k] = {"decision": decision, "reason": reason}
    return out


class RecheckStage(MethodStage):
    """代替仓颉的第二次人工确认：抽查没通过的有没有判错。"""

    name, needs, exhausted, max_redo = "s15_review", ("s0_voices", "s1_extract", "s1_cover", "s15_merge", "s15_build", "s15_verify"), "low", 1

    def jobs(self, ctx):
        built, checks = final_units(ctx), data(ctx.require("s15_verify"))
        revision = {k: a.revision for k, a in ctx.require("s15_verify").items()}
        jobs = [Job(key=k, inputs={"decision": d, "unit": built[k], "check": checks[k], "revision": revision[k]}) for k, d in decisions(ctx).items() if d["decision"] != "verified" and k in checks]
        dropped = ctx.require("s15_merge")["merge"].data["dropped"]
        return jobs + ([Job(key="dropped", inputs={"dropped": dropped, "units": [{k: u[k] for k in ("title", "purpose")} for u in merged(ctx).values()]})] if dropped else [])

    def work(self, ctx, job, feedback):
        j, c, show = ctx.judge_llm or ctx.llm, corpus(ctx), lambda x: json.dumps(x, ensure_ascii=False)
        if job.key == "dropped":
            cands = pool(ctx)
            rows = [{**d, "title": cands[d["id"]]["title"], "summary": cands[d["id"]]["summary"], "steps": cands[d["id"]]["steps"]} for d in job.inputs["dropped"]]
            return judge(j, "s15_review:dropped", REVIEW_DROPS, JudgeCase(question="抽查丢弃的候选。", material=show(job.inputs["units"]), work=show(rows)), Agree).model_dump()
        unit, check = job.inputs["unit"], job.inputs["check"]
        material = c.render(_chunks(ctx, merged(ctx)[job.key])) + "\n\n检查记录：" + show({"v1": check["v1"], "v2": {k: check["v2"][k] for k in ("results", "missing_from_source")}, "v3": check["v3"]})
        return judge(j, "s15_review", REVIEW, JudgeCase(question="抽查这个去向。", material=material, work=show({"method": method_text(unit), **job.inputs["decision"]})), Agree).model_dump()

    def gate(self, ctx, artifacts):
        return [s15.S15_11(data(artifacts))]


class SettleStage(MethodStage):
    """纯代码：登记每条候选、每项任务的去向，不调用模型。"""

    name, max_redo = "s15_settle", 0
    needs = ("s0_tasks", "s1_extract", "s1_cover", "s15_merge", "s15_build", "s15_verify", "s15_review")

    def _tasks(self, ctx):
        return ctx.require("s0_tasks")["tasks"].data["tasks"]

    def jobs(self, ctx):
        h = digest([decisions(ctx), ctx.require("s15_merge")["merge"].data])
        return [Job(key=k, inputs={"all": h}) for k in ("ledger", "units", *(t["id"] for t in self._tasks(ctx)))]

    def work(self, ctx, job, feedback):
        ds, units = decisions(ctx), merged(ctx)
        if job.key == "units":
            return {"decisions": ds}
        if job.key == "ledger":
            where = {i: {"to": k, "reason": f"{ds[k]['decision']}：{ds[k]['reason']}"} for k, u in units.items() for i in u["candidate_ids"]}
            where |= {d["id"]: {"to": "rejected", "reason": d["reason"]} for d in ctx.require("s15_merge")["merge"].data["dropped"]}
            by_task = {t: k for k, u in units.items() if ds[k]["decision"] == "verified" for t in u["task_ids"]}
            for i, c in pool(ctx).items():  # 案例、反例、术语不单独成方法，作为材料留给后面写卡片
                if i not in where:
                    home = next((by_task[t] for t in c["task_ids"] if t in by_task), "book")
                    where[i] = {"to": home, "reason": "作为案例、反例或术语保留"}
            return {"candidates": where}
        mine = [k for k, u in units.items() if job.key in u["task_ids"]]
        for want in ("verified", "needs_review", "reference", "rejected"):
            hit = [k for k in mine if ds[k]["decision"] == want]
            if hit:
                return {"status": want, "units": hit, "reason": ds[hit[0]]["reason"]}
        return {"status": "gap", "units": [], "reason": "没有哪个方法能直接交出这份成果"}

    def severity(self, ctx, violation):
        return "high" if violation.rule_id == "S15-09" else "stop"

    def gate(self, ctx, artifacts):
        d = data(artifacts)
        tasks = [t for t in self._tasks(ctx) if t["id"] in d]
        ds = d["units"]["decisions"]
        return [s15.S15_07(final_units(ctx), data(ctx.require("s15_verify")), ds), s15.S15_08(d["ledger"], pool(ctx)), s15.S15_09({"tasks": d}, tasks), s15.S15_10(ds)]


STAGES = (MergeStage(), BuildStage(), VerifyStage(), RecheckStage(), SettleStage())
