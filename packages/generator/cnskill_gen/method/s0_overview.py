"""阶段 0：读懂整本书。逐节记笔记 → 四次独立阅读 → 每一节找去向 → 定任务清单 → 独立复核。"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from pydantic import BaseModel

from ..engine.gates import result, s0
from ..engine.roles import JudgeCase, author, judge
from ..engine.runner import Context, Job
from ..engine.store import digest
from .base import CANGJIE, STYLE, MethodStage, corpus, data, slim, split, text_hash

NOTE_CHARS = 24_000
SECTIONS_PER_JOB = 30


class Note(BaseModel):
    chunk_id: str
    kind: Literal["claim", "method", "term", "case", "warning", "background"]
    point: str


class SectionNote(BaseModel):
    id: str
    notes: list[Note] = []
    nothing: str = ""


class Notes(BaseModel):
    sections: list[SectionNote]


class Point(BaseModel):
    point: str
    relation: str
    chunk_ids: list[str]


class Structure(BaseModel):
    kind: str
    thesis: str
    problem: str
    skeleton: list[Point]
    short_reason: str = ""


class Claim(BaseModel):
    claim: str
    evidence: str
    chunk_ids: list[str]


class Term(BaseModel):
    term: str
    definition: str
    chunk_ids: list[str]


class Interpret(BaseModel):
    terms: list[Term]
    claims: list[Claim]
    argument: str
    short_reason: str = ""


class Critic(BaseModel):
    text: str
    status: Literal["found", "unverified"]
    basis: str = ""


class Critique(BaseModel):
    era: Critic
    stance: Critic
    assumptions: Critic
    objections: Critic


class DraftTask(BaseModel):
    task: str
    deliverable: str
    chunk_ids: list[str]


class Apply(BaseModel):
    tasks: list[DraftTask]
    not_for_skill: list[str] = []


class Where(BaseModel):
    id: str
    tasks: list[str] = []
    missing_task: str = ""
    missing_deliverable: str = ""
    none_reason: str = ""


class WhereList(BaseModel):
    sections: list[Where]


class FinalTask(BaseModel):
    task: str
    deliverable: str
    merged_from: list[str] = []
    chunk_ids: list[str] = []


class FinalTasks(BaseModel):
    tasks: list[FinalTask]


class Rank(BaseModel):
    id: str
    importance: Literal["critical", "high", "medium", "low"]
    rationale: str


class Ranks(BaseModel):
    ranks: list[Rank]


class Home(BaseModel):
    draft: str
    task: int = 0  # 归入第几项；0 表示单独成一项


class Homes(BaseModel):
    homes: list[Home]


class Apart(BaseModel):
    drafts: list[str]
    task: str
    deliverable: str


class Aparts(BaseModel):
    apart: list[Apart]


class Voice(BaseModel):
    role: Literal["own", "interview", "retold"]
    who: str
    reason: str


class Problems(BaseModel):
    problems: list[str]


NOTES = f"""你在认真读一本书（或一份资料）的一部分，为后面拆解方法做笔记。{STYLE}
每一节都要交代，一节不能漏。每节最多 8 条笔记，每条一句话，写清具体内容，不写“作者讨论了某事”这种空话。
kind：claim 主张，method 做法、步骤、规则、公式或判断标准，term 作者有特定含义的概念，case 案例，warning 作者警告的错误，background 背景。
确实没有内容的节（目录、广告、版权页）notes 留空，在 nothing 写原因。
输出 JSON：{{"sections":[{{"id":"S01#01","notes":[{{"chunk_id":"S01-c001","kind":"method","point":""}}],"nothing":""}}]}}"""

ADLER = (CANGJIE / "methodology/01-stage0-adler.md").read_text(encoding="utf-8")
READINGS: dict[str, tuple[type[BaseModel], str]] = {
    "structure": (Structure, """只做步骤 1（结构）。骨架是作者的骨架，不是你的感想。
输出 JSON：{"kind":"类型","thesis":"一句话主旨，不超过 120 字","problem":"作者要解决的核心问题","skeleton":[{"point":"一级论点","relation":"和其他论点的关系：并列、递进、对比或反驳，写明是和哪一条","chunk_ids":["S01-c001"]}],"short_reason":"资料太短凑不满 3 条时写原因，否则留空"}
骨架 3–7 条。"""),
    "interpret": (Interpret, """只做步骤 2（解释）。术语写作者自己的用法，不是字典定义，有几个写几个。核心主张 5–15 条，用自己的话重述，evidence 写作者拿什么支撑（案例、数据、推理，没有就写“作者没有给出证据”）。
输出 JSON：{"terms":[{"term":"","definition":"","chunk_ids":[]}],"claims":[{"claim":"","evidence":"","chunk_ids":[]}],"argument":"主张之间怎样一步步推导","short_reason":""}"""),
    "critique": (Critique, """只做步骤 3（批判）。四个问题都要回答。能在资料里找到依据的，status 写 found，basis 写依据；找不到依据的，status 写 unverified，text 写待核查什么。不要编造。
输出 JSON：{"era":{"text":"","status":"found","basis":""},"stance":{...},"assumptions":{...},"objections":{...}}
era 时代局限，stance 立场盲点，assumptions 未证明的假设，objections 最强的反对意见。"""),
    "apply": (Apply, """只做步骤 4（应用）里的关键任务清单：读者拿着这本书，能完成哪些具体的事？
一项任务对应一份能交出来的东西（清单、判断、表格、方案……）。交付物不同就分开写，交付物相同就合成一项；流程里每个能单独交付结果的步骤也算一项。通常 8–20 项，按实际来。把检查、诊断、复查、沟通这类任务也想到，不要只写主流程。
输出 JSON：{"tasks":[{"task":"动词开头","deliverable":"交付物","chunk_ids":[]}],"not_for_skill":["不适合做成方法的内容和原因"]}"""),
}
TASK_READS = ("apply", "apply2", "apply3")  # 任务清单独立读三遍取并集：读一遍，每次漏的都不一样
READINGS |= {k: READINGS["apply"] for k in TASK_READS[1:]}
LEVELS = ("low", "medium", "high", "critical")
READING_HEAD = f"你在做仓颉流程的阶段 0。资料是全书逐节笔记，方括号里是原文编号。{STYLE}\n\n{ADLER}\n\n---\n本次要求："

WHERE = f"""给每一节找去向。{STYLE}
- 这一节的内容属于清单里的任务：tasks 写任务编号，可以多个。
- 这一节明确教了一件能做的事，但清单里没有：写 missing_task 和 missing_deliverable。
- 没有可做的内容（背景、故事、广告）：none_reason 写原因。
每一节都要有一种去向。输出 JSON：{{"sections":[{{"id":"S01#01","tasks":["D01"],"missing_task":"","missing_deliverable":"","none_reason":""}}]}}"""

FINAL = f"""把草稿任务整理成最终清单。{STYLE}
- 交付物相同的合成一项；交付物不同的不要合并。通常 10–20 项。
- merged_from 写它由哪些草稿编号合成。每个草稿编号都必须出现，一个都不能丢。
- 不要自己添加草稿里没有的任务。只有独立复核明确指出漏了任务时，才能新增一项：merged_from 留空，chunk_ids 填复核给出的原文编号。
输出 JSON：{{"tasks":[{{"task":"动词开头","deliverable":"","merged_from":["D01","M03"],"chunk_ids":[]}}]}}"""

HOMES = f"""这几条草稿任务刚才漏掉了。逐条说明它归入清单里的第几项：交付物相同就填那一项的序号；都不相同就填 0，表示单独成一项。{STYLE}
输出 JSON：{{"homes":[{{"draft":"D01","task":3}}]}}"""

APART = f"""检查合并有没有把该单列的任务吞掉。每项任务下面列出了并进来的草稿。{STYLE}
问自己：做完这项任务，交出来的东西里有没有草稿要的那一份？
- 有，或只是说法、粗细不同：不用管。
- 没有，草稿要的是另一份单独的东西（例如一份名单、一份问题清单、一种不同情形下的方案）：列进 apart。多条草稿要的是同一份，就写在同一项里，不要重复列。清单里已经有别的任务交付它的，不列。
没有就返回空列表。输出 JSON：{{"apart":[{{"drafts":["D02","D17"],"task":"动词开头","deliverable":""}}]}}"""

VOICE = f"""判断这份资料是谁在说话。{STYLE}
- own：作者讲自己的方法、经验或主张。
- interview：访谈、播客或演讲的文字稿，方法的主人自己在里面说话。
- retold：书评、摘要、学习笔记、使用心得，写的人在介绍别人提出的方法。
who 写方法的主人是谁，看不出来写“未说明”。输出 JSON：{{"role":"own","who":"","reason":""}}"""

RANK = f"""给每项任务标重要性。{STYLE}
critical：少了它，用户的需求就做不成；high：明显影响结果，或是书里的主线；medium：有帮助；low：边缘。
每项都要写依据，结合用户需求和它在书里的分量。输出 JSON：{{"ranks":[{{"id":"task-01","importance":"high","rationale":""}}]}}"""

REVIEWS = {
    "skeleton": "你是独立审核员。依据是全书逐节笔记，待评内容是别人整理的骨架。只找严重问题：某条论点笔记里根本没有依据，或是整理者自己的看法，或漏掉了占很大篇幅的一级论点。措辞和取舍上的不同意见不算。没有就返回空列表。输出 JSON：{\"problems\":[\"具体说明，并写出原文编号\"]}",
    "tasks": "你是独立审核员。依据是全书逐节笔记，待评内容是任务清单。只找一种问题：笔记里有多处内容在教读者完成某件事，而清单里没有任何一项能容纳它。只是分得粗细不同、或能归入已有任务的不算。没有就返回空列表。输出 JSON：{\"problems\":[\"漏掉的任务，并写出原文编号\"]}",
}


def notes_text(ctx: Context) -> str:
    c, out = corpus(ctx), []
    for _, batch in sorted(data(ctx.require("s0_notes")).items()):
        for s in batch["sections"]:
            lines = [f"[{n['chunk_id']}] {n['kind']}：{n['point']}" for n in s["notes"]] or [f"（{s['nothing']}）"]
            out.append(f"## {s['id']}《{slim(c.titles.get(s['id'], ''), 40)}》\n" + "\n".join(lines))
    return "\n".join(out)


class NotesStage(MethodStage):
    name = "s0_notes"

    def _batches(self, ctx):
        return {f"n{i:02d}": b for i, b in enumerate(split(corpus(ctx).chunks, NOTE_CHARS), 1)}

    def jobs(self, ctx):
        return [Job(key=k, inputs={"text": text_hash(b)}) for k, b in self._batches(ctx).items()]

    def work(self, ctx, job, feedback):
        c, batch = corpus(ctx), self._batches(ctx)[job.key]
        out = author(ctx.llm, "s0_notes", NOTES, Notes, source=c.render(batch), feedback=feedback).model_dump()
        done = {s["id"] for s in out["sections"] if s["notes"] or s["nothing"].strip()}
        rest = [x for x in batch if c.section_of[x.id] not in done]
        if rest:  # 只把漏掉的节单独再问一次，不必整批重来
            more = author(ctx.llm, "s0_notes", NOTES, Notes, source=c.render(rest)).model_dump()["sections"]
            out["sections"] = [s for s in out["sections"] if s["id"] in done] + [s for s in more if s["id"] not in done]
        for n in (n for s in out["sections"] for n in s["notes"]):  # 模型爱在真编号后加 -1、-2，这类由代码去掉
            n["chunk_id"] = re.sub(r"^(S\d+-c\d+)-\d+$", r"\1", n["chunk_id"])
        return out

    def gate(self, ctx, artifacts):
        c, missing, refs = corpus(ctx), [], []
        for key, batch in self._batches(ctx).items():
            got = {s["id"]: s for s in artifacts[key].data["sections"]}
            want, ids = {c.section_of[x.id] for x in batch}, {x.id for x in batch}
            missing += [(key, f"{s} 没有记笔记，也没有说明原因") for s in sorted(want) if not got.get(s) or not got[s]["notes"] and not got[s]["nothing"].strip()]
            refs += [(key, f"{s}：编号 {n['chunk_id']} 不在这一批里") for s, v in got.items() for n in v["notes"] if n["chunk_id"] not in ids]
        return [result("S0-09", missing), result("ENG-04", refs)]


class VoiceStage(MethodStage):
    """每份资料是谁在说话。转述不能冒充作者原话。"""

    name = "s0_voices"

    def _heads(self, ctx):
        by: dict[str, list] = {}
        for c in corpus(ctx).chunks:
            by.setdefault(c.source_id, []).append(c)
        return {k: "\n\n".join(slim(c.text, 900) for c in (v[0], *v[1:2], v[len(v) // 2])) for k, v in by.items()}

    def jobs(self, ctx):
        return [Job(key=k, inputs={"head": h}) for k, h in self._heads(ctx).items()]

    def work(self, ctx, job, feedback):
        return author(ctx.llm, "s0_voices", VOICE, Voice, source=job.inputs["head"], feedback=feedback).model_dump()

    def gate(self, ctx, artifacts):
        return [result("ENG-04", [])]


def retold(ctx: Context) -> set[str]:
    """只是转述的资料编号。全部都是转述时没有原话可比，不作区分，由成品注明。"""
    roles = {k: a.data["role"] for k, a in ctx.require("s0_voices").items()}
    second = {k for k, r in roles.items() if r == "retold"}
    return set() if len(second) == len(roles) else second


class ReadStage(MethodStage):
    name, needs = "s0_read", ("s0_notes",)

    def jobs(self, ctx):
        h = digest(notes_text(ctx))
        return [Job(key=k, inputs={"notes": h}) for k in READINGS]

    def work(self, ctx, job, feedback):
        schema, ask = READINGS[job.key]
        view = s0.TaskListView(notes=notes_text(ctx))  # 四次阅读都不给用户需求，避免只看想看的
        return author(ctx.llm, f"s0_read:{job.key}", f"{READING_HEAD}{ask}", schema, source=view.notes, feedback=feedback).model_dump()

    def gate(self, ctx, artifacts):
        d, known = data(artifacts), set(corpus(ctx).by_id)
        lost = [(k, f"任务“{t['task']}”没有真实存在的原文位置") for k in TASK_READS for t in d[k]["tasks"] if not t["chunk_ids"] or set(t["chunk_ids"]) - known]
        return [s0.S0_01(d["structure"]), s0.S0_02(d["structure"], known), s0.S0_03(d["interpret"], known), s0.S0_04(d["interpret"], known), s0.S0_05(d["interpret"]), s0.S0_06(d["critique"]), result("S0-07", lost)]


def answered(w: dict) -> bool:
    return bool(w["tasks"] or w["missing_task"].strip() and w["missing_deliverable"].strip() or w["none_reason"].strip())


def plain(text: str) -> str:
    return re.sub(r"\W", "", text)


def drafts(ctx: Context) -> dict[str, dict]:
    read = ctx.require("s0_read")
    return {f"D{i:02d}": t for i, t in enumerate((t for k in TASK_READS for t in read[k].data["tasks"]), 1)}


class SectionStage(MethodStage):
    """倒过来查漏：不是问“清单好不好”，而是让每一节都说出自己去了哪里。"""

    name, needs = "s0_sections", ("s0_notes", "s0_read")

    def _groups(self, ctx):
        merged: dict[str, dict] = {}
        for _, b in sorted(data(ctx.require("s0_notes")).items()):
            for s in b["sections"]:
                m = merged.setdefault(s["id"], {"id": s["id"], "notes": [], "nothing": ""})
                m["notes"] += s["notes"]
                m["nothing"] = m["nothing"] or s["nothing"]
        rows = [merged[s] for s in corpus(ctx).titles if merged[s]["notes"]]
        return {f"w{i // SECTIONS_PER_JOB + 1:02d}": rows[i : i + SECTIONS_PER_JOB] for i in range(0, len(rows), SECTIONS_PER_JOB)}

    def jobs(self, ctx):
        h = digest(drafts(ctx))
        return [Job(key=k, inputs={"tasks": h, "sections": digest(g)}) for k, g in self._groups(ctx).items()]

    def work(self, ctx, job, feedback):
        rows = [{"id": s["id"], "notes": [f"{n['kind']}：{n['point']}" for n in s["notes"]]} for s in self._groups(ctx)[job.key]]
        facts = {"tasks": [{"id": k, "task": t["task"], "deliverable": t["deliverable"]} for k, t in drafts(ctx).items()]}
        done: dict[str, dict] = {}
        for _ in range(2):  # 漏答的节单独再问
            rest = [r for r in rows if r["id"] not in done]
            if rest:
                got = author(ctx.llm, "s0_sections", WHERE, WhereList, facts=facts, source=json.dumps(rest, ensure_ascii=False), feedback=feedback).model_dump()["sections"]
                done |= {w["id"]: w for w in got if w["id"] in {r["id"] for r in rest} and answered(w)}
        return {"sections": list(done.values())}

    def gate(self, ctx, artifacts):
        known, faults, refs = set(drafts(ctx)), [], []
        for key, group in self._groups(ctx).items():
            got = {s["id"]: s for s in artifacts[key].data["sections"]}
            for s in group:
                w = got.get(s["id"])
                if not w or not answered(w):
                    faults.append((key, f"{s['id']} 没有去向"))
            refs += [(key, f"{s} 指向不存在的任务 {t}") for s, w in got.items() for t in w["tasks"] if t not in known]
        return [result("S0-09", faults), result("ENG-04", refs)]


class TaskStage(MethodStage):
    name, needs = "s0_tasks", ("s0_notes", "s0_read", "s0_sections")

    def _found(self, ctx) -> dict[str, dict]:
        """逐节查漏时发现的任务，编号 M01 起。"""
        first = {}
        for b in data(ctx.require("s0_notes")).values():
            for s in b["sections"]:
                first.setdefault(s["id"], []).extend(n["chunk_id"] for n in s["notes"])
        rows = [w for _, b in sorted(data(ctx.require("s0_sections")).items()) for w in b["sections"] if w["missing_task"].strip() and w["missing_deliverable"].strip()]
        return {f"M{i:02d}": {"task": w["missing_task"], "deliverable": w["missing_deliverable"], "chunk_ids": list(dict.fromkeys(first.get(w["id"], [])))[:6], "section": w["id"]} for i, w in enumerate(rows, 1)}

    def jobs(self, ctx):
        return [Job(key="tasks", inputs={"drafts": drafts(ctx), "found": self._found(ctx), "requirement": ctx.config["requirement"]})]

    def work(self, ctx, job, feedback):
        pool = {**job.inputs["drafts"], **job.inputs["found"]}
        rows = [{"id": k, "task": t["task"], "deliverable": t["deliverable"]} for k, t in pool.items()]
        final = author(ctx.llm, "s0_tasks", FINAL, FinalTasks, source=json.dumps(rows, ensure_ascii=False), feedback=feedback).tasks
        used = {m for t in final for m in t.merged_from}
        lost = [r for r in rows if r["id"] not in used]
        if lost and len(lost) < len(rows):  # 漏掉的草稿单独再问归处，不必整张清单重来
            listed = [{"n": n, "task": t.task, "deliverable": t.deliverable} for n, t in enumerate(final, 1)]
            for h in author(ctx.llm, "s0_homes", HOMES, Homes, facts={"tasks": listed}, source=json.dumps(lost, ensure_ascii=False)).homes:
                row = next((r for r in lost if r["id"] == h.draft), None)
                if row and 1 <= h.task <= len(listed):
                    final[h.task - 1].merged_from.append(h.draft)
                elif row and h.task == 0:
                    final.append(FinalTask(task=row["task"], deliverable=row["deliverable"], merged_from=[h.draft]))
        by_id = {r["id"]: r for r in rows}
        nested = [{"task": t.task, "deliverable": t.deliverable, "drafts": [by_id[m] for m in t.merged_from if m in by_id]} for t in final if len(t.merged_from) > 1]
        for a in author(ctx.llm, "s0_apart", APART, Aparts, facts={"others": [t.task for t in final]}, source=json.dumps(nested, ensure_ascii=False)).apart if nested else []:
            if not a.task.strip() or not a.deliverable.strip():
                continue
            mine = [m for m in a.drafts if any(m in t.merged_from and len(t.merged_from) > 1 for t in final)]
            for t in final:
                rest = [m for m in t.merged_from if m not in mine]
                t.merged_from = rest or t.merged_from  # 不把原来的任务掏空
            left = [m for m in dict.fromkeys(mine) if not any(m in t.merged_from for t in final)]
            same = next((t for t in final if plain(t.task) == plain(a.task) or plain(t.deliverable) == plain(a.deliverable)), None)
            if left and same:  # 说是另一件事，写出来却和已有任务一样
                same.merged_from += left
            elif left:
                final.append(FinalTask(task=a.task, deliverable=a.deliverable, merged_from=left))
        tasks = [{"id": f"task-{i:02d}", "task": t.task, "deliverable": t.deliverable, "merged_from": t.merged_from, "chunk_ids": list(dict.fromkeys(c for m in t.merged_from for c in pool.get(m, {}).get("chunk_ids", []))) or t.chunk_ids} for i, t in enumerate(final, 1)]
        brief = [{k: t[k] for k in ("id", "task", "deliverable")} for t in tasks]
        facts = {"requirement": ctx.config["requirement"], "thesis": ctx.require("s0_read")["structure"].data["thesis"], "tasks": brief}
        with ThreadPoolExecutor(3) as workers:  # 三次独立打分取中间值，免得一次判断左右结果
            votes = [{r.id: r for r in v} for v in workers.map(lambda _: author(ctx.llm, "s0_rank", RANK, Ranks, facts=facts).ranks, range(3))]
        skipped = [b for b in brief if not any(b["id"] in v for v in votes)]
        if skipped:  # 三次都没给结论的，单独再问
            votes.append({r.id: r for r in author(ctx.llm, "s0_rank", RANK, Ranks, facts={**facts, "tasks": skipped}).ranks})
        for t in tasks:
            mine = sorted((v[t["id"]] for v in votes if t["id"] in v), key=lambda r: LEVELS.index(r.importance))
            t["importance"], t["rationale"] = (mine[len(mine) // 2].importance, mine[len(mine) // 2].rationale) if mine else ("", "")
        # 每一节的去向由代码换算，不再问模型
        home = {m: t["id"] for t in tasks for m in t["merged_from"]}
        by_section = {t["section"]: k for k, t in job.inputs["found"].items()}
        where: dict[str, list[str] | str] = {}
        for b in data(ctx.require("s0_notes")).values():
            for s in b["sections"]:
                if not s["notes"]:
                    where.setdefault(s["id"], s["nothing"])
        for b in data(ctx.require("s0_sections")).values():
            for w in b["sections"]:
                ids = [home[x] for x in [*w["tasks"], by_section.get(w["id"], "")] if x in home]
                where[w["id"]] = list(dict.fromkeys(ids)) or w["none_reason"]
        return {"tasks": tasks, "section_map": where, "pool": list(pool), "may_add": bool(feedback)}

    def gate(self, ctx, artifacts):
        d, c = artifacts["tasks"].data, corpus(ctx)
        used = [m for t in d["tasks"] for m in t["merged_from"]]
        lost = [("tasks", f"草稿 {m} 没有归入任何任务") for m in d["pool"] if m not in used] + [("tasks", f"merged_from 里的 {m} 不存在") for m in used if m not in d["pool"]]
        lost += [("tasks", f"{t['id']} 不是由草稿合成的") for t in d["tasks"] if not t["merged_from"] and not d["may_add"]]
        return [s0.S0_07(d, set(c.by_id)), result("S0-07", lost), s0.S0_09(d, set(c.titles))]


class ReviewStage(MethodStage):
    """代替仓颉的第一次人工确认。"""

    name, needs, exhausted, max_redo = "s0_review", ("s0_notes", "s0_read", "s0_tasks"), "low", 1

    def _work(self, ctx):
        return {"skeleton": {k: ctx.require("s0_read")["structure"].data[k] for k in ("thesis", "skeleton")}, "tasks": [{k: t[k] for k in ("id", "task", "deliverable")} for t in ctx.require("s0_tasks")["tasks"].data["tasks"]]}

    def jobs(self, ctx):
        return [Job(key=k, inputs={"work": w, "notes": digest(notes_text(ctx))}) for k, w in self._work(ctx).items()]

    def work(self, ctx, job, feedback):
        case = JudgeCase(question="请审核。", material=notes_text(ctx), work=json.dumps(job.inputs["work"], ensure_ascii=False))
        return judge(ctx.judge_llm or ctx.llm, f"s0_review:{job.key}", f"{REVIEWS[job.key]}\n{STYLE}", case, Problems).model_dump()

    def gate(self, ctx, artifacts):
        return [s0.S0_10(data(artifacts))]


def brief(ctx: Context) -> dict:
    """附给后面每次调用的整书概览。"""
    r = ctx.require("s0_read")
    return {
        "thesis": r["structure"].data["thesis"],
        "skeleton": [p["point"] for p in r["structure"].data["skeleton"]],
        "terms": [t["term"] for t in r["interpret"].data["terms"]],
        "tasks": [{k: t[k] for k in ("id", "task", "deliverable")} for t in ctx.require("s0_tasks")["tasks"].data["tasks"]],
    }


STAGES = (VoiceStage(), NotesStage(), ReadStage(), SectionStage(), TaskStage(), ReviewStage())
