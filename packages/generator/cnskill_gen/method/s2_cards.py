"""阶段 2：每个通过验证的方法写一张 RIA++ 能力卡，再由独立裁判逐项对照原文。"""
from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..distill import clip_quote
from ..engine.gates import s2
from ..engine.roles import JudgeCase, author, judge
from ..engine.runner import Context, Job
from ..engine.store import digest
from ..validate.copyright import cut_copies
from .base import STYLE, MethodStage, corpus, data, source_of
from .s0_overview import retold
from .s1_extract import pool
from .s15_verify import _chunks, final_units, merged, method_text
from .s16_promote import verified

MAX_CASES = 6
READ = ("s0_voices", "s0_read", "s0_tasks", "s1_extract", "s1_cover", "s15_merge", "s15_build", "s15_verify", "s15_settle", "s16_promote")
SLUG = re.compile(r"[^a-z0-9]+")


class Example(BaseModel):
    kind: Literal["原书案例", "合成演练"]
    id: str = ""
    situation: str
    action: str
    outcome: str


class Trigger(BaseModel):
    scene: str
    says: str


class Input(BaseModel):
    name: str
    required: bool = True
    ask: str = ""


class Step(BaseModel):
    action: str
    done_when: str = ""


class Bound(BaseModel):
    kind: Literal["not_for", "warning", "blind_spot", "confusable"]
    text: str
    basis: str = ""


class A2(BaseModel):
    model_config = ConfigDict(extra="ignore")
    triggers: list[Trigger]
    keywords_zh: list[str]
    keywords_en: list[str]
    description: str


class E(BaseModel):
    model_config = ConfigDict(extra="ignore")
    inputs: list[Input]
    steps: list[Step]
    branches: list[str]
    outputs: list[str]


class B(BaseModel):
    model_config = ConfigDict(extra="ignore")
    boundaries: list[Bound]


class I(BaseModel):  # noqa: E742
    model_config = ConfigDict(extra="ignore")
    i: list[str]


class A1(BaseModel):
    model_config = ConfigDict(extra="ignore")
    a1: list[Example]


class R(BaseModel):
    model_config = ConfigDict(extra="ignore")
    quote_id: str
    quote_zh: str = ""


class CardOut(R, I, A1, A2, E, B):
    slug: str
    one_liner: str
    intents: list[str] = Field(min_length=1)


PARTS: dict[str, type[BaseModel]] = {"R": R, "I": I, "A1": A1, "A2": A2, "E": E, "B": B}
RULES = {
    "R": "quote_id 从 quotes 里挑最能说明这个方法的一句，填它的编号。原文不是中文的，在 quote_zh 写你自己的翻译。",
    "I": "i 用自己的话讲清这个方法解决什么问题、核心道理和关键取舍，5–10 行，一行一句。没读过书的人也能看懂，不写“作者认为”，不照抄。",
    "A1": "a1 写 1–2 个案例。cases 里有合适的就用，kind 写“原书案例”，id 填编号，不改动事实，没有结果写“未说明”。cases 是空的或都不合适，就写一条 kind 为“合成演练”的虚构例子，id 留空，只用方法里已有的规则。",
    "A2": "triggers 3–5 个场景，scene 写用户处在什么情况，says 写用户的原话，不带书名和方法名。keywords_zh、keywords_en 各 3–6 个。description 不超过 250 字：什么时候用、用户会说什么、中英文关键词，最后一句以“不用于”开头，写清哪些情况不用。others 是同书其他方法，场景不要和它们抢。",
    "E": "inputs 列出需要用户提供的信息，ask 写缺了怎么问。steps 是照着做的动作，done_when 写看到什么就算做完，要能判断对错。步骤的内容、顺序、数字和判断标准只能来自 method，不能多加，也不能为了短而漏掉。branches 写“如果……就……”，必须有一条写信息不够时先问、不猜。outputs 写交付什么、有哪些栏目。",
    "B": "boundaries：not_for 不适用的场景，basis 留空；warning 作者警告的失败做法，basis 填 warnings 里的编号；blind_spot 作者的局限，basis 填 limits 里的编号，要写清对使用者意味着什么；confusable 容易混淆的方法，basis 填 others 里的编号，写清怎么区分。有材料的每类至少一条。",
}
SHAPE = {
    "R": '"quote_id":"s1","quote_zh":""',
    "I": '"i":[""]',
    "A1": '"a1":[{"kind":"原书案例","id":"","situation":"","action":"","outcome":""}]',
    "A2": '"triggers":[{"scene":"","says":""}],"keywords_zh":[""],"keywords_en":[""],"description":""',
    "E": '"inputs":[{"name":"","required":true,"ask":""}],"steps":[{"action":"","done_when":""}],"branches":["如果……就……"],"outputs":[""]',
    "B": '"boundaries":[{"kind":"not_for","text":"","basis":""}]',
}


def card_prompt(parts: list[str], whole: bool) -> str:
    head = "把一个已经验证过的方法写成能力卡，供 AI 助手照着执行。" if whole else "这张能力卡有几段没过关。只改下面列出的几段，其他段落不动。previous 是上一稿。"
    extra = '"slug":"英文小写加连字符，2–4 个词","one_liner":"一句话决策规则","intents":["用户意图，动词开头，2–4 个"],' if whole else ""
    return f"{head}{STYLE}\n" + "\n".join(f"- {p}：{RULES[p]}" for p in parts) + f"\n输出 JSON：{{{extra}{','.join(SHAPE[p] for p in parts)}}}"


class ItemVerdict(BaseModel):
    id: str
    verdict: Literal["supported", "unsupported"]
    reason: str = ""


class CardCheck(BaseModel):
    items: list[ItemVerdict]


class Readable(BaseModel):
    readable: bool
    unclear: str = ""


CHECK = f"""你是独立审核员，核对能力卡有没有超出依据。依据是原文、整理好的方法和案例，待评内容是卡片里逐条列出的话。{STYLE}
意思在依据里就是 supported，概括、换说法、把道理讲白都可以。加了依据没有的步骤、数字、判断标准、因果或事实，或者说反了，就是 unsupported，reason 写哪里多了或错了。
提醒用户先确认信息、不要猜，这类通用做法算 supported。每条都要判断。
输出 JSON：{{"items":[{{"id":"E1","verdict":"supported","reason":""}}]}}"""

READABLE = f"""你没读过任何相关的书。看完这段解释，判断能不能明白这个方法解决什么问题、大致怎么做。{STYLE}
看得懂写 readable=true。有没解释的术语或跳跃，导致看不懂，才写 false，并在 unclear 写哪里看不懂。
输出 JSON：{{"readable":true,"unclear":""}}"""


def limits(ctx: Context) -> dict[str, str]:
    crit = ctx.require("s0_read")["critique"].data
    return {f"L{n}": (v["text"] if v["status"] == "found" else f"待核查：{v['text']}") for n, v in enumerate(crit.values(), 1)}


def materials(ctx: Context, key: str) -> dict:
    """写卡片能用的全部材料，由程序选好。"""
    unit, cands, built = final_units(ctx)[key], pool(ctx), final_units(ctx)
    where = ctx.require("s15_settle")["ledger"].data["candidates"]
    near = {p["chunk_id"] for g in ("conditions", "steps", "judgement") for p in unit[g]} | {cands[i]["chunk_id"] for i in unit["candidate_ids"]}
    tied = lambda c: (c["chunk_id"] in near) * 2 + (where.get(c["id"], {}).get("to") == key)  # noqa: E731
    def pick(kind: str) -> list[dict]:
        hit = sorted((c for c in cands.values() if c["type"] == kind and tied(c)), key=lambda c: (-tied(c), c["id"]))
        return hit[:MAX_CASES]
    second = retold(ctx)
    quotes = [p for g in ("steps", "conditions", "judgement") for p in unit[g]]
    own = [p for p in quotes if source_of(p["chunk_id"]) not in second]
    return {
        "method": method_text(unit),
        "quotes": [{"id": p["id"], "quote": p["quote"]} for p in own or quotes],
        "cases": [{"id": c["id"], "type": c["experience"], "summary": c["summary"], "outcome": c["outcome"]} for c in pick("case")],
        "warnings": [{"id": c["id"], "failure": c["failure_mode"], "why": c["mechanism"]} for c in pick("counter-example")],
        "limits": limits(ctx),
        "others": {k: built[k]["title"] for k in verified(ctx) if k != key},
    }


def where_from(ctx: Context, chunk_id: str) -> str:
    c, sid = corpus(ctx).by_id[chunk_id], source_of(chunk_id)
    title = ctx.config.get("titles", {}).get(sid, "")
    return f"{sid}{f'《{title}》' if title else ''} · {c.section}" + ("（他人转述）" if sid in retold(ctx) else "")


def shorten(text: str, limit: int = 300) -> str:
    """只超一点时按整句去掉，保留开头和“不用于”那句。模型反复改也压不下来。"""
    parts = [x for x in re.split(r"(?<=[。；])", text) if x.strip()]
    while len("".join(parts)) > limit:
        spare = [i for i, x in enumerate(parts) if i and not s2.NOT_USE.search(x)]
        if not spare:
            break
        parts.pop(spare[-1])
    return "".join(parts)


class Slug(BaseModel):
    slug: str = ""


class CardStage(MethodStage):
    name, needs, exhausted, max_redo = "s2_cards", READ, "low", 4

    def jobs(self, ctx):
        return [Job(key=k, inputs={"material": materials(ctx, k)}) for k in verified(ctx)]

    def _slug(self, ctx, title: str) -> str:
        got = author(ctx.llm, "s2_slug", '给方法起一个英文短名，2–4 个小写单词，用连字符连接。输出 JSON：{"slug":"map-customer-value"}', Slug, facts={"title": title}).slug
        return SLUG.sub("-", got.lower()).strip("-")[:48].strip("-")

    def work(self, ctx, job, feedback):
        m = job.inputs["material"]
        past = ctx.store.history(ctx.run_id, self.name, job.key)
        old = past[-1].data if past and past[-1].data["material"] == digest(m) else None
        fresh = feedback[old["seen"]:] if old else feedback
        named = s2.tags(fresh) if old else set()
        parts = sorted(named) if named else list(PARTS)
        whole = not named
        facts = {**m, **({} if whole else {"previous": {f: old[f] for p in parts for f in PARTS[p].model_fields if f in old}})}
        schema = CardOut if whole else type("Part", tuple(PARTS[p] for p in parts), {})
        out = author(ctx.llm, "s2_cards" if whole else "s2_fix", card_prompt(parts, whole), schema, facts=facts, feedback=fresh).model_dump()
        card = {**(old or {}), **out}
        card["slug"] = (old or {}).get("slug") or SLUG.sub("-", card["slug"].lower()).strip("-")[:48].strip("-") or self._slug(ctx, final_units(ctx)[job.key]["title"]) or f"method-{job.key.lower()}"
        return self._finish(ctx, job.key, card, m, len(feedback))

    def _finish(self, ctx, key, card, m, seen):
        """出处、长度、案例类型这些事实由程序填，不由模型写。"""
        unit, cands, c = final_units(ctx)[key], pool(ctx), corpus(ctx)
        parts = {p["id"]: p for g in ("steps", "conditions", "judgement") for p in unit[g]}
        chosen = parts[card["quote_id"] if card["quote_id"] in {q["id"] for q in m["quotes"]} else m["quotes"][0]["id"]]
        quote = clip_quote(chosen["quote"])
        card["r"] = [{"quote": quote, "zh": card["quote_zh"], "chunk_id": chosen["chunk_id"], "source": where_from(ctx, chosen["chunk_id"])}]
        card["r_more"] = sorted({where_from(ctx, p["chunk_id"]) for p in parts.values()} - {card["r"][0]["source"]})
        for a in card["a1"]:
            if a["kind"] == "原书案例" and a["id"] in cands:
                a["type"], a["source"] = cands[a["id"]]["experience"], where_from(ctx, cands[a["id"]]["chunk_id"])
        card["case_note"] = "" if any(a["kind"] == "原书案例" for a in card["a1"]) else s2.NO_CASE
        real = {"warning": {w["id"] for w in m["warnings"]}, "blind_spot": set(m["limits"]), "confusable": set(m["others"])}
        card["boundaries"] = [b for b in card["boundaries"] if b["kind"] not in real or b["basis"] in real[b["kind"]]]  # 依据是编的，这条就不要
        stop = next((b["text"] for b in card["boundaries"] if b["kind"] == "not_for" and b["text"].strip()), "")
        if stop and not s2.NOT_USE.search(card["description"]):  # 模型常漏写这一句，直接用卡片自己写的不适用场景
            card["description"] = f"{card['description'].rstrip('。')}。不用于{re.sub('^(不适用于|不用于|不适合)', '', stop)[:80].rstrip('。')}。"
        card["description"] = shorten(card["description"])
        for f in ("i", "branches"):
            card[f] = [cut_copies(x, c.shingles) for x in card[f]]
        return {**card, "title": unit["title"], "material": digest(m), "seen": seen}

    def gate(self, ctx, artifacts):
        d = data(artifacts)
        ms = {k: materials(ctx, k) for k in d}
        known = {k: {"warning": {x["id"] for x in m["warnings"]}, "blind_spot": set(m["limits"]), "confusable": set(m["others"])} for k, m in ms.items()}
        return [s2.S2_01(d), s2.S2_02(d, corpus(ctx)), s2.S2_03(d, {}), s2.S2_04(d, {k: {c["id"] for c in m["cases"]} for k, m in ms.items()}), s2.S2_05(d), s2.S2_06(d), s2.S2_07(d), s2.S2_08(d, known), s2.S2_09(d)]


def claims(card: dict) -> list[dict]:
    """需要依据的每一句话。提问方式、触发场景、合成演练不属于书里的事实。"""
    rows = [("I", n, t) for n, t in enumerate(card["i"], 1)] + [("E", n, f"{s['action']}；完成标准：{s['done_when']}") for n, s in enumerate(card["steps"], 1)]
    rows += [("A1", n, f"{a['situation']}→{a['action']}→{a['outcome']}") for n, a in enumerate(card["a1"], 1) if a["kind"] == "原书案例"]
    rows += [("B", n, b["text"]) for n, b in enumerate(card["boundaries"], 1) if b["kind"] == "warning"]
    return [{"id": f"{p}{n}" if p != "A1" else f"A1-{n}", "part": p, "text": t} for p, n, t in rows]


def drop(card: dict, ids: set[str]) -> dict:
    """去掉没有依据、去掉后又不影响使用的话。"""
    keep = lambda p, rows: [x for n, x in enumerate(rows, 1) if (f"{p}{n}" if p != "A1" else f"A1-{n}") not in ids]  # noqa: E731
    return {**card, "i": keep("I", card["i"]), "a1": keep("A1", card["a1"]), "boundaries": keep("B", card["boundaries"])}


class CheckStage(MethodStage):
    """独立裁判：逐项对照原文，并确认没读过书的人看得懂。"""

    name, needs, exhausted, max_redo = "s2_check", (*READ, "s2_cards"), "low", 1

    def jobs(self, ctx):
        return [Job(key=k, inputs={"card": a.data}) for k, a in ctx.require("s2_cards").items()]

    def work(self, ctx, job, feedback):
        card, j = job.inputs["card"], ctx.judge_llm or ctx.llm
        m, cands = materials(ctx, job.key), pool(ctx)
        cases = [cands[a["id"]] for a in card["a1"] if a["id"] in cands] + [cands[b["basis"]] for b in card["boundaries"] if b["basis"] in cands]
        chunks = {x.id: x for x in _chunks(ctx, merged(ctx)[job.key])} | {x["chunk_id"]: corpus(ctx).by_id[x["chunk_id"]] for x in cases}
        material = json.dumps({"方法": m["method"], "案例和警告": [{k: x[k] for k in ("id", "summary", "outcome", "failure_mode", "mechanism")} for x in cases]}, ensure_ascii=False) + "\n\n" + corpus(ctx).render(chunks.values())
        rows, got = claims(card), {}
        for _ in range(3):  # 漏查的单独再问
            rest = [r for r in rows if r["id"] not in got]
            if not rest:
                break
            listing = json.dumps([{"id": r["id"], "text": r["text"]} for r in rest], ensure_ascii=False)
            one = judge(j, "s2_check", CHECK, JudgeCase(question=f"逐条核对，共 {len(rest)} 条，每条都要给结论。", material=material, work=listing), CardCheck)
            got |= {v.id: v for v in one.items if v.id in {r["id"] for r in rest}}
        bad = [{**r, "reason": got[r["id"]].reason or "依据里没有"} for r in rows if r["id"] in got and got[r["id"]].verdict == "unsupported"]
        removed = [b for b in bad if b["part"] != "E"]
        after = drop(card, {b["id"] for b in removed})
        # 去掉之后卡片还完整，就不必整段重写；步骤不能删，只能改
        whole = len(after["i"]) >= 5 and after["a1"] and {b["kind"] for b in card["boundaries"]} == {b["kind"] for b in after["boundaries"]}
        read = judge(j, "s2_readable", READABLE, JudgeCase(question="看得懂吗？", work=f"{card['title']}\n" + "\n".join(card["i"])), Readable)
        return {"asked": [r["id"] for r in rows], "judged": list(got), "removed": removed if whole else [], "unsupported": [b for b in bad if not whole or b["part"] == "E"], "readable": read.readable, "unclear": read.unclear}

    def gate(self, ctx, artifacts):
        d, cards = data(artifacts), {k: a.data for k, a in ctx.require("s2_cards").items() if k in artifacts}
        return [s2.S2_03(cards, d), s2.S2_10(cards, d)]


def cards(ctx: Context) -> dict[str, dict]:
    """通过核对的卡片，已去掉没有依据的话，文件名不重复。"""
    made, out, used = data(ctx.require("s2_cards")), {}, set()
    for k, v in sorted(data(ctx.require("s2_check")).items()):
        c = drop(made[k], {r["id"] for r in v["removed"]})
        if c["slug"] in used:
            c["slug"] = f"{c['slug']}-{k.lower()}"
        used.add(c["slug"])
        out[k] = c
    return out


STAGES = (CardStage(), CheckStage())
