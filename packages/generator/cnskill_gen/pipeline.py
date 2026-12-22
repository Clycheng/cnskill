"""把各阶段串起来：需求 → 计划（追问）→ 资料 → 蒸馏 → 组装 → 测试设计 → 生成包 → 校验。"""
from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from . import distill
from .assemble import assemble, knowledge_notes, make_tests
from .build import build_package
from .cache import FetchCache, sha256
from .chunk import chunk_source, select_chunks
from .llm import LLM
from .models import Document, Event, Section, Source, TaskPlan
from .parse import ParseError, parse_bytes
from .plan import make_plan
from .retrieve import RawDoc
from .retrieve.search import NoSearch, SearchProvider
from .retrieve.upload import load_upload
from .retrieve.url import FetchError, fetch_url
from .validate import Report, validate_package


class NeedsInput(Exception):
    def __init__(self, plan: TaskPlan):
        super().__init__("需要补充信息")
        self.plan = plan


@dataclass
class Upload:
    path: Path
    filename: str


@dataclass
class JobInput:
    requirement: str
    answers: dict[str, str] = field(default_factory=dict)
    uploads: list[Upload] = field(default_factory=list)
    urls: list[str] = field(default_factory=list)
    use_search: bool = False
    slug: str | None = None  # 给已有 Skill 生成新版本时固定 slug
    skip_questions: bool = False


@dataclass
class PipelineConfig:
    data_dir: Path
    max_chunks: int = 24
    max_units: int = 8
    max_search_results: int = 6
    concurrency: int = 4
    judge: bool = False
    min_pass_rate: float = 0.8
    allow_private_urls: bool = False


class SourcesUnavailable(RuntimeError):
    """用户指定了资料，但全部读取失败。不能悄悄改用模型已有知识。"""


@dataclass
class JobResult:
    plan: TaskPlan
    package_dir: Path
    sources: list[Source]
    report: Report
    stats: dict


Emit = Callable[[Event], None]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _to_source(raw: RawDoc, sid: str, kind: str) -> Source:
    doc = parse_bytes(raw.data, filename=raw.filename, content_type=raw.content_type, fallback_title=raw.title_hint or raw.url or "未命名资料")
    if raw.title_hint and doc.title in (raw.filename, "未命名资料"):
        doc.title = raw.title_hint
    return Source(id=sid, title=doc.title[:120], author=doc.author, kind=kind, url=raw.url, path=raw.filename if kind == "upload" else None, fetched_at=raw.fetched_at or _now(), content_hash=sha256(raw.data), document=doc)


def gather_sources(job: JobInput, plan: TaskPlan, search: SearchProvider, cfg: PipelineConfig, emit: Emit) -> list[Source]:
    cache = FetchCache(cfg.data_dir / "cache" / "fetch")
    sources: list[Source] = []

    def add(raw_loader, kind: str, label: str) -> None:
        sid = f"S{len(sources) + 1:02d}"
        try:
            raw = raw_loader()
            src = _to_source(raw, sid, kind)
        except (FetchError, ParseError, OSError) as exc:
            emit(Event(stage="retrieve", message=f"跳过 {label}：{exc}", progress=0.2, level="warning"))
            return
        except Exception as exc:  # 损坏的文件可能抛出各种解析异常
            emit(Event(stage="retrieve", message=f"跳过 {label}：文件无法解析（{exc.__class__.__name__}）", progress=0.2, level="warning"))
            return
        if any(s.content_hash == src.content_hash for s in sources):
            return
        sources.append(src)
        emit(Event(stage="retrieve", message=f"已读取 {sid}《{src.title}》，{len(src.document.sections)} 节", progress=0.2))

    for up in job.uploads:
        add(lambda up=up: load_upload(up.path, up.filename), "upload", up.filename)
    for url in job.urls:
        add(lambda url=url: fetch_url(url, cache=cache, allow_private=cfg.allow_private_urls), "url", url)
    if job.use_search and not isinstance(search, NoSearch):
        seen = set(job.urls)
        for q in plan.search_queries:
            try:
                results = search.search(q, limit=3)
            except Exception as exc:
                emit(Event(stage="retrieve", message=f"搜索“{q}”失败：{exc.__class__.__name__}", progress=0.2, level="warning"))
                continue
            for r in results:
                if r.url in seen or len([s for s in sources if s.kind == "search"]) >= cfg.max_search_results:
                    continue
                seen.add(r.url)

                def loader(r=r):
                    raw = fetch_url(r.url, cache=cache, allow_private=cfg.allow_private_urls, kind="search")
                    raw.title_hint = r.title
                    return raw

                add(loader, "search", r.url)
    elif job.use_search:
        emit(Event(stage="retrieve", message="没有配置搜索服务（SEARCH_PROVIDER），跳过联网搜索", progress=0.2, level="warning"))
    return sources


def run_pipeline(job: JobInput, *, llm: LLM, search: SearchProvider, cfg: PipelineConfig, allocate: Callable[[TaskPlan], tuple[Path, str]], emit: Emit) -> JobResult:
    """allocate 在计划确定后被调用一次，返回 (输出目录, 版本号)。"""
    # 1. 需求拆解
    emit(Event(stage="plan", message="正在拆解需求", progress=0.02))
    materials = [u.filename for u in job.uploads] + job.urls
    plan = make_plan(llm, job.requirement, job.answers, materials)
    if plan.questions and not job.answers and not job.skip_questions:
        raise NeedsInput(plan)
    if job.slug:
        plan.slug = job.slug
    emit(Event(stage="plan", message=f"计划：{plan.name_zh}（{plan.slug}），目标：{plan.goal}", progress=0.08))

    # 2. 资料
    emit(Event(stage="retrieve", message="正在获取资料", progress=0.1))
    sources = gather_sources(job, plan, search, cfg, emit)
    if not sources and (job.uploads or job.urls):
        raise SourcesUnavailable("你给的资料一份都没读到，已停止生成。请看过程记录里的原因，换一个网址或改为上传文件。")
    if not sources:
        emit(Event(stage="retrieve", message="没有可用的外部资料，改为整理模型已有知识（结果会标注“未核对外部来源”）", progress=0.2, level="warning"))
        sections = knowledge_notes(llm, plan)
        notes = "\n\n".join(f"{s.get('title', '')}\n{s['text']}" for s in sections)
        sources = [
            Source(
                id="S01",
                title=f"{plan.name_zh}：模型已有知识整理（未核对外部来源）",
                kind="model_knowledge",
                fetched_at=_now(),
                content_hash=sha256(notes.encode()),
                document=Document(title="模型已有知识整理", sections=[Section(title=str(s.get("title") or f"第 {i} 节"), text=str(s["text"])) for i, s in enumerate(sections, 1)]),
            )
        ]

    # 3. 切块与挑选
    all_chunks = [c for s in sources for c in chunk_source(s)]
    query = " ".join([job.requirement, plan.goal, *plan.knowledge_needs])
    chunks = select_chunks(all_chunks, query, cfg.max_chunks)
    chunk_map = {c.id: c for c in chunks}
    emit(Event(stage="parse", message=f"共 {len(all_chunks)} 块资料，选出最相关的 {len(chunks)} 块", progress=0.25))

    # 4. 蒸馏
    emit(Event(stage="distill", message="阶段 0：整体理解资料", progress=0.28))
    ov = distill.overview(llm, plan, chunks)
    emit(Event(stage="distill", message="阶段 1：五路并行抽取（框架、原则、案例、反例、术语）", progress=0.32))
    candidates = distill.extract(llm, plan, ov, chunks, concurrency=cfg.concurrency)
    kept, rejected = distill.check_sources(candidates, chunk_map)
    emit(Event(stage="distill", message=f"抽出 {len(candidates)} 条候选，{len(rejected)} 条引文对不上原文被淘汰", progress=0.5))
    emit(Event(stage="distill", message="阶段 1.5：三重验证（来源、可执行性、任务增益）", progress=0.52))
    verdicts = distill.verify(llm, plan, kept, max_units=cfg.max_units)
    verified_ids = {v.candidate_id for v in verdicts if v.decision == "verified" and not v.merged_into}
    units = [c for c in kept if c.id in verified_ids]
    support = [c for c in kept if c.type not in distill.UNIT_TYPES]
    emit(Event(stage="distill", message=f"{len(units)} 个方法通过三重验证", progress=0.58))
    emit(Event(stage="distill", message="阶段 2：写 RIA++ 能力卡", progress=0.6))
    cards = distill.write_cards(llm, plan, units, support, chunk_map, concurrency=cfg.concurrency, on_card=lambda t: emit(Event(stage="distill", message=f"能力卡：{t}", progress=0.65)))
    used = {c.chunk_id for c in units if c.chunk_id}
    for s in sources:
        s.used_sections = sorted({chunk_map[cid].section for cid in used if cid in chunk_map and chunk_map[cid].source_id == s.id})

    # 5. 组装与测试设计
    emit(Event(stage="build", message="组装 Skill 内容", progress=0.72))
    spec = assemble(llm, plan, ov, cards)
    emit(Event(stage="build", message="阶段 4：设计触发与输出测试", progress=0.78))
    tests = make_tests(llm, plan, spec)
    out_dir, version = allocate(plan)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    build_package(out_dir, plan=plan, spec=spec, cards=cards, tests=tests, sources=sources, version=version, mode=llm.mode, model=llm.model)
    emit(Event(stage="build", message=f"已生成 Skill 包：{len(cards)} 张能力卡、{len(tests)} 个测试用例", progress=0.82))

    # 6. 校验
    emit(Event(stage="validate", message="校验结构、安全和原文复制，并试跑测试用例", progress=0.85))
    report = validate_package(out_dir, llm=llm, chunks=[c for c in all_chunks if sources_by_id(sources).get(c.source_id, "") != "model_knowledge"], judge=cfg.judge, min_pass_rate=cfg.min_pass_rate, concurrency=cfg.concurrency)
    manifest_path = out_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["validation"] = {
        "passed": report.passed,
        "checked_at": report.checked_at,
        "tests_passed": report.tests.get("passed", 0),
        "tests_total": report.tests.get("total", 0),
        "judge_score": report.judge_score,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir.parent / f"{out_dir.name}.report.json").write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    level = "info" if report.passed else "warning"
    summary = f"校验{'通过' if report.passed else '未通过'}：测试 {report.tests.get('passed', 0)}/{report.tests.get('total', 0)}"
    if report.errors:
        summary += "；问题：" + "；".join(report.errors[:3])
    emit(Event(stage="validate", message=summary, progress=1.0, level=level))
    stats = {
        "sources": len(sources),
        "chunks_total": len(all_chunks),
        "chunks_used": len(chunks),
        "candidates": len(candidates),
        "rejected_quotes": len(rejected),
        "verified": len(units),
        "cards": len(cards),
        "tests": len(tests),
        "overview": ov.model_dump(),
        "verdicts": [v.model_dump() for v in verdicts + rejected],
    }
    return JobResult(plan=plan, package_dir=out_dir, sources=sources, report=report, stats=stats)


def sources_by_id(sources: list[Source]) -> dict[str, str]:
    return {s.id: s.kind for s in sources}

