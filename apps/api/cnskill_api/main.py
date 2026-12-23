"""CNskill HTTP API。所有接口在 /api 下，错误统一返回 {"detail": "中文说明"}。"""
from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from cnskill_gen.export import export_claude, export_openai_tools, export_zip
from cnskill_gen.llm import LLM, LLMError, build_llm
from cnskill_gen.parse import SUPPORTED
from cnskill_gen.retrieve.media import SUPPORTED_MEDIA, is_media
from cnskill_gen.retrieve.search import SearchProvider, build_search
from cnskill_gen.validate.testrun import try_run

from .curated import is_curated, sync_curated
from .db import Job, Skill, SkillVersion, SourceRecord, Upload, make_session_factory
from .settings import Settings
from .worker import Worker, version_key

TERMINAL = {"succeeded", "failed", "needs_input"}


class JobCreate(BaseModel):
    requirement: str = Field(min_length=2, max_length=2000)
    upload_ids: list[str] = Field(default_factory=list, max_length=10)
    urls: list[str] = Field(default_factory=list, max_length=10)
    use_search: bool = False
    skill_slug: str | None = None
    skip_questions: bool = False

    @field_validator("urls")
    @classmethod
    def _urls(cls, v: list[str]) -> list[str]:
        out = [u.strip() for u in v if u.strip()]
        for u in out:
            if not u.startswith(("http://", "https://")):
                raise ValueError(f"网址必须以 http:// 或 https:// 开头：{u}")
        return out


class Answers(BaseModel):
    answers: dict[str, str]
    skip: bool = False


class TryBody(BaseModel):
    input: str = Field(min_length=1, max_length=4000)
    version: str = "latest"


class RateLimiter:
    """按客户端 IP 的滑动窗口限流，保护模型额度。多副本部署时请换成网关限流。"""

    def __init__(self, limit: int, window: float = 60, message: str = "请求太频繁，请一分钟后再试"):
        self.limit, self.window, self.message = limit, window, message
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()

    def check(self, key: str) -> None:
        if self.limit <= 0:
            return
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                raise HTTPException(429, self.message)
            q.append(now)
            if len(self.hits) > 10000:  # 防止内存无限增长
                for k in [k for k, v in self.hits.items() if not v][:5000]:
                    del self.hits[k]


def create_app(settings: Settings | None = None, llm: LLM | None = None, search: SearchProvider | None = None) -> FastAPI:
    settings = settings or Settings()
    sessions = make_session_factory(settings.database_url)
    llm = llm or build_llm()
    search = search or build_search()
    worker = Worker(settings, sessions, llm, search)
    limiter = RateLimiter(settings.rate_limit_per_minute)
    day = 24 * 3600
    ip_jobs = RateLimiter(settings.daily_jobs_per_ip, day, "你今天的生成次数已用完，请明天再来")
    all_tries = RateLimiter(settings.daily_tries_total, day, "今天全站的试用次数已用完，请明天再来")

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if settings.curated_dir:
            sync_curated(Path(settings.curated_dir), settings.skills_dir, sessions)
        worker.start()
        yield
        worker.stop()

    app = FastAPI(title="CNskill API", version="0.1.0", lifespan=lifespan)
    app.state.worker = worker
    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])

    def db():
        with sessions() as s:
            yield s

    def client_ip(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    def rate_limit(request: Request) -> None:
        limiter.check(client_ip(request))

    def job_quota(request: Request, s=Depends(db)) -> None:
        cap = settings.daily_jobs_total
        if cap > 0:
            since = datetime.now(timezone.utc) - timedelta(days=1)
            if s.scalar(select(func.count()).select_from(Job).where(Job.created_at >= since)) >= cap:
                raise HTTPException(429, "今天全站的生成次数已用完，请明天再来")
        ip_jobs.check(client_ip(request))

    # ---------- 序列化 ----------
    def job_out(job: Job) -> dict:
        return {
            "id": job.id,
            "requirement": job.requirement,
            "status": job.status,
            "questions": job.questions,
            "answers": job.answers,
            "plan": job.plan,
            "events": job.events,
            "error": job.error,
            "result": {"slug": job.result_slug, "version": job.result_version} if job.result_slug else None,
            "stats": job.stats,
            "use_search": job.use_search,
            "urls": job.urls,
            "created_at": job.created_at.isoformat(),
        }

    def skill_out(skill: Skill) -> dict:
        return {
            "slug": skill.slug,
            "name_zh": skill.name_zh,
            "description_zh": skill.description_zh,
            "tags": skill.tags,
            "latest_version": skill.latest_version,
            "updated_at": skill.updated_at.isoformat(),
        }

    def get_version(s, slug: str, version: str) -> SkillVersion:
        if version == "latest":
            skill = s.get(Skill, slug)
            if not skill:
                raise HTTPException(404, "没有这个 Skill")
            version = skill.latest_version
        row = s.scalar(select(SkillVersion).where(SkillVersion.slug == slug, SkillVersion.version == version))
        if not row:
            raise HTTPException(404, "没有这个版本")
        return row

    # ---------- 基础 ----------
    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "llm_mode": llm.mode, "model": llm.model, "search_provider": search.name, "judge": settings.judge}

    @app.exception_handler(LLMError)
    async def _llm_error(_: Request, exc: LLMError):
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    # ---------- 上传 ----------
    @app.post("/api/uploads", dependencies=[Depends(rate_limit)])
    async def upload(file: UploadFile = File(...), s=Depends(db)) -> dict:
        name = PurePosixPath(file.filename or "").name
        if not name or PurePosixPath(name).suffix.lower() not in SUPPORTED + SUPPORTED_MEDIA:
            raise HTTPException(400, f"只支持这些格式：{'、'.join(SUPPORTED + SUPPORTED_MEDIA)}")
        limit_mb = settings.max_media_mb if is_media(name) else settings.max_upload_mb
        size = file.size or 0
        if size > limit_mb * 1024 * 1024:
            raise HTTPException(413, f"文件不能超过 {limit_mb}MB")
        if not size:
            raise HTTPException(400, "文件是空的")
        row = Upload(filename=name, path="", size=size, content_hash=hashlib.file_digest(file.file, "sha256").hexdigest())
        file.file.seek(0)
        s.add(row)
        s.flush()
        target = settings.uploads_dir / row.id
        target.mkdir(parents=True, exist_ok=True)
        path = target / ("file" + PurePosixPath(name).suffix.lower())
        with path.open("wb") as out:  # 视频可能很大，分块写，不整个放进内存
            shutil.copyfileobj(file.file, out)
        row.path = str(path)
        s.commit()
        return {"id": row.id, "filename": row.filename, "size": row.size}

    # ---------- 任务 ----------

    @app.post("/api/jobs", status_code=201, dependencies=[Depends(rate_limit), Depends(job_quota)])
    def create_job(body: JobCreate, s=Depends(db)) -> dict:
        for uid in body.upload_ids:
            if not s.get(Upload, uid):
                raise HTTPException(400, f"上传文件不存在：{uid}")
        if body.skill_slug and not s.get(Skill, body.skill_slug):
            raise HTTPException(404, "要更新的 Skill 不存在")
        if body.skill_slug and is_curated(s, body.skill_slug):
            raise HTTPException(403, "这是人工收录的 Skill，不能在网站上重新生成")
        job = Job(requirement=body.requirement.strip(), upload_ids=body.upload_ids, urls=body.urls, use_search=body.use_search, target_slug=body.skill_slug, skip_questions=body.skip_questions)
        s.add(job)
        s.commit()
        worker.submit(job.id)
        s.refresh(job)
        return job_out(job)

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str, s=Depends(db)) -> dict:
        job = s.get(Job, job_id)
        if not job:
            raise HTTPException(404, "没有这个任务")
        return job_out(job)

    @app.post("/api/jobs/{job_id}/answers", dependencies=[Depends(rate_limit)])
    def answer(job_id: str, body: Answers, s=Depends(db)) -> dict:
        job = s.get(Job, job_id)
        if not job:
            raise HTTPException(404, "没有这个任务")
        if job.status != "needs_input":
            raise HTTPException(409, "这个任务现在不需要补充信息")
        answers = {q: a.strip() for q, a in body.answers.items() if a.strip()}
        if not answers and not body.skip:
            raise HTTPException(400, "请至少回答一个问题，或选择跳过")
        job.answers = answers
        job.skip_questions = body.skip
        job.status = "queued"
        job.events = [*job.events, {"stage": "plan", "message": "已收到补充信息，继续生成", "progress": 0.05, "level": "info"}]
        s.commit()
        worker.submit(job.id)
        s.refresh(job)
        return job_out(job)

    @app.get("/api/jobs/{job_id}/events")
    async def job_events(job_id: str, request: Request):
        with sessions() as s:
            if not s.get(Job, job_id):
                raise HTTPException(404, "没有这个任务")

        async def stream():
            sent = 0
            while True:
                with sessions() as s:
                    job = s.get(Job, job_id)
                    events, status = list(job.events), job.status
                for ev in events[sent:]:
                    yield f"event: progress\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
                sent = len(events)
                if status in TERMINAL:
                    yield f"event: status\ndata: {json.dumps({'status': status}, ensure_ascii=False)}\n\n"
                    return
                if await request.is_disconnected():
                    return
                yield ": keep-alive\n\n"
                await asyncio.sleep(1)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ---------- Skill ----------
    @app.get("/api/skills")
    def list_skills(s=Depends(db)) -> list[dict]:
        return [skill_out(k) for k in s.scalars(select(Skill).order_by(Skill.updated_at.desc()))]

    @app.get("/api/skills/{slug}")
    def get_skill(slug: str, s=Depends(db)) -> dict:
        skill = s.get(Skill, slug)
        if not skill:
            raise HTTPException(404, "没有这个 Skill")
        versions = s.scalars(select(SkillVersion).where(SkillVersion.slug == slug)).all()
        versions = sorted(versions, key=lambda v: version_key(v.version), reverse=True)
        return {**skill_out(skill), "versions": [{"version": v.version, "passed": v.passed, "mode": v.mode, "created_at": v.created_at.isoformat(), "job_id": v.job_id} for v in versions]}

    @app.get("/api/skills/{slug}/versions/{version}")
    def get_skill_version(slug: str, version: str, s=Depends(db)) -> dict:
        row = get_version(s, slug, version)
        pkg = Path(row.path)
        files = sorted(p.relative_to(pkg).as_posix() for p in pkg.rglob("*") if p.is_file())
        sources = s.scalars(select(SourceRecord).where(SourceRecord.job_id == row.job_id)).all()
        return {
            "slug": slug,
            "version": row.version,
            "mode": row.mode,
            "passed": row.passed,
            "report": row.report,
            "manifest": json.loads((pkg / "manifest.json").read_text(encoding="utf-8")),
            "sources": json.loads((pkg / "sources.json").read_text(encoding="utf-8")) if (pkg / "sources.json").is_file() else [
                {"id": x.source_id, "title": x.title, "kind": x.kind, "url": x.url} for x in sources
            ],
            "files": files,
            "job_id": row.job_id,
        }

    @app.get("/api/skills/{slug}/versions/{version}/files/{path:path}")
    def get_file(slug: str, version: str, path: str, s=Depends(db)):
        row = get_version(s, slug, version)
        pkg = Path(row.path).resolve()
        target = (pkg / path).resolve()
        if pkg not in target.parents or not target.is_file():
            raise HTTPException(404, "没有这个文件")
        return PlainTextResponse(target.read_text(encoding="utf-8", errors="replace"))

    @app.get("/api/skills/{slug}/versions/{version}/download")
    def download(slug: str, version: str, format: str = "zip", s=Depends(db)):
        row = get_version(s, slug, version)
        pkg = Path(row.path)
        if format == "zip":
            data, name = export_zip(pkg, slug), f"{slug}-{row.version}.zip"
        elif format == "claude":
            data, name = export_claude(pkg, slug), f"{slug}-{row.version}-claude-code.zip"
        elif format == "openai":
            if row.mode == "curated":
                raise HTTPException(400, "人工收录的 Skill 没有 OpenAI tools 定义，请下载 Claude Code 版")
            body = json.dumps(export_openai_tools(pkg), ensure_ascii=False, indent=2).encode()
            return Response(body, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{slug}-{row.version}-openai-tools.json"'})
        else:
            raise HTTPException(400, "format 只能是 zip、claude 或 openai")
        return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.post("/api/skills/{slug}/try", dependencies=[Depends(rate_limit)])
    def try_skill(slug: str, body: TryBody, s=Depends(db)) -> dict:
        row = get_version(s, slug, body.version)
        all_tries.check("all")
        pkg = Path(row.path)
        output = try_run(pkg, llm, body.input)
        return {"output": output, "mode": llm.mode, "version": row.version}

    return app



def get_app() -> FastAPI:
    """uvicorn 入口：uvicorn cnskill_api.main:get_app --factory"""
    return create_app()
