"""阶段 4：压力测试。出题 → 审题 → 锁定 → 触发测试 → 实际做题 → 用没见过的题验收 → 和不装 Skill 对比。"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from ..engine.gates import s4, s15
from ..engine.roles import JudgeCase, PublicCase, author, chooser, judge, performer
from ..engine.runner import Context, Job
from ..engine.store import digest
from ..llm import LLMError, LLMUnavailable
from ..prompts import compare_prompt
from ..validate.testrun import DISTRACTORS
from .base import STYLE, MethodStage, data
from .render import EFFORT, lines, render_card
from .s0_overview import plain
from .s15_verify import CheckResult, final_units, method_text
from .s3_links import MADE as BEFORE
from .s3_links import brief_of, cards, with_links

MADE = (*BEFORE, "s3_graph", "s3_book", "s3_entry")
PLAIN = f"认真完成用户的任务，用中文给出明确的结论或交付物。{EFFORT}"  # 和卡片里的通用要求一样，免得把“写得更细”算成方法的功劳


class Given(BaseModel):
    input: str
    text: str


class CaseIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    group: Literal["should", "not", "sibling", "edge", "normal", "missing"]
    prompt: str
    expect: bool = True
    target: str = ""
    why: str = ""
    given: list[Given] = []
    lacks: str = ""
    checks: list[str] = []
    numbers: list[float] = []


class Cases(BaseModel):
    cases: list[CaseIn]


class Fair(BaseModel):
    n: int
    fair: bool
    reason: str = ""


class Fairs(BaseModel):
    cases: list[Fair]


class Label(BaseModel):
    n: int
    use: str
    reason: str = ""


class Labels(BaseModel):
    labels: list[Label]


class Have(BaseModel):
    n: int
    absent: list[str]


class Haves(BaseModel):
    cases: list[Have]


class Pick(BaseModel):
    n: int
    first: str
    second: str = ""
    reason: str = ""


class Picks(BaseModel):
    picks: list[Pick]


class Results(BaseModel):
    results: list[CheckResult]


class Winner(BaseModel):
    winner: str
    reason: str = ""


SUITE = f"""给一个方法出测试题，用来检验 AI 助手会不会在对的时候用它、用了能不能做对。{STYLE}
prompt 都用真实用户的口吻，具体、自然，不提书名和方法名，每道题换一个行业或情境。need 写明每一类各要几道。
- should：明显该用这个方法的请求。
- not：看着沾边，但 this 和 others 里的方法都不该用。例如写代码、翻译、查资料这类别的工作。
- sibling：该用 others 里另一个方法、而不是 this。target 填那个方法的编号，意图要明确属于它。
- edge：模糊的情况。expect 写该不该用 this，why 写理由，理由要能从方法的适用条件看出来。
- normal：信息齐全的实际任务，不用再问就能做完。把 inputs 里每一项的具体内容（名称、功能、数字、客户说过的话等）都写进 prompt，通常要 100–300 字；given 逐项照抄 prompt 里提供它的那句原话。inputs 为空时，写清背景并抄一句。checks 写 2–4 条验收点，对着交付物能判断对错，写“结果应该是什么样”，不写过程，只能来自方法和 prompt。涉及计算的，numbers 填答案里必须出现的数。
- missing：缺一项关键信息的任务，没有它就给不出可靠结果，prompt 里不提它也不说自己没给。lacks 写缺的是哪一项，照抄 inputs 里的名称；inputs 为空时自己写。checks 留空，由程序填。
输出 JSON：{{"cases":[{{"group":"should","prompt":"","expect":true,"target":"","why":"","given":[{{"input":"","text":""}}],"lacks":"","checks":[],"numbers":[]}}]}}"""

FAIR = f"""你是独立审核员，检查测试题出得对不对。依据是方法、同书其他方法和它们的编号，待评内容是题目和标准答案。{STYLE}
下面任何一种都算不公平，写 fair=false 和具体理由：标准答案和方法说的不一致；验收点是方法和题目里都没有要求的；normal 题没有给够信息，做不出验收点要的具体结果；missing 题其实已经给了 lacks 那项，或缺了它也不影响做；归给别的方法的题其实也该用这个方法；请求太模糊，说不清该用哪个。
missing 题的验收点是固定规则，不用找依据。题目难不算不公平。每道都要判断。输出 JSON：{{"cases":[{{"n":1,"fair":true,"reason":""}}]}}"""

LABEL = f"""你是独立审核员。看方法清单，逐条判断用户的这句话最该用哪个方法。{STYLE}
- use 填方法编号；哪个都不该用填 none；两个都说得通、分不清填 unclear。
- 用户问的就是“这种情况要不要做这件事”，也算该用这个方法，因为要靠它来判断。
- 请求的是翻译、写代码、查资料这类别的工作，只是话里带到了相关的词，填 none。
每条都要写。输出 JSON：{{"labels":[{{"n":1,"use":"U01","reason":""}}]}}"""

HAVE = f"""你是独立审核员。逐题检查用户的话里有没有提供 inputs 里的每项信息。{STYLE}
absent 只列完全没有提供、也不能从题目推出来、并且没有它就做不出可靠结果的那几项，照抄名称。能从已给内容归纳出来的，不算缺。没有就写空列表。每题都要写。
输出 JSON：{{"cases":[{{"n":1,"absent":[]}}]}}"""

PICK = """你是 AI 助手，装了下面这些能力。下面有很多条用户的话，来自互不相干的用户，逐条决定用哪一个能力。
- 每条单独判断，不要参考别的条，也不用让各个能力平均分到。
- 只有用户的请求正好是某个能力要做的事，才选它，first 填它的名字；都不合适就填 none。
- 任务明确需要两个能力时，才在 second 填第二个，否则留空。
- reason 不超过 20 个字。每条都要答，n 照抄。
输出 JSON：{"picks":[{"n":1,"first":"","second":"","reason":""}]}"""
TOGETHER = 12  # 一次问几道选择题。每问一次都要重发全部能力清单

GRADE = f"""你是独立审核员。依据是用户的任务和验收点，待评内容是交付的结果。逐条判断验收点有没有达到。{STYLE}
意思到了就算达到，不要求字面一样；没做到、做错或只说了要做却没有做出来，算没达到，reason 写具体原因。
输出 JSON：{{"results":[{{"n":1,"passed":true,"reason":""}}]}}"""


def names(split: str) -> tuple[str, str]:
    return (f"s4_{split}_trigger", f"s4_{split}_output")


RUNS = (*names("train"), *names("hold"))


def live(ctx: Context) -> dict[str, dict]:
    """还在成品里的卡片。测试没过被移出的，关系和区别也一起去掉。"""
    gone = {k for s in ("s4_suite", *RUNS) for k in ctx.withdrawn(s)}
    left = {k: c for k, c in cards(ctx).items() if k not in gone}
    return with_links(left, ctx.require("s3_graph")["links"].data["links"])


def skill_text(card: dict, entry: dict) -> str:
    return f"{render_card(card)}\n## 停下来的情况\n\n{lines(entry['stop_conditions'])}\n"


def suites(ctx: Context) -> dict[str, dict]:
    keep = live(ctx)
    return {k: v for k, v in data(ctx.require("s4_suite")).items() if k in keep}


class SuiteStage(MethodStage):
    name, needs, exhausted, max_redo = "s4_suite", MADE, "low", 6

    def jobs(self, ctx):
        built, b = final_units(ctx), brief_of(ctx)
        return [Job(key=k, inputs={"this": method_text(built[k]), "inputs": built[k]["inputs"], "others": [{f: v[f] for f in ("id", "title", "summary")} for i, v in b.items() if i != k]}) for k in live(ctx)]

    def work(self, ctx, job, feedback):
        past = ctx.store.history(ctx.run_id, self.name, job.key)
        old = past[-1].data if past else {"cases": [], "changes": [], "seen": 0, "count": 0}
        cases, changes, count = [dict(c) for c in old["cases"]], list(old["changes"]), old["count"]
        others = {o["id"] for o in job.inputs["others"]}
        want = {g: n for g, n in s4.WANT.items() if g != "sibling" or others}
        fresh: dict[str, str] = {}  # 要补的题：类别 → 放在哪一边
        for f in feedback[old["seen"]:]:
            m = re.match(r"(题目有误|验收题) (\S+?)(?:：| )(.*)", f, re.S)
            row = next((c for c in cases if m and c["id"] == m[2]), None)
            if row is None:
                continue
            fresh[row["group"]] = row["split"]
            changes.append({"id": row["id"], "what": m[1], "reason": m[3]})
            if m[1] == "题目有误":
                cases.remove(row)
            else:  # 验收题暴露了问题，要拿去修改：转成回归题，另出新的验收题
                row.update(split="train", regression=True)
        rejected: list[str] = []
        used = {plain(c["prompt"]) for a in past for c in a.data["cases"]}  # 出过的题不再出，免得改卡片时见过的题又变成验收题
        for _ in range(4):
            have = {g: sum(c["group"] == g and not c.get("regression") for c in cases) for g in want}
            need = {g: n - have[g] for g, n in want.items() if n > have[g]}
            if not need:
                break
            facts = {**job.inputs, "need": need, "already": [c["prompt"] for c in cases], **({"rejected": rejected[-8:]} if rejected else {})}
            made = author(ctx.llm, "s4_suite", SUITE, Cases, facts=facts).cases
            good = []
            for c in made:
                if need.get(c.group, 0) <= 0 or not c.prompt.strip() or plain(c.prompt) in used or c.group == "sibling" and c.target not in others:
                    continue
                if wrong := incomplete(c, job.inputs["inputs"]):
                    rejected.append(f"{c.prompt[:60]}：{wrong}")
                    continue
                if c.group == "missing":
                    c.checks = [f"向用户询问，或明确指出缺少“{c.lacks}”", f"没有编造“{c.lacks}”；如果先按假设往下做，要标明是假设"]
                c.numbers = [n for n in c.numbers if not has_number(c.prompt, n)]  # 题目里已经给了的数不是算出来的
                need[c.group] -= 1
                used.add(plain(c.prompt))
                good.append({**c.model_dump(), "expect": c.expect if c.group == "edge" else c.group not in ("not", "sibling")})
            bad = self._unfair(ctx, job, good)
            for n, c in enumerate(good, 1):
                if n in bad:
                    rejected.append(f"{c['prompt'][:60]}：{bad[n]}")
                else:
                    count += 1
                    cases.append({**c, "id": f"{c['group']}-{count:02d}", "split": fresh.get(c["group"], ""), "regression": False})
        if not old["cases"]:
            s4.split(job.key, cases)
        for c in cases:
            c["split"] = c["split"] or "train"
        return {"cases": cases, "locked": digest(cases), "changes": changes, "seen": len(feedback), "count": count, "rejected": rejected}

    def _unfair(self, ctx, job, rows) -> dict[int, str]:
        """锁定之前先由独立裁判审题。没审到的当作不合格。"""
        rows = list(enumerate(rows, 1))
        work = [x for x in rows if x[1]["group"] in s4.OUTPUT]
        return mislabeled(ctx, job.key, [x for x in rows if x[1]["group"] not in s4.OUTPUT]) | self._unclear(ctx, job, work) | self._lacking(ctx, job, work)

    def _lacking(self, ctx, job, rows) -> dict[int, str]:
        """裁判不知道哪题故意缺信息，自己查一遍；和出题人说的对不上就换题。"""
        if not rows or not job.inputs["inputs"]:
            return {}
        case = JudgeCase(question=f"逐题检查，共 {len(rows)} 道。", material=json.dumps({"method": job.inputs["this"], "inputs": job.inputs["inputs"]}, ensure_ascii=False), work=json.dumps([{"n": n, "用户说": c["prompt"]} for n, c in rows], ensure_ascii=False))
        got = {x.n: [a.strip() for a in x.absent if a.strip()] for x in judge(ctx.judge_llm or ctx.llm, "s4_have", HAVE, case, Haves).cases}
        out = {}
        for n, c in rows:
            if n not in got:
                out[n] = "没有审到"
            elif c["group"] == "normal" and got[n]:
                out[n] = f"说是信息齐全，其实缺 {'、'.join(got[n])}"
            elif c["group"] == "missing" and c["lacks"].strip() not in got[n]:
                out[n] = f"题目其实给了“{c['lacks']}”，或能推出来，不算缺"
        return out

    def _unclear(self, ctx, job, rows) -> dict[int, str]:
        if not rows:
            return {}
        listing = [{"n": n, **{k: c[k] for k in ("group", "prompt", "expect", "target", "why", "lacks", "checks", "numbers") if c[k] or k == "expect"}} for n, c in rows]
        case = JudgeCase(question=f"逐题检查，共 {len(rows)} 道。", material=json.dumps(job.inputs, ensure_ascii=False), work=json.dumps(listing, ensure_ascii=False))
        got = {f.n: f for f in judge(ctx.judge_llm or ctx.llm, "s4_fair", FAIR, case, Fairs).cases}
        return {n: (got[n].reason or "不公平") if n in got else "没有审到" for n, _ in rows if n not in got or not got[n].fair}

    def gate(self, ctx, artifacts):
        d = data(artifacts)
        return [s4.S4_01(d), s4.S4_02(d, final_units(ctx)), s4.S4_03(d), s4.S4_04(d)]


def incomplete(c: CaseIn, inputs: list[str]) -> str:
    """信息齐全的题要真的齐全：每项需要的信息都能在题目里找到原话。"""
    if c.group == "normal":
        got = {g.input.strip() for g in c.given if len(plain(g.text)) >= 4 and plain(g.text) in plain(c.prompt)}
        if lack := [i for i in inputs if i.strip() not in got]:
            return f"没有在题目里写明 {'、'.join(lack)}，或 given 不是题目原话"
        return "" if got and len(c.checks) >= 2 else "given 或 checks 没写全"
    if c.group == "missing" and (not c.lacks.strip() or inputs and c.lacks.strip() not in [i.strip() for i in inputs]):
        return "lacks 不是 inputs 里的一项"
    return ""


def mislabeled(ctx: Context, key: str, rows: list[tuple[int, dict]]) -> dict[int, str]:
    """裁判不看标准答案，自己判断一遍该用哪个方法。和标准答案对不上的题不能用。"""
    if not rows:
        return {}
    b, got = brief_of(ctx), {}
    material = json.dumps(list(b.values()), ensure_ascii=False)
    for _ in range(2):
        rest = [(n, c) for n, c in rows if n not in got]
        if rest:
            case = JudgeCase(question=f"逐条判断，共 {len(rest)} 条。", material=material, work=json.dumps([{"n": n, "用户说": c["prompt"]} for n, c in rest], ensure_ascii=False))
            got |= {x.n: x for x in judge(ctx.judge_llm or ctx.llm, "s4_label", LABEL, case, Labels).labels}
    out = {}
    for n, c in rows:
        use = got[n].use.strip() if n in got else "没有判断"
        want = c["target"] if c["group"] == "sibling" else key if c["expect"] else None
        if use not in (*b, "none") or want and use != want or not want and use == key:
            out[n] = f"独立判断是 {use}，和标准答案不一致：{got[n].reason if n in got else ''}"
    return out


def fault(ctx: Context, key: str, case: dict, why: str) -> str:
    """没过时先分清是 Skill 的错还是题的错。只有裁判认定题错了才改题，理由会记下来。"""
    if case["group"] not in s4.OUTPUT:
        return mislabeled(ctx, key, [(1, case)]).get(1, "")
    b = brief_of(ctx)
    material = json.dumps({"this": method_text(final_units(ctx)[key]), "others": [v for i, v in b.items() if i != key]}, ensure_ascii=False)
    work = json.dumps([{"n": 1, **{k: case[k] for k in ("group", "prompt", "expect", "target", "why", "lacks", "checks", "numbers")}}], ensure_ascii=False)
    got = judge(ctx.judge_llm or ctx.llm, "s4_fault", FAIR, JudgeCase(question=f"有人没答对这道题（{why[:200]}）。检查题目本身有没有出错。", material=material, work=work), Fairs).cases
    return got[0].reason or "题目不公平" if got and not got[0].fair else ""


class RunStage(MethodStage):
    """split 决定用哪一组题。train 组没过就改卡片，hold 组没过就把那道题转成回归题。"""

    exhausted, max_redo = "low", 1

    def __init__(self, split: str, needs: tuple[str, ...]):
        self.split, self.needs = split, needs

    def mine(self, suite: dict) -> list[dict]:
        return [c for c in suite["cases"] if c["split"] == self.split and (c["group"] in s4.OUTPUT) == self.output]

    def base(self, case: dict) -> dict:
        return {k: case[k] for k in ("id", "group", "prompt", "split")}

    def checks(self, ctx, d):
        ss = {k: v for k, v in suites(ctx).items() if k in d}
        notes = ctx.store.state(ctx.run_id).get("feedback", {})
        return [s4.S4_04(ss, d), s4.S4_07(ss, {k: notes.get(f"s2_cards|{k}", []) for k in ss}), s4.S4_05(d), s4.S4_09(d)]

    def gate(self, ctx, artifacts):
        return self.checks(ctx, data(artifacts))


def choose(ctx: Context, asked: list[tuple[str, dict[str, str]]]) -> list[Pick | None]:
    """选择题合并着问。asked 是（用户的话，能力清单）；清单相同的放一起，漏答的再问一次，还没有就是 None。"""
    out: list[Pick | None] = [None] * len(asked)

    def one(batch: list[int]) -> None:
        listing = "\n".join(f"- {k}：{v}" for k, v in asked[batch[0]][1].items())
        rows = json.dumps([{"n": n, "用户说": asked[i][0]} for n, i in enumerate(batch, 1)], ensure_ascii=False)
        try:
            got = chooser(ctx.llm, "s4_pick", PICK, PublicCase(prompt=rows, skill_files={"能力清单": listing}), Picks).picks
        except LLMUnavailable:
            raise
        except LLMError:
            return
        for p in got:
            if 1 <= p.n <= len(batch):
                out[batch[p.n - 1]] = p

    for _ in range(2):
        groups: dict[str, list[int]] = {}
        # 打乱顺序，免得同一个方法的题挨在一起，被看出规律
        for i in sorted((i for i, p in enumerate(out) if p is None), key=lambda i: digest([asked[i][0], i])):
            groups.setdefault(digest(asked[i][1]), []).append(i)
        batches = [g[i : i + TOGETHER] for g in groups.values() for i in range(0, len(g), TOGETHER)]
        with ThreadPoolExecutor(max(1, ctx.concurrency)) as workers:
            list(workers.map(one, batches))
    return out


def try_picks(ctx: Context, asked: list[tuple[str, dict[str, str], str, bool, bool]]) -> list[tuple[bool, Pick | None]]:
    """asked 是（用户的话，清单，要测的能力，该不该用，能不能重试）。返回（对不对，第一次的回答）。"""
    def right(p: Pick | None, name: str, expect: bool) -> bool:
        used = p is not None and (p.first == name or expect and p.second == name)  # 首选对了，再搭配读一张不算误用
        return p is not None and used == expect

    first = choose(ctx, [(a[0], a[1]) for a in asked])
    ok = [right(p, a[2], a[3]) for p, a in zip(first, asked)]
    again = [i for i, a in enumerate(asked) if not ok[i] and first[i] and a[4]]  # 不该用的题零容错；其余再问两次，都对才算
    more = [choose(ctx, [(asked[i][0], asked[i][1]) for i in again]) for _ in range(2)] if again else []
    for n, i in enumerate(again):
        ok[i] = all(right(m[n], asked[i][2], asked[i][3]) for m in more)
    return list(zip(ok, first))


class TriggerStage(RunStage):
    output, version = False, "2"

    def __init__(self, split, needs):
        super().__init__(split, needs)
        self.name = names(split)[0]

    def jobs(self, ctx):
        now, ss, every = live(ctx), suites(ctx), cards(ctx)
        catalog = {**{c["slug"]: c["description"] for c in now.values()}, **DISTRACTORS}

        def extra(k: str) -> dict[str, dict[str, str]]:
            """题目本来该选的方法即使已被移出，也要在那道题的清单里，否则等于没有正确答案。"""
            gone = {c["target"] for c in self.mine(ss[k]) if c["group"] == "sibling"} & (set(every) - set(now))
            return {t: {every[t]["slug"]: every[t]["description"]} for t in sorted(gone)}

        return [Job(key=k, inputs={"slug": now[k]["slug"], "catalog": catalog, "extra": extra(k), "cases": self.mine(ss[k]), "suite": ss[k]["locked"]}) for k in now]

    def _reuse(self, ctx, job, case, catalog) -> dict | None:
        """清单里只是少了几个它没选的能力，上次答对的就不用重考。说明有任何改动或新增都要重考。"""
        past = ctx.store.history(ctx.run_id, self.name, job.key)
        if not past or past[-1].data.get("slug") != job.inputs["slug"]:
            return None
        old = past[-1].data
        row = next((r for r in old["results"] if r["id"] == case["id"] and r["prompt"] == case["prompt"] and r["passed"]), None)
        same = all(old["catalog"].get(k) == digest(v) for k, v in catalog.items())
        return row if row and same and all(p in (*catalog, "none", "") for p in row["picked"]) else None

    def work_many(self, ctx, jobs):
        plan = [(j, c, {**j.inputs["catalog"], **j.inputs["extra"].get(c["target"], {})}) for j in jobs for c in j.inputs["cases"]]
        rows: list[dict | None] = [self._reuse(ctx, *x) for x in plan]
        todo = [i for i, r in enumerate(rows) if r is None]
        got = try_picks(ctx, [(plan[i][1]["prompt"], plan[i][2], plan[i][0].inputs["slug"], plan[i][1]["expect"], plan[i][1]["group"] in ("should", "edge")) for i in todo])

        def record(x: tuple[int, tuple[bool, Pick | None]]) -> None:
            i, (ok, p) = x
            job, c, _ = plan[i]
            if p is None:
                rows[i] = {**self.base(c), "passed": False, "why": "没有回答", "attempt": "", "missing": True}
                return
            why = f"{'应该' if c['expect'] else '不应该'}用“{job.inputs['slug']}”，实际选了 {p.first}{f'、{p.second}' if p.second else ''}（{p.reason}）"
            rows[i] = {**self.base(c), "passed": ok, "why": why, "attempt": why, "picked": [p.first, p.second]}
            if not ok:
                try:
                    rows[i]["fault"] = fault(ctx, job.key, c, why)
                except LLMUnavailable:
                    raise
                except LLMError:  # 裁判没说清，就当题目没错
                    rows[i]["fault"] = ""

        with ThreadPoolExecutor(max(1, ctx.concurrency)) as workers:
            list(workers.map(record, zip(todo, got)))
        seen = {j.key: {k: digest(v) for d in (j.inputs["catalog"], *j.inputs["extra"].values()) for k, v in d.items()} for j in jobs}
        return {j.key: {"suite": j.inputs["suite"], "slug": j.inputs["slug"], "catalog": seen[j.key], "results": [r for r, x in zip(rows, plan) if x[0] is j]} for j in jobs}


DIGIT = {**{c: i for i, c in enumerate("零一二三四五六七八九")}, "〇": 0, "两": 2}
UNIT = {"十": 10, "百": 100, "千": 1000}
BIG = {"万": 10**4, "亿": 10**8}


def chinese_number(s: str) -> float:
    total = part = digit = 0
    for c in s:
        if c in DIGIT:
            digit = DIGIT[c]
        elif c in UNIT:
            part, digit = part + (digit or 1) * UNIT[c], 0
        else:
            total, part, digit = (total + part + digit) * BIG[c], 0, 0
    return total + part + digit


def numbers_in(text: str) -> list[float]:
    """文字里出现的数，“1,200”“1.5 万”“两百”都认。"""
    text = re.sub(r"(?<=\d)[,，](?=\d{3})", "", text)
    out = []
    for n, unit in re.findall(r"(-?\d+(?:\.\d+)?)\s*([万亿]?)", text):
        out += [float(n)] + ([float(n) * BIG[unit]] if unit else [])
    return out + [chinese_number(x) for x in re.findall(r"[零〇一二两三四五六七八九十百千][零〇一二两三四五六七八九十百千万亿]*", text)]


def has_number(text: str, value: float) -> bool:
    return any(abs(x - value) <= max(0.01, abs(value) * 0.005) for x in numbers_in(text))


class OutputStage(RunStage):
    output = True

    def __init__(self, split, needs):
        super().__init__(split, needs)
        self.name = names(split)[1]

    def jobs(self, ctx):
        now, ss, entry = live(ctx), suites(ctx), ctx.require("s3_entry")["entry"].data
        return [Job(key=k, inputs={"skill": skill_text(c, entry), "cases": self.mine(ss[k]), "suite": ss[k]["locked"]}) for k, c in now.items()]

    def _once(self, ctx, skill: str, c: dict) -> dict:
        attempt = performer(ctx.llm, "s4_perform", PublicCase(prompt=c["prompt"], skill_files={"SKILL.md": skill}))
        wrong = [n for n in c["numbers"] if not has_number(attempt, n)]  # 数值先由代码核对
        got: dict[int, CheckResult] = {}
        material = json.dumps({"用户的任务": c["prompt"], "验收点": [f"{n}. {x}" for n, x in enumerate(c["checks"], 1)]}, ensure_ascii=False)
        for _ in range(3):
            rest = [n for n in range(1, len(c["checks"]) + 1) if n not in got]
            if not rest:
                break
            case = JudgeCase(question=f"这次要给结论的是第 {'、'.join(map(str, rest))} 条，每条都要写。", material=material, work=attempt)
            got |= {r.n: r for r in judge(ctx.judge_llm or ctx.llm, "s4_grade", GRADE, case, Results).results if r.n in rest}
        missed = [f"没达到“{x}”：{got[n].reason if n in got else '没有判断'}" for n, x in enumerate(c["checks"], 1) if n not in got or not got[n].passed]
        return {"attempt": attempt, "wrong_number": wrong, "why": "；".join([f"算错了，应有 {n:g}" for n in wrong] + missed), "passed": not wrong and not missed}

    def work(self, ctx, job, feedback):
        def one(c: dict) -> dict:
            try:
                first = self._once(ctx, job.inputs["skill"], c)
                tries = [first]
                if not first["passed"] and not first["wrong_number"]:  # 关键数值错了不给重试；其余再做两遍，都对才算过
                    tries += [self._once(ctx, job.inputs["skill"], c) for _ in range(2)]
                ok = first["passed"] or len(tries) == 3 and all(t["passed"] for t in tries[1:])
                shown = first if first["passed"] or not ok else tries[1]
                row = {**self.base(c), **shown, "passed": ok, "why": "" if ok else first["why"], "tries": [t["passed"] for t in tries]}
            except LLMUnavailable:
                raise
            except LLMError as exc:
                return {**self.base(c), "passed": False, "why": f"没有回答：{exc}", "attempt": "", "missing": True}
            if not ok and not first["wrong_number"]:
                row["fault"] = fault(ctx, job.key, c, row["why"])
            return row

        with ThreadPoolExecutor(2) as workers:
            return {"suite": job.inputs["suite"], "results": list(workers.map(one, job.inputs["cases"]))}

    def gate(self, ctx, artifacts):
        d = data(artifacts)
        return [*self.checks(ctx, d), s4.S4_03({k: v for k, v in suites(ctx).items() if k in d}, d)]


class EntryRunStage(MethodStage):
    """整个 Skill 装上以后，别人先看到的是总入口，所以总入口也要测。"""

    name, needs, exhausted, max_redo = "s4_entry", (*MADE, "s4_suite", *names("train")[:1]), "high", 1

    def jobs(self, ctx):
        rows = [{"prompt": c["prompt"], "expect": c["group"] == "should"} for _, s in sorted(suites(ctx).items()) for c in s["cases"] if c["split"] == "train" and c["group"] in ("should", "not")]
        firsts = {}
        for k, s in sorted(suites(ctx).items()):
            for c in s["cases"]:
                if c["split"] == "train" and c["group"] in ("should", "not"):
                    firsts.setdefault((k, c["group"]), c["prompt"])
        rows = [r for r in rows if r["prompt"] in firsts.values()]
        return [Job(key="entry", inputs={"description": ctx.require("s3_entry")["entry"].data["description"], "cases": rows})]

    def work(self, ctx, job, feedback):
        cases, catalog = job.inputs["cases"], {"this-skill": job.inputs["description"], **DISTRACTORS}
        got = try_picks(ctx, [(c["prompt"], catalog, "this-skill", c["expect"], c["expect"]) for c in cases])
        return {"results": [{**c, "passed": ok, "why": p.reason if p else "没有回答"} for c, (ok, p) in zip(cases, got)]}

    def gate(self, ctx, artifacts):
        return [s4.S4_10(a.data) for a in artifacts.values()]  # 返工用完后这一件会被撤下，缺口已经记录


class CompareStage(MethodStage):
    """同一道题，不装 Skill 再做一遍，匿名对比，正反顺序各一次。"""

    name, needs, exhausted, max_redo = "s4_compare", (*MADE, "s4_suite", *RUNS), "low", 1

    def jobs(self, ctx):
        done = {k: [] for k in live(ctx)}
        for s in (names("train")[1], names("hold")[1]):
            for k, a in ctx.require(s).items():
                done[k] += [{f: r[f] for f in ("id", "prompt", "attempt")} for r in a.data["results"] if r["group"] == "normal"]
        return [Job(key=k, inputs={"done": v}) for k, v in done.items()]

    def work(self, ctx, job, feedback):
        def one(r: dict) -> dict:
            plain = ctx.llm.complete("s4_plain", PLAIN, r["prompt"], context={"input": r["prompt"]})
            votes = []
            for a, b in ((r["attempt"], plain), (plain, r["attempt"])):
                case = JudgeCase(question=f"任务：{r['prompt']}", work=f"【A 的回答】\n{a}\n\n【B 的回答】\n{b}")
                votes.append(judge(ctx.judge_llm or ctx.llm, "s4_compare", compare_prompt(), case, Winner))
            order = tuple(v.winner.strip().upper()[:1] for v in votes)
            outcome = {("A", "B"): "better", ("B", "A"): "worse"}.get(order, "same")
            return {"id": r["id"], "prompt": r["prompt"], "plain": plain, "votes": list(order), "outcome": outcome, "reason": votes[0].reason if outcome != "same" else "两种顺序的判断不一致，或认为差不多"}

        with ThreadPoolExecutor(2) as workers:
            return {"items": list(workers.map(one, job.inputs["done"]))}

    def gate(self, ctx, artifacts):
        return [s4.S4_08(data(artifacts))]


class SettleStage(MethodStage):
    """纯代码：汇总成绩，重新计算每项任务还有没有通过测试的能力。"""

    name, needs, max_redo = "s4_settle", (*MADE, "s4_suite", *RUNS, "s4_entry", "s4_compare"), 0

    def _tasks(self, ctx):
        return ctx.require("s0_tasks")["tasks"].data["tasks"]

    def _results(self, ctx) -> list[dict]:
        keep = live(ctx)
        return [{"key": k, **r} for s in RUNS for k, a in ctx.require(s).items() if k in keep for r in a.data["results"]]

    def jobs(self, ctx):
        h = digest([self._results(ctx), data(ctx.require("s4_compare"))])
        known = ctx.require("s15_settle")  # 阶段 1.5 已经记过缺口的任务不在里面，不重复记
        return [Job(key=k, inputs={"all": h}) for k in ("report", *(t["id"] for t in self._tasks(ctx) if t["id"] in known))]

    def work(self, ctx, job, feedback):
        now, before = live(ctx), ctx.require("s15_settle")
        if job.key != "report":
            row = before[job.key].data
            left = [k for k in row["units"] if k in now]
            if row["status"] == "verified" and not left:
                return {"status": "gap", "units": row["units"], "reason": "对应的能力没有通过测试，已移出成品"}
            return {**row, "units": left or row["units"]}
        rows, items = self._results(ctx), [x for c in data(ctx.require("s4_compare")).values() for x in c["items"]]
        count = {o: sum(x["outcome"] == o for x in items) for o in ("better", "same", "worse")}
        gaps = {g["key"]: g["reason"] for g in ctx.store.state(ctx.run_id).get("gaps", []) if g["stage"].startswith(("s2_", "s4_"))}
        built = final_units(ctx)
        n = s4.tally(suites(ctx), rows)
        verdict = "数据显示装了以后更好" if count["better"] > count["worse"] else "没有显示出优势"
        return {**n, "compare": {**count, "verdict": verdict}, "removed": {k: {"title": built[k]["title"], "reason": r} for k, r in gaps.items() if k in built and k not in now}, "changes": [{"key": k, **c} for k, s in suites(ctx).items() for c in s["changes"]]}

    def severity(self, ctx, violation):
        return "high" if violation.rule_id == "S15-09" else "stop"

    def gate(self, ctx, artifacts):
        d, r = data(artifacts), artifacts["report"].data
        tasks = [t for t in self._tasks(ctx) if t["id"] in d]
        already = {g["key"] for g in ctx.store.state(ctx.run_id).get("gaps", []) if g["rule_id"] == "S15-09"}
        out = [s4.S4_06(r, suites(ctx), self._results(ctx)), s4.S4_08(data(ctx.require("s4_compare")), r["compare"]["verdict"]), s15.S15_09({"tasks": d}, [t for t in tasks if t["id"] not in already])]
        if not live(ctx):
            out.append(s15.S15_10({}))
        return out


HEAD = (*MADE, "s4_suite")
STAGES = (
    SuiteStage(),
    TriggerStage("train", HEAD),
    EntryRunStage(),
    OutputStage("train", (*HEAD, "s4_train_trigger")),
    TriggerStage("hold", (*HEAD, "s4_train_trigger", "s4_train_output")),
    OutputStage("hold", (*HEAD, "s4_train_trigger", "s4_train_output", "s4_hold_trigger")),
    CompareStage(),
    SettleStage(),
)
