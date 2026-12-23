"""把各阶段串起来：需求 → 计划（追问）→ 资料 → 蒸馏 → 组装 → 测试设计 → 生成包 → 校验。"""
from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Callable, Literal

from . import distill
from .assemble import assemble, knowledge_notes, make_tests
from .build import build_package
from .cache import FetchCache, sha256
from .chunk import chunk_source
from .cost import FREE, BudgetExceeded, Meter, Metered, estimate, metered
from .llm import LLM
from .models import Candidate, Card, Chunk, Document, Event, Overview, Section, Source, TaskCoverage, TaskPlan
from .parse import ParseError, parse_bytes
from .plan import make_plan
from .retrieve import RawDoc
from .retrieve.books import CatalogsUnreachable, find_books
from .retrieve.books.catalogs import default_catalogs
from .retrieve.media import ApiTranscriber, MediaError, is_media, to_srt
from .retrieve.search import NoSearch, SearchProvider
from .retrieve.upload import load_upload
from .retrieve.url import FetchError, fetch_url
from .refine import Draft, test_and_refine
from .validate import Report, check_static, make_report
from .validate.copyright import cut_copies, shingles_of


class NeedsInput(Exception):
    def __init__(self, plan: TaskPlan):
        super().__init__("需要补充信息")
        self.plan = plan


@dataclass
class Upload:
    path: Path | None
    filename: str
    document: Document | None = None  # 上传时已经提取好文字的，直接用，不再读文件
    content_hash: str = ""
    fetched_at: str = ""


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
    max_chunks: int = 24  # 案例、反例、术语每类最多直接命中多少块；方法和原则通读全文，不受此限制
    max_units: int = 12
    max_source_chars: int = 600_000  # 单次任务最多读多少字，超出就停下来告诉用户，不悄悄截断
    max_repairs: int = 2
    compare: bool = True
    max_search_results: int = 6
    concurrency: int = 4
    judge: bool = True
    min_pass_rate: float = 0.8
    allow_private_urls: bool = False
    engine: Literal["classic", "strict"] = "classic"  # strict：全程由严格引擎逐关检查
    max_cost_usd: float = 0  # 单个任务最多花多少美元；用付费模型跑 strict 时必填
    sample_chars: int = 0  # 只读这么多字来试跑，结果不能当成品；0 表示全读


class SourcesUnavailable(RuntimeError):
    """用户指定了资料，但全部读取失败。不能悄悄改用模型已有知识。"""


class SourcesTooLong(RuntimeError):
    """资料超过单次上限。"""


@dataclass
class Distilled:
    """阶段 0–1.6 的结果。两种引擎都交出同一种结构，后面写卡片和组装不用区分。"""

    overview: Overview
    candidates: list[Candidate]
    kept: list[Candidate]
    units: list[Candidate]
    coverage: list[TaskCoverage]
    decided: dict[str, str]
    verdicts: list[dict]
    owner: dict[str, str]
    rejected: int
    passed: int
    gaps: list[str]  # 重要缺口：有任何一条就不能标为通过（只有严格引擎会给）
    audit: dict | None = None


@dataclass
class JobResult:
    plan: TaskPlan
    package_dir: Path
    sources: list[Source]
    report: Report
    stats: dict


Emit = Callable[[Event], None]


def _each_text(value, fn: Callable[[str], str]):
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, list):
        return [_each_text(v, fn) for v in value]
    if isinstance(value, dict):
        return {k: _each_text(v, fn) for k, v in value.items()}
    return value


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _to_source(raw: RawDoc, sid: str, kind: str) -> Source:
    if is_media(raw.filename):
        transcriber = ApiTranscriber.from_env()
        if transcriber is None:
            raise MediaError("演示模式不能把视频转成文字，请改为上传字幕")
        srt = to_srt(raw.data, raw.filename, transcriber)
        raw = replace(raw, data=srt.encode(), filename=f"{PurePosixPath(raw.filename).stem}.srt", content_type=None)
    doc = parse_bytes(raw.data, filename=raw.filename, content_type=raw.content_type, fallback_title=raw.title_hint or raw.url or "未命名资料")
    if raw.title_hint and doc.title in (raw.filename, "未命名资料"):
        doc.title = raw.title_hint
    return Source(id=sid, title=doc.title[:120], author=doc.author, kind=kind, url=raw.url, path=raw.filename if kind == "upload" else None, fetched_at=raw.fetched_at or _now(), content_hash=sha256(raw.data), document=doc)


def _parsed(up: Upload) -> Source:
    doc = up.document
    return Source(id="S00", title=doc.title[:120], author=doc.author, kind="upload", path=up.filename, fetched_at=up.fetched_at or _now(), content_hash=up.content_hash, document=doc)


def gather_sources(job: JobInput, plan: TaskPlan, search: SearchProvider, cfg: PipelineConfig, emit: Emit) -> list[Source]:
    cache = FetchCache(cfg.data_dir / "cache" / "fetch")
    sources: list[Source] = []

    def add(raw_loader, kind: str, label: str) -> None:
        sid = f"S{len(sources) + 1:02d}"
        try:
            raw = raw_loader()
            src = raw.model_copy(update={"id": sid}) if isinstance(raw, Source) else _to_source(raw, sid, kind)
        except (FetchError, ParseError, MediaError, OSError) as exc:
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
        if is_media(up.filename):
            emit(Event(stage="retrieve", message=f"正在把 {up.filename} 里的说话内容转成文字", progress=0.12))
        add(lambda up=up: _parsed(up) if up.document else load_upload(up.path, up.filename), "upload", up.filename)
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


def search_books(requirement: str, llm: LLM, search: SearchProvider, cfg: PipelineConfig, emit: Emit) -> list[Source]:
    """用户没给资料时自动找书。找不到就停止，不用模型记忆代替。"""
    cache = FetchCache(cfg.data_dir / "cache" / "fetch")
    emit(Event(stage="retrieve", message="没有给资料，开始上网找书", progress=0.1))
    try:
        found = find_books(llm, requirement, default_catalogs(), search, lambda url: fetch_url(url, cache=cache), max_chars=cfg.max_source_chars, on_event=lambda m: emit(Event(stage="retrieve", message=m, progress=0.15)))
    except CatalogsUnreachable as exc:
        raise SourcesUnavailable(str(exc)) from exc
    for t in found.tried[:30]:
        emit(Event(stage="retrieve", message=f"没有用《{t.title}》：{t.reason}", progress=0.2))
    if not found.enough:
        raise SourcesUnavailable("找了三轮，没有找到足够且可以合法使用的书或作者公开材料，已停止生成。可以上传你手里的书，或换个更具体的说法。")
    return [
        Source(id=f"S{i:02d}", title=f.title if f.full_text else f"{f.title}（作者公开材料，不是原书全文）", author=f.author or None, kind="book", url=f.page, fetched_at=f.fetched_at or _now(), content_hash=f.content_hash, document=f.document, rights=f.rights.evidence)
        for i, f in enumerate(found.sources, 1)
    ]


def distill_classic(llm: LLM, plan: TaskPlan, chunks: list[Chunk], cfg: PipelineConfig, emit: Emit, problems: list[str]) -> Distilled:
    chunk_map = {c.id: c for c in chunks}
    emit(Event(stage="distill", message="阶段 0：读完全部资料，整理骨架和任务清单", progress=0.24))
    ov = distill.overview(llm, plan, chunks, concurrency=cfg.concurrency)
    emit(Event(stage="distill", message=f"资料能帮用户完成 {len(ov.key_tasks)} 项任务", progress=0.3))
    emit(Event(stage="distill", message="阶段 1：五路并行抽取（方法和原则通读全文，案例、反例、术语按信号取材）", progress=0.31))

    def reading(done: int, total: int) -> None:
        if total >= 10 and done % max(1, total // 8) == 0 and done < total:
            emit(Event(stage="distill", message=f"正在读：{done}/{total} 批", progress=0.31 + 0.14 * done / total))

    candidates, failed = distill.extract(llm, plan, ov, chunks, concurrency=cfg.concurrency, limit=cfg.max_chunks, on_batch=reading)
    problems += failed
    kept, rejected = distill.check_sources(candidates, chunk_map)
    emit(Event(stage="distill", message=f"抽出 {len(candidates)} 条候选，{len(rejected)} 条引文对不上原文被淘汰", progress=0.46))
    coverage, terms = distill.map_tasks(llm, plan, ov, kept)
    gaps = sum(r.status == "gap" for r in coverage)
    if gaps:
        emit(Event(stage="distill", message=f"查漏：{gaps} 项任务还没有找到做法，回原文补读", progress=0.48))
        added, failed = distill.reread_gaps(llm, plan, ov, chunks, coverage, terms, kept, concurrency=cfg.concurrency)
        problems += failed
        kept += added
        candidates += added
        emit(Event(stage="distill", message=f"补读找回 {len(added)} 条候选", progress=0.51))
    emit(Event(stage="distill", message="阶段 1.5：三重验证（来源、可执行性、任务增益）", progress=0.52))
    verdicts = distill.verify(llm, plan, kept, concurrency=cfg.concurrency)
    passed = sum(v.decision == "verified" for v in verdicts)
    units, group_tasks = distill.group_units(llm, plan, ov, kept, verdicts, max_units=cfg.max_units)
    distill.settle_coverage(coverage, units, group_tasks)
    emit(Event(stage="distill", message=f"{passed} 条通过三重验证，合并成 {len(units)} 个方法", progress=0.58))
    return Distilled(
        overview=ov,
        candidates=candidates,
        kept=kept,
        units=units,
        coverage=coverage,
        decided={v.candidate_id: v.decision for v in verdicts + rejected},
        verdicts=[{**v.model_dump(), "title": next(c.title for c in candidates if c.id == v.candidate_id)} for v in verdicts + rejected],
        owner={i: u.id for u in units for i in (u.id, *u.members)},
        rejected=len(rejected),
        passed=passed,
        gaps=[],
    )


def _finish(out_dir: Path, report: Report, emit: Emit) -> None:
    """把成绩写回清单，另存完整报告。"""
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


def _stats(done: Distilled, sources: list[Source], chunks: list[Chunk], cards: int, tests: int, repairs: int, problems: list[str]) -> dict:
    candidates = done.candidates
    return {
        "sources": len(sources),
        "chars_total": sum(len(c.text) for c in chunks),
        "chunks_total": len(chunks),
        "chunks_used": len(chunks),
        "candidates": len(candidates),
        "candidates_by_type": {k: sum(c.type == k for c in candidates) for k in distill.EXTRACTOR_FILES},
        "rejected_quotes": done.rejected,
        "passed_checks": done.passed,
        "verified": len(done.units),
        "cards": cards,
        "tests": tests,
        "repairs": repairs,
        "overview": done.overview.model_dump(),
        "coverage": [r.model_dump() for r in done.coverage],
        "problems": problems,
        "verdicts": done.verdicts,
        # 每条候选的去向，网页用它回放拆解过程；引文只留开头，够辨认即可
        "trace": [
            {"id": c.id, "type": c.type, "title": c.title, "quote": c.source_quote[:80], "source": c.chunk_id, "decision": done.decided.get(c.id, "support"), "group": done.owner.get(c.id)}
            for c in candidates
        ],
        "groups": [{"id": u.id, "title": u.title, "size": 1 + len(u.members)} for u in done.units],
        "engine": "strict" if done.audit else "classic",
        **({"audit": done.audit} if done.audit else {}),
    }


def _strict(job: JobInput, plan: TaskPlan, sources: list[Source], chunks: list[Chunk], *, llm: LLM, cfg: PipelineConfig, allocate: Callable[[TaskPlan], tuple[Path, str]], emit: Emit) -> JobResult:
    """严格引擎：从读书到打包全程由关卡控制，这里只负责落盘和最后的安全、复制检查。"""
    from .method.bridge import generate_strict

    out_dir, version = allocate(plan)
    got = generate_strict(llm, plan, job.requirement, sources, chunks, cfg, emit, version)
    for rel, text in got.files.items():
        path = out_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    errors, warnings = check_static(out_dir, chunks)
    errors += ["这是只读了部分资料的试跑，不能当成品"] if cfg.sample_chars else []
    report = make_report(errors + got.done.gaps, warnings + got.warnings, got.tests, 1.0)  # 有重要缺口只能算草稿
    _finish(out_dir, report, emit)
    cards = len(list((out_dir / "references" / "capabilities").glob("*.md")))
    return JobResult(plan=plan, package_dir=out_dir, sources=sources, report=report, stats=_stats(got.done, sources, chunks, cards, got.tests["total"], len(got.tests["repairs"]), []))


def sample(chunks: list[Chunk], limit: int) -> list[Chunk]:
    """每份资料轮流取开头几块，凑够字数为止。至少取一块。"""
    order = sorted(range(len(chunks)), key=lambda i: (sum(c.source_id == chunks[i].source_id for c in chunks[:i]), i))
    keep, size = set(), 0
    for i in order:
        if size + len(chunks[i].text) <= limit or not keep:
            keep.add(i)
            size += len(chunks[i].text)
    return [c for i, c in enumerate(chunks) if i in keep]


def _spent(meter: Meter) -> str:
    r = meter.report()
    return f"模型调用 {r['calls']} 次，已花约 {r['cost_usd']:.2f} 美元（不含联网搜索和转写）"


def run_pipeline(job: JobInput, *, llm: LLM, search: SearchProvider, cfg: PipelineConfig, allocate: Callable[[TaskPlan], tuple[Path, str]], emit: Emit) -> JobResult:
    """allocate 在计划确定后被调用一次，返回 (输出目录, 版本号)。不管成功还是中途停下，都报告花了多少。"""
    counted = metered(llm, cfg.max_cost_usd, strict=cfg.engine == "strict")
    try:
        result = _run(job, llm=counted, search=search, cfg=cfg, allocate=allocate, emit=emit)
    except NeedsInput:
        raise
    except Exception:
        if getattr(llm, "billed", False):
            emit(Event(stage="plan", message=_spent(counted.meter), progress=1.0, level="warning"))
        raise
    result.stats["usage"] = counted.meter.report()
    if getattr(llm, "billed", False):
        emit(Event(stage="validate", message=_spent(counted.meter), progress=1.0))
    return result


def _run(job: JobInput, *, llm: Metered, search: SearchProvider, cfg: PipelineConfig, allocate: Callable[[TaskPlan], tuple[Path, str]], emit: Emit) -> JobResult:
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
    if not sources and llm.mode != "mock":
        sources = search_books(job.requirement, llm, search, cfg, emit)
    if not sources:  # 只有演示模式会走到这里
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

    # 3. 切块
    chunks = [c for s in sources for c in chunk_source(s)]
    size = sum(len(c.text) for c in chunks)
    if size > cfg.max_source_chars:
        raise SourcesTooLong(f"资料共约 {size // 10000} 万字，超过单次 {cfg.max_source_chars // 10000} 万字的上限。请拆成几部分，或只保留和需求有关的章节。")
    chunk_map = {c.id: c for c in chunks}
    emit(Event(stage="parse", message=f"资料共 {size} 字，切成 {len(chunks)} 块，全部会读", progress=0.22))
    problems: list[str] = []

    # 4. 蒸馏
    if cfg.engine == "strict" and llm.mode != "mock":
        if cfg.sample_chars:
            whole, chunks = len(chunks), sample(chunks, cfg.sample_chars)
            size = sum(len(c.text) for c in chunks)
            emit(Event(stage="parse", message=f"试跑：{whole} 块资料里只读 {len(chunks)} 块，共 {size} 字，结果不能当成品", progress=0.23, level="warning"))
        if llm.price != FREE:
            low, high = estimate(size, llm.price, llm.fast_price if llm.fast else None)
            message = f"预计花 {low:.2f}–{high:.2f} 美元，上限 {cfg.max_cost_usd:g} 美元"
            if low > cfg.max_cost_usd - llm.meter.spent:
                raise BudgetExceeded(f"{message}，不够跑完，没有开始读资料")
            emit(Event(stage="parse", message=message, progress=0.23))
        return _strict(job, plan, sources, chunks, llm=llm, cfg=cfg, allocate=allocate, emit=emit)
    done = distill_classic(llm, plan, chunks, cfg, emit, problems)
    ov, units, kept, coverage = done.overview, done.units, done.kept, done.coverage
    uncovered = [r.task for r in coverage if r.status == "gap"]
    if uncovered:
        emit(Event(stage="distill", message="补读后资料里仍没有找到做法：" + "；".join(uncovered), progress=0.59, level="warning"))
    emit(Event(stage="distill", message="阶段 2：写 RIA++ 能力卡", progress=0.6))
    cards, lost = distill.write_cards(llm, plan, units, kept, chunk_map, concurrency=cfg.concurrency, on_card=lambda t: emit(Event(stage="distill", message=f"能力卡：{t}", progress=0.65)))
    problems += [f"能力卡没有写成：{t}" for t in lost]
    copied = shingles_of(chunks) if sources[0].kind != "model_knowledge" else set()
    cards = [Card.model_validate(_each_text(c.model_dump(), lambda t: cut_copies(t, copied))) for c in cards]
    for message in problems:
        emit(Event(stage="distill", message=message, progress=0.7, level="warning"))
    in_use = {i for u in units for i in (u.id, *u.members)}
    used = {c.chunk_id for c in kept if c.id in in_use and c.chunk_id}
    for s in sources:
        s.used_sections = sorted({chunk_map[cid].section for cid in used if cid in chunk_map and chunk_map[cid].source_id == s.id})

    # 5. 组装与测试设计
    emit(Event(stage="build", message="组装 Skill 内容", progress=0.72))
    if uncovered:
        ov.limits.append("资料没有给出做法的任务：" + "；".join(uncovered))
    spec = assemble(llm, plan, ov, cards)
    emit(Event(stage="build", message="阶段 4：设计触发与输出测试", progress=0.78))
    tests = make_tests(llm, plan, spec, cards)
    out_dir, version = allocate(plan)

    def build(draft: Draft) -> None:
        if out_dir.exists():
            shutil.rmtree(out_dir)
        build_package(out_dir, plan=plan, spec=draft.spec, cards=draft.cards, tests=tests, sources=sources, version=version, mode=llm.mode, model=llm.model)

    draft = Draft(spec, cards)
    build(draft)
    emit(Event(stage="build", message=f"已生成 Skill 包：{len(cards)} 张能力卡、{len(tests)} 个测试用例", progress=0.82))

    # 6. 测试、返工与验收
    emit(Event(stage="validate", message="检查结构、安全和原文复制，并实际运行测试", progress=0.84))
    kinds = sources_by_id(sources)
    external = [c for c in chunks if kinds.get(c.source_id) != "model_knowledge"]
    draft, report = test_and_refine(out_dir, draft, tests, llm=llm, build=build, chunks=external, emit=emit, judge=cfg.judge, max_rounds=cfg.max_repairs, compare=cfg.compare, min_pass_rate=cfg.min_pass_rate, concurrency=cfg.concurrency)
    report.warnings += problems
    _finish(out_dir, report, emit)
    stats = _stats(done, sources, chunks, len(cards), len(tests), len(report.tests.get("repairs", [])), problems)
    return JobResult(plan=plan, package_dir=out_dir, sources=sources, report=report, stats=stats)


def sources_by_id(sources: list[Source]) -> dict[str, str]:
    return {s.id: s.kind for s in sources}

