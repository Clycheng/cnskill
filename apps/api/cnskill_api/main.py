"""CNskill HTTP API。所有接口在 /api 下，错误统一返回 {"detail": "中文说明"}。

归属规则只有一条：不是公开的、也不是自己的，一律当作不存在（404）。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from uuid import uuid4

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, PlainTextResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select

from cnskill_gen.export import export_claude, export_openai_tools, export_zip
from cnskill_gen.llm import LLM, LLMError, build_llm
from cnskill_gen.parse import SUPPORTED, ParseError, parse_bytes
from cnskill_gen.retrieve.media import SUPPORTED_MEDIA, is_media
from cnskill_gen.retrieve.search import SearchProvider, build_search
from cnskill_gen.validate.testrun import try_run

from .account import Accounts
from .credits import refund, site_used, spend
from .curated import sync_curated
from .db import Job, JobEvent, Material, Skill, SkillVersion, User, make_session_factory, now, upgrade
from .limits import RateLimiter
from .mailer import Mailer, build_mailer
from .payments import Payments, packs
from .settings import Settings
from .storage import file_names, load_files, read_file, read_json, storage_used, unpacked
from .worker import UNFINISHED, Worker, version_key

TERMINAL = {"succeeded", "failed", "needs_input"}
CAP_LOCK = 727002  # 全站每日上限的计数要排队


class JobCreate(BaseModel):
    requirement: str = Field(min_length=2, max_length=2000)
    material_ids: list[str] = Field(default_factory=list, max_length=10)
    urls: list[str] = Field(default_factory=list, max_length=10)
    use_search: bool = False
    skill_id: str | None = None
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


def create_app(settings: Settings | None = None, llm: LLM | None = None, search: SearchProvider | None = None, mailer: Mailer | None = None, stripe=None) -> FastAPI:
    settings = settings or Settings()
    sessions = make_session_factory(settings.database_url)
    llm = llm or build_llm()
    search = search or build_search()
    worker = Worker(settings, sessions, llm, search)
    accounts = Accounts(settings, sessions, mailer or build_mailer(settings))
    payments = Payments(settings, sessions, accounts, transport=stripe)
    limiter = RateLimiter(settings.rate_limit_per_minute)
    formats = SUPPORTED + (SUPPORTED_MEDIA if settings.media_uploads else ())
    LoggedIn = Depends(accounts.current_user)
    MaybeUser = Depends(accounts.optional_user)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        upgrade(settings.database_url)
        if settings.curated_dir:
            sync_curated(Path(settings.curated_dir), sessions)
        worker.start()
        yield
        worker.stop()
        sessions.kw["bind"].dispose()

    app = FastAPI(title="CNskill API", version="0.2.0", lifespan=lifespan, dependencies=[Depends(accounts.check_origin)])
    app.state.worker = worker
    app.include_router(accounts.router)
    app.include_router(payments.router)

    def rate_limit(request: Request) -> None:
        limiter.check(request.client.host if request.client else "unknown")

    def check_daily_cap(s, cap: int, count, message: str) -> None:
        if cap <= 0:
            return
        s.execute(select(func.pg_advisory_xact_lock(CAP_LOCK)))
        if s.scalar(count) >= cap:
            raise HTTPException(429, message)

    # ---------- 归属 ----------
    def owned_job(s, user: User, job_id: str) -> Job:
        job = s.get(Job, job_id)
        if not job or job.owner_id != user.id:
            raise HTTPException(404, "没有这个任务")
        return job

    def owned_skill(s, user: User, skill_id: str) -> Skill:
        skill = s.get(Skill, skill_id)
        if not skill or skill.owner_id != user.id or not skill.latest_version:
            raise HTTPException(404, "没有这个 Skill")
        return skill

    def readable_skill(s, user: User | None, skill_id: str) -> Skill:
        skill = s.get(Skill, skill_id)
        if not skill or not skill.latest_version or not (skill.public or (user and skill.owner_id == user.id)):
            raise HTTPException(404, "没有这个 Skill")
        return skill

    def readable_version(s, user: User | None, skill_id: str, version: str) -> tuple[Skill, SkillVersion]:
        skill = readable_skill(s, user, skill_id)
        row = s.scalar(select(SkillVersion).where(SkillVersion.skill_id == skill.id, SkillVersion.version == (skill.latest_version if version == "latest" else version)))
        if not row:
            raise HTTPException(404, "没有这个版本")
        return skill, row

    # ---------- 序列化 ----------
    def job_out(s, job: Job) -> dict:
        return {
            "id": job.id,
            "requirement": job.requirement,
            "status": job.status,
            "questions": job.questions,
            "answers": job.answers,
            "plan": job.plan,
            "events": list(s.scalars(select(JobEvent.data).where(JobEvent.job_id == job.id).order_by(JobEvent.id))),
            "error": job.error,
            "result": {"skill_id": job.skill_id, "version": job.result_version} if job.status == "succeeded" and job.skill_id else None,
            "stats": job.stats,
            "use_search": job.use_search,
            "urls": job.urls,
            "created_at": job.created_at.isoformat(),
        }

    def skill_out(skill: Skill, user: User | None = None) -> dict:
        return {
            "id": skill.id,
            "slug": skill.slug,
            "name_zh": skill.name_zh,
            "description_zh": skill.description_zh,
            "tags": skill.tags,
            "latest_version": skill.latest_version,
            "public": skill.public,
            "is_owner": bool(user and skill.owner_id == user.id),
            "updated_at": skill.updated_at.isoformat(),
        }

    # ---------- 基础 ----------
    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "llm_mode": llm.mode, "model": llm.model, "search_provider": search.name, "judge": settings.judge, "media_uploads": settings.media_uploads, "max_upload_mb": settings.max_upload_mb, "max_media_mb": settings.max_media_mb, "free_daily_jobs": settings.free_daily_jobs, "free_daily_tries": settings.free_daily_tries, "max_cost_usd": settings.max_cost_usd, "packs": packs(settings)}

    @app.exception_handler(LLMError)
    async def _llm_error(_: Request, exc: LLMError):
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    # ---------- 资料 ----------
    @app.post("/api/materials", dependencies=[Depends(rate_limit)])
    def add_material(file: UploadFile = File(...), user: User = LoggedIn) -> dict:
        name = PurePosixPath(file.filename or "").name
        if not name or PurePosixPath(name).suffix.lower() not in formats:
            raise HTTPException(400, f"只支持这些格式：{'、'.join(formats)}")
        limit_mb = settings.max_media_mb if is_media(name) else settings.max_upload_mb
        if (file.size or 0) > limit_mb * 1024 * 1024:
            raise HTTPException(413, f"文件不能超过 {limit_mb}MB")
        data = file.file.read()
        if not data:
            raise HTTPException(400, "文件是空的")
        row = Material(owner_id=user.id, filename=name[:255], content_hash=hashlib.sha256(data).hexdigest())
        if is_media(name):
            row.data, row.size = data, len(data)
        else:
            try:
                doc = parse_bytes(data, filename=name)
            except ParseError as exc:
                raise HTTPException(400, str(exc)) from exc
            except Exception as exc:  # 损坏的文件可能抛出各种解析异常
                raise HTTPException(400, "文件无法解析，可能已经损坏") from exc
            text = sum(len(x.text) for x in doc.sections)
            if not text:
                raise HTTPException(400, "没有提取到文字，可能是扫描版，请换成可复制文字的版本")
            row.document = json.loads(doc.model_dump_json().replace("\\u0000", ""))  # PostgreSQL 不接受空字符
            row.size = len(json.dumps(row.document, ensure_ascii=False).encode())
        with sessions() as s:
            s.execute(select(User.id).where(User.id == user.id).with_for_update())
            if storage_used(s, user.id) + row.size > settings.user_storage_mb * 1024 * 1024:
                raise HTTPException(413, "存储空间不够，请先删除一些资料")
            s.add(row)
            s.commit()
            return {"id": row.id, "filename": row.filename, "size": row.size}

    @app.get("/api/my/materials")
    def my_materials(user: User = LoggedIn) -> list[dict]:
        with sessions() as s:
            rows = s.execute(select(Material.id, Material.filename, Material.size, Material.created_at).where(Material.owner_id == user.id).order_by(Material.created_at.desc())).all()
        return [{"id": r.id, "filename": r.filename, "size": r.size, "created_at": r.created_at.isoformat()} for r in rows]

    @app.delete("/api/materials/{material_id}", status_code=204)
    def delete_material(material_id: str, user: User = LoggedIn) -> None:
        with sessions() as s:
            if s.execute(delete(Material).where(Material.id == material_id, Material.owner_id == user.id)).rowcount != 1:
                raise HTTPException(404, "没有这份资料")
            s.commit()

    # ---------- 任务 ----------
    @app.post("/api/jobs", status_code=201, dependencies=[Depends(rate_limit)])
    def create_job(body: JobCreate, user: User = LoggedIn) -> dict:
        with sessions() as s:
            s.execute(select(User.id).where(User.id == user.id).with_for_update())
            for mid in body.material_ids:
                if s.scalar(select(Material.id).where(Material.id == mid, Material.owner_id == user.id)) is None:
                    raise HTTPException(400, "有一份资料不存在，请重新上传")
            if body.skill_id:
                skill = readable_skill(s, user, body.skill_id)
                if skill.owner_id != user.id:
                    raise HTTPException(403, "这是人工收录的 Skill，不能在网站上重新生成")
                if s.scalar(select(Job.id).where(Job.skill_id == skill.id, Job.status.in_(UNFINISHED)).limit(1)):
                    raise HTTPException(409, "这个 Skill 正在生成，请等它完成")
            check_daily_cap(s, settings.daily_jobs_total, site_used("job"), "今天全站的生成次数已用完，请明天再来")
            job = Job(owner_id=user.id, requirement=body.requirement.strip(), material_ids=body.material_ids, urls=body.urls, use_search=body.use_search, skill_id=body.skill_id, skip_questions=body.skip_questions)
            s.add(job)
            s.flush()
            spend(s, user.id, "job", job.id, settings.free_daily_jobs, settings.daily_free_jobs_total)
            s.commit()
        worker.submit(job.id)
        with sessions() as s:
            return job_out(s, s.get(Job, job.id))

    @app.get("/api/my/jobs")
    def my_jobs(user: User = LoggedIn) -> list[dict]:
        with sessions() as s:
            rows = s.scalars(select(Job).where(Job.owner_id == user.id).order_by(Job.created_at.desc()).limit(100)).all()
        return [{"id": j.id, "requirement": j.requirement, "status": j.status, "error": j.error, "created_at": j.created_at.isoformat()} for j in rows]

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str, user: User = LoggedIn) -> dict:
        with sessions() as s:
            return job_out(s, owned_job(s, user, job_id))

    @app.post("/api/jobs/{job_id}/answers", dependencies=[Depends(rate_limit)])
    def answer(job_id: str, body: Answers, user: User = LoggedIn) -> dict:
        with sessions() as s:
            job = owned_job(s, user, job_id)
            s.refresh(job, with_for_update=True)
            if job.status != "needs_input":
                raise HTTPException(409, "这个任务现在不需要补充信息")
            answers = {q: a.strip() for q, a in body.answers.items() if a.strip()}
            if not answers and not body.skip:
                raise HTTPException(400, "请至少回答一个问题，或选择跳过")
            job.answers, job.skip_questions, job.status = answers, body.skip, "queued"
            s.add(JobEvent(job_id=job.id, data={"stage": "plan", "message": "已收到补充信息，继续生成", "progress": 0.05, "level": "info"}))
            s.commit()
        worker.submit(job_id)
        with sessions() as s:
            return job_out(s, owned_job(s, user, job_id))

    @app.get("/api/jobs/{job_id}/events")
    def job_events(job_id: str, request: Request, user: User = LoggedIn):
        with sessions() as s:
            owned_job(s, user, job_id)

        def poll(after: int):
            with sessions() as s:
                status = s.scalar(select(Job.status).where(Job.id == job_id))  # 先读状态，免得漏掉最后几条
                return status, s.execute(select(JobEvent.id, JobEvent.data).where(JobEvent.job_id == job_id, JobEvent.id > after).order_by(JobEvent.id)).all()

        async def stream():
            last = 0
            while True:
                status, rows = await asyncio.to_thread(poll, last)
                for last, data in rows:
                    yield f"event: progress\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
                if status is None or status in TERMINAL:
                    yield f"event: status\ndata: {json.dumps({'status': status or 'failed'}, ensure_ascii=False)}\n\n"
                    return
                if await request.is_disconnected():
                    return
                yield ": keep-alive\n\n"
                await asyncio.sleep(1)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ---------- Skill ----------
    @app.get("/api/skills")
    def list_skills() -> list[dict]:
        with sessions() as s:
            return [skill_out(k) for k in s.scalars(select(Skill).where(Skill.public, Skill.latest_version.is_not(None)).order_by(Skill.updated_at.desc()))]

    @app.get("/api/my/skills")
    def my_skills(user: User = LoggedIn) -> list[dict]:
        with sessions() as s:
            return [skill_out(k, user) for k in s.scalars(select(Skill).where(Skill.owner_id == user.id, Skill.latest_version.is_not(None)).order_by(Skill.updated_at.desc()))]

    @app.get("/api/skills/{skill_id}")
    def get_skill(skill_id: str, user: User | None = MaybeUser) -> dict:
        with sessions() as s:
            skill = readable_skill(s, user, skill_id)
            versions = s.scalars(select(SkillVersion).where(SkillVersion.skill_id == skill.id)).all()
        versions = sorted(versions, key=lambda v: version_key(v.version), reverse=True)
        return {**skill_out(skill, user), "versions": [{"version": v.version, "passed": v.passed, "mode": v.mode, "created_at": v.created_at.isoformat(), "job_id": v.job_id} for v in versions]}

    @app.delete("/api/skills/{skill_id}", status_code=204)
    def delete_skill(skill_id: str, user: User = LoggedIn) -> None:
        with sessions() as s:
            skill = owned_skill(s, user, skill_id)
            if s.scalar(select(Job.id).where(Job.skill_id == skill.id, Job.status.in_(UNFINISHED)).limit(1)):
                raise HTTPException(409, "这个 Skill 正在生成，请等它完成")
            s.delete(skill)
            s.commit()

    @app.get("/api/skills/{skill_id}/versions/{version}")
    def get_skill_version(skill_id: str, version: str, user: User | None = MaybeUser) -> dict:
        with sessions() as s:
            skill, row = readable_version(s, user, skill_id, version)
            return {
                "slug": skill.slug,
                "version": row.version,
                "mode": row.mode,
                "passed": row.passed,
                "report": row.report,
                "manifest": read_json(s, row.id, "manifest.json"),
                "sources": read_json(s, row.id, "sources.json", []),
                "files": file_names(s, row.id),
                "job_id": row.job_id,
            }

    @app.get("/api/skills/{skill_id}/versions/{version}/files/{path:path}")
    def get_file(skill_id: str, version: str, path: str, user: User | None = MaybeUser):
        with sessions() as s:
            _, row = readable_version(s, user, skill_id, version)
            data = read_file(s, row.id, path)
        if data is None:
            raise HTTPException(404, "没有这个文件")
        return PlainTextResponse(data.decode("utf-8", errors="replace"))

    @app.get("/api/skills/{skill_id}/versions/{version}/download")
    def download(skill_id: str, version: str, format: str = "zip", user: User | None = MaybeUser):
        if format not in ("zip", "claude", "openai"):
            raise HTTPException(400, "format 只能是 zip、claude 或 openai")
        with sessions() as s:
            skill, row = readable_version(s, user, skill_id, version)
            files = load_files(s, row.id)
        if format == "openai" and row.mode == "curated":
            raise HTTPException(400, "人工收录的 Skill 没有 OpenAI tools 定义，请下载 Claude Code 版")
        with unpacked(files, settings.work_dir) as pkg:
            if format == "openai":
                data, suffix = json.dumps(export_openai_tools(pkg), ensure_ascii=False, indent=2).encode(), "-openai-tools.json"
            elif format == "claude":
                data, suffix = export_claude(pkg, skill.slug), "-claude-code.zip"
            else:
                data, suffix = export_zip(pkg, skill.slug), ".zip"
        kind = "application/json" if format == "openai" else "application/zip"
        return Response(data, media_type=kind, headers={"Content-Disposition": f'attachment; filename="{skill.slug}-{row.version}{suffix}"'})

    @app.post("/api/skills/{skill_id}/try", dependencies=[Depends(rate_limit)])
    def try_skill(skill_id: str, body: TryBody, user: User = LoggedIn) -> dict:
        ref = uuid4().hex
        with sessions() as s:
            _, row = readable_version(s, user, skill_id, body.version)
            files = load_files(s, row.id)
            s.execute(select(User.id).where(User.id == user.id).with_for_update())  # 加锁顺序和生成一致，避免互相等待
            check_daily_cap(s, settings.daily_tries_total, site_used("try"), "今天全站的试用次数已用完，请明天再来")
            spend(s, user.id, "try", ref, settings.free_daily_tries, settings.daily_free_tries_total)
            s.commit()  # 先扣次数，再调用模型
        try:
            with unpacked(files, settings.work_dir) as pkg:
                output = try_run(pkg, llm, body.input)
        except Exception:
            with sessions() as s:
                refund(s, user.id, "try", ref)
                s.commit()
            raise
        return {"output": output, "mode": llm.mode, "version": row.version}

    return app


def get_app() -> FastAPI:
    """uvicorn 入口：uvicorn cnskill_api.main:get_app --factory"""
    return create_app()
