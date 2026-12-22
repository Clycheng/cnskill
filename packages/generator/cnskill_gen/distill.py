"""蒸馏：仓颉 RIA-TV++ 的阶段 0（整体理解）、1（五路抽取）、1.5（三重验证）、2（RIA++ 能力卡）。"""
from __future__ import annotations

import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from pydantic import ValidationError

from .llm import LLM, LLMError, ask_json
from .models import Candidate, Card, CardStep, Chunk, Overview, TaskPlan, Verdict
from .prompts import EXTRACTOR_FILES, card_prompt, extractor_prompt, overview_prompt, verify_prompt

BATCH_CHARS = 12000
MAX_QUOTE_CJK = 150
MAX_QUOTE_WORDS = 100
MAX_QUOTE_CHARS = 140  # 写进 Skill 的引文上限（不计空白），低于复制检查的 150
PREFIX = {"framework": "f", "principle": "p", "case": "c", "counter_example": "x", "term": "t"}
UNIT_TYPES = ("framework", "principle")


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
def overview(llm: LLM, plan: TaskPlan, chunks: list[Chunk]) -> Overview:
    # 每块只取开头，控制长度
    sample = [Chunk(id=c.id, source_id=c.source_id, section=c.section, text=c.text[:600]) for c in chunks[:30]]
    user = f"需求计划：{plan_brief(plan)}\n\n资料片段：\n{render_chunks(sample)}"
    data = ask_json(llm, "overview", overview_prompt(), user, context={"plan": plan.model_dump(), "chunks": [c.model_dump() for c in sample]})
    return Overview(
        thesis=str(data.get("thesis") or plan.goal),
        skeleton=[str(x) for x in data.get("skeleton") or []],
        key_tasks=[str(x) for x in data.get("key_tasks") or []],
        limits=[str(x) for x in data.get("limits") or []],
    )


# ---------- 阶段 1 ----------
def extract(llm: LLM, plan: TaskPlan, ov: Overview, chunks: list[Chunk], *, concurrency: int = 4) -> list[Candidate]:
    jobs = [(kind, batch) for kind in EXTRACTOR_FILES for batch in batches(chunks)]

    def run(job: tuple[str, list[Chunk]]) -> tuple[str, list[dict]]:
        kind, batch = job
        user = (
            f"需求计划：{plan_brief(plan)}\n\n资料概览：{ov.model_dump_json()}\n\n"
            f"资料（按块编号引用）：\n{render_chunks(batch)}"
        )
        try:
            data = ask_json(llm, f"extract:{kind}", extractor_prompt(kind), user, context={"kind": kind, "plan": plan.model_dump(), "chunks": [c.model_dump() for c in batch]})
        except LLMError:
            return kind, []
        items = data.get("candidates") if isinstance(data, dict) else data
        return kind, [x for x in items or [] if isinstance(x, dict)]

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        results = list(pool.map(run, jobs))
    counters: dict[str, int] = {}
    out: list[Candidate] = []
    for kind, items in results:
        for item in items:
            counters[kind] = counters.get(kind, 0) + 1
            try:
                out.append(
                    Candidate(
                        id=f"{PREFIX[kind]}{counters[kind]:02d}",
                        type=kind,
                        title=str(item.get("title") or "")[:60] or "未命名",
                        chunk_id=item.get("chunk_id"),
                        source_quote=str(item.get("source_quote") or "").strip(),
                        summary=str(item.get("summary") or ""),
                        steps=[str(s) for s in item.get("steps") or []],
                        conditions=str(item.get("conditions") or ""),
                    )
                )
            except ValidationError:
                continue
    return out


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
    """V1 的确定性部分：引文必须逐字出现在它声称的那一块里，且不超长。"""
    kept, rejected = [], []
    for c in candidates:
        if quote_in_source(c.source_quote, chunk_map.get(c.chunk_id or "")) and not quote_too_long(c.source_quote):
            c.source_quote = clip_quote(c.source_quote)
            kept.append(c)
        else:
            reason = "引文超长" if c.source_quote and quote_too_long(c.source_quote) else "引文在所注明的资料块中找不到"
            rejected.append(Verdict(candidate_id=c.id, decision="rejected", v1_source=False, v2_executable=False, v3_gain=False, reason=reason))
    return kept, rejected


def verify(llm: LLM, plan: TaskPlan, candidates: list[Candidate], *, max_units: int = 8) -> list[Verdict]:
    units = [c for c in candidates if c.type in UNIT_TYPES]
    if not units:
        return []
    payload = [c.model_dump(include={"id", "type", "title", "source_quote", "summary", "steps", "conditions"}) for c in units]
    user = f"需求计划：{plan_brief(plan)}\n\n候选单元：\n{json.dumps(payload, ensure_ascii=False)}"
    data = ask_json(llm, "verify", verify_prompt().replace("{max_units}", str(max_units)), user, context={"plan": plan.model_dump(), "candidates": payload, "max_units": max_units})
    ids = {c.id for c in units}
    verdicts: dict[str, Verdict] = {}
    for item in (data.get("verdicts") if isinstance(data, dict) else data) or []:
        try:
            v = Verdict(**{**item, "v1_source": bool(item.get("v1_source", True))})
        except (ValidationError, TypeError):
            continue
        if v.candidate_id in ids:
            if v.merged_into and v.merged_into not in ids:
                v.merged_into = None
            if v.decision == "verified" and not (v.v1_source and v.v2_executable and v.v3_gain):
                v.decision = "reference"  # 三重验证必须全部通过
            verdicts[v.candidate_id] = v
    for c in units:  # 模型漏判的按“参考”处理，不静默晋级
        verdicts.setdefault(c.id, Verdict(candidate_id=c.id, decision="reference", v1_source=True, v2_executable=False, v3_gain=False, reason="验证阶段未给出结论"))
    verified = [v for v in verdicts.values() if v.decision == "verified" and not v.merged_into]
    for v in verified[max_units:]:
        v.decision, v.reason = "reference", v.reason + "（超出能力数量上限，转为参考）"
    return list(verdicts.values())


# ---------- 阶段 2 ----------
def _slug(text: str, fallback: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-")
    return s or fallback


def write_cards(llm: LLM, plan: TaskPlan, units: list[Candidate], support: list[Candidate], chunk_map: dict[str, Chunk], *, concurrency: int = 4, on_card: Callable[[str], None] | None = None) -> list[Card]:
    support_payload = [c.model_dump(include={"id", "type", "title", "summary", "source_quote", "chunk_id"}) for c in support]

    def run(unit: Candidate) -> Card | None:
        chunk = chunk_map.get(unit.chunk_id or "")
        r_source = f"{chunk.source_id} · {chunk.section}" if chunk else "未知来源"
        user = (
            f"需求计划：{plan_brief(plan)}\n\n要写成能力卡的方法：\n{unit.model_dump_json()}\n\n"
            f"引文所在资料块（{r_source}）：\n{chunk.text if chunk else ''}\n\n"
            f"可用于 A1/B 段的案例、反例和术语：\n{json.dumps(support_payload, ensure_ascii=False)}"
        )
        try:
            data = ask_json(llm, "card", card_prompt(), user, context={"plan": plan.model_dump(), "unit": unit.model_dump(), "chunk": chunk.model_dump() if chunk else None, "support": support_payload})
        except LLMError:
            return None
        data["r_quote"] = unit.source_quote  # R 段以验证过的引文为准
        data["r_source"] = r_source
        data["slug"] = _slug(str(data.get("slug") or ""), f"card-{unit.id}")
        steps = [CardStep(**s) for s in data.get("e_steps") or [] if isinstance(s, dict) and s.get("title") and s.get("detail")]
        if not steps and unit.steps:
            steps = [CardStep(title=s[:30], detail=s) for s in unit.steps]
        try:
            card = Card(**{**data, "e_steps": steps, "title": str(data.get("title") or unit.title)})
        except ValidationError:
            return None
        if on_card:
            on_card(card.title)
        return card if card.e_steps else None

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        cards = [c for c in pool.map(run, units) if c]
    seen: set[str] = set()
    for card in cards:  # slug 去重
        base, n = card.slug, 2
        while card.slug in seen:
            card.slug = f"{base}-{n}"
            n += 1
        seen.add(card.slug)
    return cards
