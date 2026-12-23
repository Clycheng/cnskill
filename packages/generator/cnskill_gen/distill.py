"""蒸馏：仓颉 RIA-TV++ 的阶段 0（整体理解）、1（五路抽取）、1.5（三重验证）、2（RIA++ 能力卡）。"""
from __future__ import annotations

import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from pydantic import ValidationError

from .llm import LLM, LLMError, ask_json
from .chunk import _terms, search_chunks, with_neighbors
from .models import Candidate, Card, CardStep, Chunk, Overview, TaskCoverage, TaskPlan, Verdict
from .prompts import EXTRACTOR_FILES, card_prompt, coverage_prompt, extractor_prompt, group_prompt, overview_merge_prompt, overview_prompt, verify_prompt

BATCH_CHARS = 12000
OVERVIEW_BATCH_CHARS = 30000
VERIFY_BATCH = 25
MAX_CARD_CHUNKS = 4
MAX_CARD_SUPPORT = 10
MAX_QUOTE_CJK = 150
MAX_QUOTE_WORDS = 100
MAX_QUOTE_CHARS = 140  # 写进 Skill 的引文上限（不计空白），低于复制检查的 150
PREFIX = {"framework": "f", "principle": "p", "case": "c", "counter_example": "x", "term": "t"}
UNIT_TYPES = ("framework", "principle")
KIND_ZH = {"framework": "方法", "principle": "原则", "case": "案例", "counter_example": "反例", "term": "术语"}
# 案例、反例、术语通常有明显的说法，按这些信号取块；方法和原则可能散落各处，必须通读全文
SIGNALS = {
    "case": r"例如|比如|案例|有一次|某公司|客户说|for example|for instance|case study|worked with|when i was|one of (?:my|our)|\bstory\b",
    "counter_example": r"不要|避免|切忌|错误|误区|陷阱|失败|千万|以为|mistake|avoid|don['’]t|\bnever\b|wrong|\bfail|\btrap|problem with|instead of",
    "term": r"是指|指的是|叫做|称为|定义|所谓|defined? as|definition|refers? to|\bmeans\b|what is|we call",
}


def plan_brief(plan: TaskPlan) -> str:
    return json.dumps(
        {"名称": plan.name_zh, "目标": plan.goal, "输入": plan.inputs, "输出": plan.outputs, "需要的知识": plan.knowledge_needs},
        ensure_ascii=False,
    )


def render_chunks(chunks: list[Chunk]) -> str:
    return "\n\n".join(f"[{c.id}]（{c.section}）\n{c.text}" for c in chunks)


def batches(chunks: list[Chunk], limit: int = BATCH_CHARS) -> list[list[Chunk]]:
    out, cur, size = [], [], 0
    for c in chunks:
        if cur and size + len(c.text) > limit:
            out.append(cur)
            cur, size = [], 0
        cur.append(c)
        size += len(c.text)
    if cur:
        out.append(cur)
    return out


# ---------- 阶段 0 ----------
def _overview_from(data: dict, plan: TaskPlan) -> Overview:
    return Overview(
        thesis=str(data.get("thesis") or plan.goal),
        skeleton=[str(x) for x in data.get("skeleton") or []],
        key_tasks=[str(x) for x in data.get("key_tasks") or []][:12],
        limits=[str(x) for x in data.get("limits") or []],
    )


def overview(llm: LLM, plan: TaskPlan, chunks: list[Chunk], *, concurrency: int = 4) -> Overview:
    """读完全部资料再下结论：长资料先分段理解，最后汇总成一份骨架和任务清单。"""
    parts = batches(chunks, OVERVIEW_BATCH_CHARS)

    def read(part: list[Chunk]) -> dict:
        user = f"需求计划：{plan_brief(plan)}\n\n资料：\n{render_chunks(part)}"
        return ask_json(llm, "overview", overview_prompt(), user, context={"plan": plan.model_dump(), "chunks": [c.model_dump() for c in part]})

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        partial = list(pool.map(read, parts))
    if len(partial) == 1:
        return _overview_from(partial[0], plan)
    user = f"需求计划：{plan_brief(plan)}\n\n各部分的理解：\n{json.dumps(partial, ensure_ascii=False)}"
    return _overview_from(ask_json(llm, "overview", overview_merge_prompt(), user, context={"plan": plan.model_dump(), "chunks": [c.model_dump() for c in chunks[:30]]}), plan)


# ---------- 阶段 1 ----------
def chunks_for(kind: str, chunks: list[Chunk], limit: int) -> list[Chunk]:
    """方法和原则通读全文；其余按信号词取最集中的块，并带上前后文。资料不长时一律通读。"""
    if kind not in SIGNALS or len(chunks) <= limit * 2:
        return chunks
    pattern = re.compile(SIGNALS[kind], re.I)
    hits = [(len(pattern.findall(c.text)), -i) for i, c in enumerate(chunks)]
    picked = [chunks[-i] for n, i in sorted(hits, reverse=True)[:limit] if n]
    return with_neighbors(picked, chunks) if picked else chunks


def extract(
    llm: LLM, plan: TaskPlan, ov: Overview, chunks: list[Chunk], *, concurrency: int = 4, limit: int = 24,
    kinds: tuple[str, ...] | None = None, focus: str = "", existing: list[Candidate] | None = None, on_batch: Callable[[int, int], None] | None = None,
) -> tuple[list[Candidate], list[str]]:
    """返回（候选，读取失败的说明）。失败的批次会对半拆开重试，仍失败就如实报告，不当成“没有内容”。"""
    jobs = [(kind, batch) for kind in kinds or tuple(EXTRACTOR_FILES) for batch in batches(chunks if focus else chunks_for(kind, chunks, limit))]

    def ask(kind: str, batch: list[Chunk]) -> list[dict]:
        user = (
            f"需求计划：{plan_brief(plan)}\n\n资料概览：{ov.model_dump_json()}\n\n"
            + (f"这次是补读。前一轮没有找到下面这项任务的做法，请只找和它有关的内容，没有就输出空数组：{focus}\n\n" if focus else "")
            + f"资料（按块编号引用）：\n{render_chunks(batch)}"
        )
        data = ask_json(llm, f"extract:{kind}", extractor_prompt(kind), user, context={"kind": kind, "plan": plan.model_dump(), "chunks": [c.model_dump() for c in batch]})
        items = data.get("candidates") if isinstance(data, dict) else data
        return [x for x in items or [] if isinstance(x, dict)]

    def run(job: tuple[str, list[Chunk]]) -> tuple[str, list[dict], list[str]]:
        kind, batch = job
        try:
            return kind, ask(kind, batch), []
        except LLMError:
            pass
        mid = (len(batch) + 1) // 2
        items, failed = [], []
        for half in filter(None, (batch[:mid], batch[mid:])):
            try:
                items += ask(kind, half)
            except LLMError as exc:
                failed.append(f"{KIND_ZH[kind]}提取没能读完 {half[0].id} 到 {half[-1].id}：{exc}")
        return kind, items, failed

    results = []
    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        for r in pool.map(run, jobs):
            results.append(r)
            if on_batch:
                on_batch(len(results), len(jobs))
    counters: dict[str, int] = {}
    seen: set[tuple[str, str]] = set()
    for c in existing or []:
        counters[c.type] = max(counters.get(c.type, 0), int(c.id[1:]))
        seen.add((c.type, normalize(c.source_quote)))
    out: list[Candidate] = []
    failures = [f for _, _, fs in results for f in fs]
    if jobs and not any(items for _, items, _ in results) and len(failures) >= len(jobs):
        raise LLMError(f"资料提取全部失败：{failures[0]}")
    for kind, items, _ in results:
        for item in items:
            quote = str(item.get("source_quote") or "").strip()
            key = (kind, normalize(quote))
            if quote and key in seen:  # 相邻批次重叠时，同一句话只算一次
                continue
            seen.add(key)
            counters[kind] = counters.get(kind, 0) + 1
            try:
                out.append(
                    Candidate(
                        id=f"{PREFIX[kind]}{counters[kind]:02d}",
                        type=kind,
                        title=str(item.get("title") or "")[:60] or "未命名",
                        chunk_id=item.get("chunk_id"),
                        source_quote=quote,
                        summary=str(item.get("summary") or ""),
                        steps=[str(s) for s in item.get("steps") or []],
                        conditions=str(item.get("conditions") or ""),
                    )
                )
            except ValidationError:
                continue
    return out, failures


# ---------- 查漏补读 ----------
def map_tasks(llm: LLM, plan: TaskPlan, ov: Overview, candidates: list[Candidate]) -> tuple[list[TaskCoverage], dict[str, list[str]]]:
    """逐项对照关键任务清单；返回去向，以及没有候选的任务该用哪些词回原文找。"""
    tasks = ov.key_tasks or [plan.goal]
    units = [{"id": c.id, "title": c.title, "summary": c.summary[:80]} for c in candidates if c.type in UNIT_TYPES]
    user = f"关键任务：\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(tasks, 1)) + f"\n\n候选做法：\n{json.dumps(units, ensure_ascii=False)}"
    data = ask_json(llm, "coverage", coverage_prompt(), user, context={"tasks": tasks, "candidates": units})
    ids = {u["id"] for u in units}
    rows = {r.get("index"): r for r in (data.get("tasks") if isinstance(data, dict) else None) or [] if isinstance(r, dict)}
    coverage, terms = [], {}
    for i, task in enumerate(tasks, 1):
        row = rows.get(i, {})
        found = [x for x in row.get("candidate_ids") or [] if x in ids]
        coverage.append(TaskCoverage(task=task, candidate_ids=found, status="reference" if found else "gap"))
        if not found:
            terms[task] = [str(x) for x in row.get("search_terms") or []][:12]
    return coverage, terms


def reread_gaps(llm: LLM, plan: TaskPlan, ov: Overview, chunks: list[Chunk], coverage: list[TaskCoverage], terms: dict[str, list[str]], candidates: list[Candidate], *, concurrency: int = 4) -> tuple[list[Candidate], list[str]]:
    added: list[Candidate] = []
    failures: list[str] = []
    for row in coverage:
        if row.status != "gap":
            continue
        row.reread = True
        hits = search_chunks(chunks, " ".join([row.task, *terms.get(row.task, [])]), 6)
        if not hits:
            continue
        found, failed = extract(llm, plan, ov, with_neighbors(hits, chunks), concurrency=concurrency, kinds=UNIT_TYPES, focus=row.task, existing=candidates + added)
        failures += failed
        kept, _ = check_sources(found, {c.id: c for c in chunks})
        added += kept
        row.candidate_ids = [c.id for c in kept]
        if kept:
            row.status = "reference"
    return added, failures


def settle_coverage(coverage: list[TaskCoverage], units: list[Candidate], group_tasks: dict[str, list[int]]) -> None:
    used = {i for u in units for i in (u.id, *u.members)}
    done = {n for tasks in group_tasks.values() for n in tasks}
    for i, row in enumerate(coverage, 1):
        if i in done or used & set(row.candidate_ids):
            row.status = "covered"


# ---------- 阶段 1.5 ----------
_QUOTE_CHARS = str.maketrans({"\u201c": '"', "\u201d": '"', "\u2018": "'", "\u2019": "'", "\u2014": "-", "\u2013": "-", "\u300c": '"', "\u300d": '"'})


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_QUOTE_CHARS).lower()
    return re.sub(r"[\s\"'“”‘’]+", "", text)


def quote_too_long(quote: str) -> bool:
    cjk = len(re.findall(r"[\u4e00-\u9fff]", quote))
    words = len(re.findall(r"[A-Za-z]+", quote))
    return cjk > MAX_QUOTE_CJK or words > MAX_QUOTE_WORDS


def clip_quote(quote: str, limit: int = MAX_QUOTE_CHARS) -> str:
    """把已核对的引文裁到上限以内：优先保留完整句子，首句就超长时在词边界截断。"""
    size = lambda s: len(re.sub(r"\s+", "", s))  # noqa: E731
    if size(quote) <= limit:
        return quote
    kept = ""
    for sentence in re.findall(r".+?(?:[。！？；]|[.!?](?=\s|$)|$)", quote, re.S):
        if size(kept + sentence) > limit:
            break
        kept += sentence
    if kept.strip():
        return kept.strip()
    for token in re.findall(r"[A-Za-z0-9'’-]+|\s+|.", quote, re.S):
        if size(kept + token) > limit - 2:
            break
        kept += token
    return kept.strip() + "……"


def quote_in_source(quote: str, chunk: Chunk | None) -> bool:
    if not quote or chunk is None:
        return False
    parts = [p for p in re.split(r"\.\.\.|…+", quote) if normalize(p)]
    hay = normalize(chunk.text)
    return bool(parts) and all(normalize(p) in hay for p in parts)


def check_sources(candidates: list[Candidate], chunk_map: dict[str, Chunk]) -> tuple[list[Candidate], list[Verdict]]:
    """V1 的确定性部分：引文必须逐字出现在资料里，且不超长。原句确实存在、只是块编号写错的，改正编号。"""
    kept, rejected = [], []
    for c in candidates:
        if not quote_in_source(c.source_quote, chunk_map.get(c.chunk_id or "")) and len(normalize(c.source_quote)) >= 12:
            home = next((k for k in chunk_map.values() if quote_in_source(c.source_quote, k)), None)
            if home:
                c.chunk_id = home.id
        if quote_in_source(c.source_quote, chunk_map.get(c.chunk_id or "")) and not quote_too_long(c.source_quote):
            c.source_quote = clip_quote(c.source_quote)
            kept.append(c)
        else:
            reason = "引文超长" if c.source_quote and quote_too_long(c.source_quote) else "引文在资料里找不到"
            rejected.append(Verdict(candidate_id=c.id, decision="rejected", v1_source=False, v2_executable=False, v3_gain=False, reason=reason))
    return kept, rejected


def verify(llm: LLM, plan: TaskPlan, candidates: list[Candidate], *, concurrency: int = 4) -> list[Verdict]:
    """分批过三重验证。这里只判断够不够格，不管数量；去重和取舍留给 group_units。"""
    units = [c for c in candidates if c.type in UNIT_TYPES]
    parts = [units[i : i + VERIFY_BATCH] for i in range(0, len(units), VERIFY_BATCH)]

    def judge(part: list[Candidate]) -> list[Verdict]:
        payload = [c.model_dump(include={"id", "type", "title", "source_quote", "summary", "steps", "conditions"}) for c in part]
        user = f"需求计划：{plan_brief(plan)}\n\n候选单元：\n{json.dumps(payload, ensure_ascii=False)}"
        data = ask_json(llm, "verify", verify_prompt(), user, context={"plan": plan.model_dump(), "candidates": payload})
        found: dict[str, Verdict] = {}
        for item in (data.get("verdicts") if isinstance(data, dict) else data) or []:
            try:
                v = Verdict(**{**item, "merged_into": None, "v1_source": bool(item.get("v1_source", True))})
            except (ValidationError, TypeError):
                continue
            if v.decision == "verified" and not (v.v1_source and v.v2_executable and v.v3_gain):
                v.decision = "reference"  # 三重验证必须全部通过
            found[v.candidate_id] = v
        # 模型漏判的按“待核查”处理，不静默晋级也不静默丢弃
        return [found.get(c.id) or Verdict(candidate_id=c.id, decision="needs_review", v1_source=True, v2_executable=False, v3_gain=False, reason="验证阶段未给出结论") for c in part]

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        return [v for part in pool.map(judge, parts) for v in part]


def group_units(llm: LLM, plan: TaskPlan, ov: Overview, candidates: list[Candidate], verdicts: list[Verdict], *, max_units: int = 12) -> tuple[list[Candidate], dict[str, list[int]]]:
    """把讲同一件事的合格候选并成一个方法，保留全部出处；落选的写明原因。"""
    by_id = {c.id: c for c in candidates}
    verdict = {v.candidate_id: v for v in verdicts}
    passed = [by_id[v.candidate_id] for v in verdicts if v.decision == "verified"]
    if not passed:
        return [], {}
    tasks = ov.key_tasks or [plan.goal]
    payload = [{"id": c.id, "type": c.type, "title": c.title, "summary": c.summary, "steps": len(c.steps)} for c in passed]
    user = (
        f"需求计划：{plan_brief(plan)}\n\n关键任务：\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(tasks, 1))
        + f"\n\n通过验证的候选：\n{json.dumps(payload, ensure_ascii=False)}"
    )
    data = ask_json(llm, "group", group_prompt().replace("{max_units}", str(max_units)), user, context={"candidates": payload, "max_units": max_units})
    free = {c.id for c in passed}
    units: list[Candidate] = []
    group_tasks: dict[str, list[int]] = {}
    for g in (data.get("groups") if isinstance(data, dict) else data) or []:
        if not isinstance(g, dict) or g.get("id") not in free or len(units) >= max_units:
            continue
        head = by_id[g["id"]]
        free.discard(head.id)
        members = [m for m in dict.fromkeys(g.get("members") or []) if m in free]
        free -= set(members)
        units.append(head.model_copy(update={"title": str(g.get("title") or head.title)[:60], "members": members}))
        group_tasks[head.id] = [n for n in g.get("tasks") or [] if isinstance(n, int) and 1 <= n <= len(tasks)]
        for m in members:
            verdict[m].merged_into = head.id
    if not units:
        raise LLMError("合并阶段没有给出可用的方法")
    for cid in free:
        verdict[cid].decision = "reference"
        verdict[cid].reason += "（合格，但对这次需求不是最重要的，转为参考）"
    return units, group_tasks


# ---------- 阶段 2 ----------
def _slug(text: str, fallback: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-")
    return s or fallback


def _related(unit: Candidate, support: list[Candidate], chunk_ids: set[str]) -> list[Candidate]:
    """挑和这个方法最相关的案例、反例和术语：同一处出现的优先，其次看中文概述的重合。"""
    q = _terms(f"{unit.title} {unit.summary}")
    score = lambda c: (c.chunk_id in chunk_ids) * 5 + sum(min(n, q[k]) for k, n in _terms(f"{c.title} {c.summary}").items())  # noqa: E731
    ranked = sorted(((score(c), -i, c) for i, c in enumerate(support)), key=lambda x: x[:2], reverse=True)
    return [c for s, _, c in ranked[:MAX_CARD_SUPPORT] if s > 0]


def write_cards(llm: LLM, plan: TaskPlan, units: list[Candidate], candidates: list[Candidate], chunk_map: dict[str, Chunk], *, concurrency: int = 4, on_card: Callable[[str], None] | None = None) -> tuple[list[Card], list[str]]:
    """返回（能力卡，没写成的方法）。每张卡看得到这个方法的全部出处，而不只是第一条引文。"""
    by_id = {c.id: c for c in candidates}
    support = [c for c in candidates if c.type not in UNIT_TYPES]
    where = lambda c: f"{c.source_id} · {c.section}"  # noqa: E731

    def run(unit: Candidate) -> Card | None:
        members = [by_id[m] for m in unit.members if m in by_id]
        own = [chunk_map[i] for i in dict.fromkeys(c.chunk_id for c in (unit, *members)) if i in chunk_map]
        chunks = own[:MAX_CARD_CHUNKS]
        r_source = where(own[0]) if own else "未知来源"
        fields = {"id", "type", "title", "summary", "source_quote", "steps", "conditions", "chunk_id"}
        related = [c.model_dump(include=fields) for c in _related(unit, support, {c.id for c in own})]
        user = (
            f"需求计划：{plan_brief(plan)}\n\n要写成能力卡的方法：\n{unit.model_dump_json(exclude={'members'})}\n\n"
            f"资料里讲同一方法的其他说法（条件和步骤要合并进来，互相矛盾时在 B 段写明）：\n{json.dumps([m.model_dump(include=fields) for m in members], ensure_ascii=False)}\n\n"
            f"这些说法所在的原文：\n{render_chunks(chunks)}\n\n"
            f"可用于 A1/B 段的案例、反例和术语：\n{json.dumps(related, ensure_ascii=False)}"
        )
        data = None
        for _ in range(2):
            try:
                data = ask_json(llm, "card", card_prompt(), user, context={"plan": plan.model_dump(), "unit": unit.model_dump()})
                break
            except LLMError:
                continue
        if not isinstance(data, dict):
            return None
        data["r_quote"] = unit.source_quote  # R 段以验证过的引文为准
        data["r_source"] = r_source
        data["r_more"] = list(dict.fromkeys(where(c) for c in own if where(c) != r_source))[:6]
        data["slug"] = _slug(str(data.get("slug") or ""), f"card-{unit.id}")
        steps = [CardStep(**s) for s in data.get("e_steps") or [] if isinstance(s, dict) and s.get("title") and s.get("detail")]
        if not steps and unit.steps:
            steps = [CardStep(title=s[:30], detail=s) for s in unit.steps]
        try:
            card = Card(**{**data, "e_steps": steps, "title": str(data.get("title") or unit.title)})
        except ValidationError:
            return None
        if on_card and card.e_steps:
            on_card(card.title)
        return card if card.e_steps else None

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        written = list(pool.map(run, units))
    cards = [c for c in written if c]
    lost = [u.title for u, c in zip(units, written) if c is None]
    seen: set[str] = set()
    for card in cards:  # slug 去重
        base, n = card.slug, 2
        while card.slug in seen:
            card.slug = f"{base}-{n}"
            n += 1
        seen.add(card.slug)
    return cards, lost
