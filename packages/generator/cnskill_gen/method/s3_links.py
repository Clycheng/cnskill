"""阶段 3：找方法之间的真实关系，回填区别，整理概览和术语表，写总入口。"""
from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel

from ..engine.gates import result, s3
from ..engine.roles import JudgeCase, author, judge
from ..engine.runner import Context, Job
from ..engine.store import digest
from .base import STYLE, MethodStage, corpus, data
from .s0_overview import retold
from .s1_extract import pool
from .s15_verify import decisions, final_units, merged
from .s2_cards import READ, cards, where_from

MADE = (*READ, "s2_cards", "s2_check")


class LinkOut(BaseModel):
    to: str
    kind: Literal["depends", "contrasts", "composes"]
    reason: str
    use_this_when: str = ""
    use_other_when: str = ""


class LinksOut(BaseModel):
    links: list[LinkOut]


class LinkVerdict(BaseModel):
    id: str
    real: bool
    reason: str = ""


class LinkVerdicts(BaseModel):
    links: list[LinkVerdict]


class Principle(BaseModel):
    text: str
    from_: list[str] = []

    model_config = {"populate_by_name": True, "alias_generator": lambda n: "from" if n == "from_" else n}


class Entry(BaseModel):
    description: str
    principles: list[Principle]
    out_of_scope: list[str]
    stop_conditions: list[str]


LINKS = f"""找出 this 这个方法和 others 里其他方法的真实关系。{STYLE}
- depends 依赖：不先有对方的结果，this 就做不了。
- contrasts 对比：两个方法解决同一类问题，看情况选一个。写清 use_this_when 和 use_other_when。
- composes 组合：两个经常连着用，前一个的产出是后一个的输入。
每条写具体理由。只是主题相近、都有用的，不算。没有就返回空列表，通常 0–3 条。
输出 JSON：{{"links":[{{"to":"U02","kind":"depends","reason":"","use_this_when":"","use_other_when":""}}]}}"""

REAL = f"""你是独立审核员。依据是各个方法的说明，待评内容是别人找出的关系。逐条判断是不是真的。{STYLE}
依赖：缺了对方的结果就真的做不了；对比：确实是同一类问题的两种选择；组合：前一个的产出确实是后一个的输入。只是主题相近、硬凑的写 real=false。每条都要判断。
输出 JSON：{{"links":[{{"id":"","real":true,"reason":""}}]}}"""

ENTRY = f"""给一组能力写总入口，用户装上以后，AI 助手靠它决定什么时候用。{STYLE}
- description 150–400 字：能帮用户做成哪些事，capabilities 里每一类都要提到，每类只用几个字；再写中英文关键词；不举例句，不编号。最后一句以“不用于”开头。结合用户需求写重点，但不能写 capabilities 里没有的能力。
- principles 3–7 条核心原则，每条一句能指导行动的话，from 填它来自哪些能力的编号。
- out_of_scope 不负责的事，2–5 条。
- stop_conditions 什么时候要停下来，2–5 条，例如缺少哪类关键信息、超出资料范围。
输出 JSON：{{"description":"","principles":[{{"text":"","from":["U01"]}}],"out_of_scope":[""],"stop_conditions":[""]}}"""


ABOUT = f"""改写一组能力的总说明 previous，AI 助手靠它决定什么时候用。{STYLE}
写 150–400 字：能帮用户做成哪些事，每一类都要留着，每类只用几个字；再写中英文关键词；不举例句，不编号。最后一句以“不用于”开头，写明容易混进来但不该管的事。
输出 JSON：{{"description":""}}"""


def brief_of(ctx: Context) -> dict[str, dict]:
    """给关系和入口用的简介。取自验证过的方法而不是卡片，改卡片措辞时不用全部重来。"""
    built = final_units(ctx)
    return {k: {"id": k, "title": built[k]["title"], "summary": built[k]["summary"], "inputs": built[k]["inputs"], "outputs": built[k]["outputs"]} for k in cards(ctx)}


class About(BaseModel):
    description: str


class ProposeStage(MethodStage):
    name, needs, exhausted, max_redo = "s3_propose", MADE, "low", 1

    def jobs(self, ctx):
        b = brief_of(ctx)
        return [Job(key=k, inputs={"this": b[k], "others": [v for i, v in b.items() if i != k]}) for k in b if len(b) > 1] or [Job(key="none", inputs={})]

    def work(self, ctx, job, feedback):
        if job.key == "none":
            return {"links": []}
        known = {o["id"] for o in job.inputs["others"]}
        out = author(ctx.llm, "s3_links", LINKS, LinksOut, facts=job.inputs, feedback=feedback).model_dump()
        return {"links": [x for x in out["links"] if x["to"] in known]}

    def gate(self, ctx, artifacts):
        return [result("ENG-04", [])]


class LinkStage(MethodStage):
    """合并两边提出的关系，交裁判逐条判断，不成立的去掉；依赖成环时由代码去掉后加的那条。"""

    name, needs, max_redo = "s3_graph", (*MADE, "s3_propose"), 1

    def jobs(self, ctx):
        return [Job(key="links", inputs={"proposed": data(ctx.require("s3_propose")), "about": brief_of(ctx)})]

    def work(self, ctx, job, feedback):
        rows, dropped = {}, []
        for k, v in sorted(job.inputs["proposed"].items()):
            for x in v["links"]:
                a, b = (k, x["to"]) if x["kind"] == "depends" or k < x["to"] else (x["to"], k)
                here, there = (x["use_this_when"], x["use_other_when"]) if a == k else (x["use_other_when"], x["use_this_when"])
                rows.setdefault(f"{a}>{b}:{x['kind']}", {"id": f"{a}>{b}:{x['kind']}", "source": a, "target": b, "kind": x["kind"], "reason": x["reason"], "source_when": here, "target_when": there})
        got: dict[str, LinkVerdict] = {}
        for _ in range(3):
            rest = [r for i, r in rows.items() if i not in got]
            if not rest:
                break
            for i in range(0, len(rest), 20):
                part = rest[i : i + 20]
                case = JudgeCase(question=f"逐条判断，共 {len(part)} 条。", material=json.dumps(list(job.inputs["about"].values()), ensure_ascii=False), work=json.dumps(part, ensure_ascii=False))
                got |= {v.id: v for v in judge(ctx.judge_llm or ctx.llm, "s3_real", REAL, case, LinkVerdicts).links if v.id in rows}
        kept: list[dict] = []
        for i, r in rows.items():
            why = got[i].reason or "关系不成立" if i in got and not got[i].real else "没有得到判断" if i not in got else ""
            if not why and r["kind"] == "contrasts" and not (r["source_when"].strip() and r["target_when"].strip()):
                why = "说不清什么时候用哪个"
            if not why and s3.cycle([*kept, r]):
                why = "会让依赖绕成圈"
            if why:
                dropped.append({**r, "why": why})
            else:
                kept.append(r)
        return {"links": kept, "dropped": dropped, "verdicts": {i: v.real for i, v in got.items()}}

    def gate(self, ctx, artifacts):
        d = artifacts["links"].data
        return [s3.S3_01(d["links"], brief_of(ctx)), s3.S3_02(d["links"], d["verdicts"]), s3.S3_03(d["links"], with_links(cards(ctx), d["links"]))]


def with_links(made: dict[str, dict], links: list[dict]) -> dict[str, dict]:
    """把关系写回两张卡：对比写什么时候改用对方，依赖和组合写怎么接。"""
    out = {k: {**c, "differs": [], "related": [], "also_read": []} for k, c in made.items()}
    for x in links:
        a, b = x["source"], x["target"]
        if a not in out or b not in out:
            continue
        if x["kind"] == "contrasts":
            out[a]["differs"].append({"to": b, "text": f"{x['target_when']}，改用“{out[b]['title']}”"})
            out[b]["differs"].append({"to": a, "text": f"{x['source_when']}，改用“{out[a]['title']}”"})
        elif x["kind"] == "depends":
            out[a]["related"].append({"to": b, "text": f"先完成“{out[b]['title']}”：{x['reason']}"})
            out[b]["related"].append({"to": a, "text": f"结果供“{out[a]['title']}”使用"})
            out[a]["also_read"].append(out[b]["slug"])
        else:
            out[a]["related"].append({"to": b, "text": f"常和“{out[b]['title']}”一起用：{x['reason']}"})
            out[b]["related"].append({"to": a, "text": f"常和“{out[a]['title']}”一起用：{x['reason']}"})
    for c in out.values():
        for d in c["differs"]:  # 同步到说明里，放得下才加
            if len(c["description"]) + len(d["text"]) + 1 <= 300:
                c["description"] = f"{c['description'].rstrip()}{d['text']}。"
    return out


def linked(ctx: Context) -> dict[str, dict]:
    return with_links(cards(ctx), ctx.require("s3_graph")["links"].data["links"])


class BookStage(MethodStage):
    """纯代码：术语表、概览，把只能参考的内容放进去并登记位置。"""

    name, needs, max_redo = "s3_book", (*MADE, "s3_graph"), 0

    def jobs(self, ctx):
        return [Job(key="book", inputs={"units": decisions(ctx), "read": digest(data(ctx.require("s0_read")))})]

    def work(self, ctx, job, feedback):
        r, c, built = ctx.require("s0_read"), corpus(ctx), final_units(ctx)
        terms: dict[str, dict] = {}
        for t in r["interpret"].data["terms"]:
            terms.setdefault(t["term"].strip().lower(), {"term": t["term"].strip(), "text": t["definition"], "chunk": t["chunk_ids"][0]})
        for t in (x for x in pool(ctx).values() if x["type"] == "term"):
            terms.setdefault(t["title"].strip().lower(), {"term": t["title"].strip(), "text": t["summary"], "chunk": t["chunk_id"]})
        glossary = "# 术语表\n\n按作者自己的用法解释。\n\n" + "\n".join(f"- **{t['term']}**：{t['text']}（{where_from(ctx, t['chunk'])}）" for _, t in sorted(terms.items()) if t["chunk"] in c.by_id)
        s, crit = r["structure"].data, r["critique"].data
        ds = decisions(ctx)
        refs = {k: d for k, d in ds.items() if d["decision"] == "reference"}
        open_ = {k: d for k, d in ds.items() if d["decision"] == "needs_review"}
        name = lambda k: (built.get(k) or merged(ctx)[k])["title"]  # noqa: E731
        second = sorted(retold(ctx))
        names = {"era": "时代局限", "stance": "立场盲点", "assumptions": "没有证明的假设", "objections": "最强的反对意见"}
        blocks = [
            f"# 概览\n\n{s['thesis']}\n\n要解决的问题：{s['problem']}",
            "## 主要论点\n\n" + "\n".join(f"{n}. {p['point']}（{p['relation']}）" for n, p in enumerate(s["skeleton"], 1)),
            "## 作者的局限\n\n" + "\n".join(f"- {names[k]}：{'' if v['status'] == 'found' else '待核查，'}{v['text']}" for k, v in crit.items()),
        ]
        if refs:
            blocks.append("## 只作参考的内容\n\n有依据，但不能照着一步步做。\n\n" + "\n".join(f"- **{name(k)}**：{(built.get(k) or {}).get('summary', '')}（{d['reason']}）" for k, d in refs.items()))
        if open_:
            blocks.append("## 还没核实，不要当成方法用\n\n" + "\n".join(f"- {name(k)}：{d['reason']}" for k, d in open_.items()))
        blocks.append("## 资料说明\n\n本 Skill 由程序全自动生成，没有经过人工确认。" + (f"资料 {'、'.join(second)} 是他人转述，只作辅助，不单独作为方法的依据。" if second else ""))
        return {"files": {"references/overview.md": "\n\n".join(blocks) + "\n", "references/glossary.md": glossary + "\n"}, "placed": {k: {"title": name(k), "file": "references/overview.md"} for k in refs}}

    def gate(self, ctx, artifacts):
        d = artifacts["book"].data
        want = {k for k, v in decisions(ctx).items() if v["decision"] == "reference"}
        return [s3.S3_04(d["files"], d["placed"]), result("S3-04", [("book", f"{k} 没有登记位置") for k in want - set(d["placed"])])]


class EntryStage(MethodStage):
    name, needs, max_redo = "s3_entry", (*MADE, "s3_graph", "s3_book"), 4

    def jobs(self, ctx):
        return [Job(key="entry", inputs={"requirement": ctx.config["requirement"], "thesis": ctx.require("s0_read")["structure"].data["thesis"], "capabilities": list(brief_of(ctx).values())})]

    def work(self, ctx, job, feedback):
        past = ctx.store.history(ctx.run_id, self.name, job.key)
        if past and feedback and all(f.startswith("【说明】") for f in feedback):  # 只有说明没过关，别的不动
            out = dict(past[-1].data)
            out["description"] = author(ctx.llm, "s3_about", ABOUT, About, facts={**job.inputs, "previous": out["description"]}, feedback=feedback).description
        else:
            out = author(ctx.llm, "s3_entry", ENTRY, Entry, facts=job.inputs, feedback=feedback).model_dump(by_alias=True)
        for _ in range(3):  # 模型常越改越长，超了就单独压缩
            if len(out["description"]) <= 500:
                break
            out["description"] = author(ctx.llm, "s3_about", ABOUT, About, facts={"previous": out["description"]}, feedback=[f"现在有 {len(out['description'])} 字，压到 350 字以内"]).description
        return {**out, "principles": out["principles"][:7]}

    def gate(self, ctx, artifacts):
        return [s3.S3_05(artifacts["entry"].data, brief_of(ctx))]


STAGES = (ProposeStage(), LinkStage(), BookStage(), EntryStage())
