"""后台任务：进程内线程池 + 任务表。服务重启时把未完成的任务重新排队。"""
from __future__ import annotations

import json
import logging
import queue
import re
import tempfile
import threading
from datetime import timedelta
from pathlib import Path

from sqlalchemy import delete, select, update

from cnskill_gen.llm import LLM, LLMError
from cnskill_gen.models import Document, Event, TaskPlan
from cnskill_gen.pipeline import JobInput, NeedsInput, PipelineConfig, Upload, run_pipeline, SourcesTooLong, SourcesUnavailable
from cnskill_gen.retrieve.search import SearchProvider

from .credits import refund
from .db import Job, JobEvent, LoginCode, LoginSession, Material, Skill, SkillVersion, UsageLog, User, now
from .settings import Settings
from .storage import gc_blobs, read_dir, save_version

log = logging.getLogger("cnskill.worker")
UNFINISHED = ("queued", "running", "needs_input")


class Gone(Exception):
    """任务运行时账号或任务被删了，安静结束。"""


def bump(version: str) -> str:
    major, minor, _ = (int(x) for x in version.split("."))
    return f"{major}.{minor + 1}.0"


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version))


class Worker:
    def __init__(self, settings: Settings, session_factory, llm: LLM, search: SearchProvider):
        self.settings = settings
        self.sessions = session_factory
        self.llm = llm
        self.search = search
        self.queue: queue.Queue[str | None] = queue.Queue()
        self.threads: list[threading.Thread] = []
        self.stopping = threading.Event()

    # ---------- 生命周期 ----------
    def start(self) -> None:
        self.cleanup()
        with self.sessions() as s:
            for job in s.scalars(select(Job).where(Job.status.in_(["queued", "running"])).order_by(Job.created_at)):
                job.status = "queued"
                self.queue.put(job.id)
            s.commit()
        if self.settings.inline_jobs:
            return
        for i in range(max(1, self.settings.worker_concurrency)):
            t = threading.Thread(target=self._loop, name=f"cnskill-worker-{i}", daemon=True)
            t.start()
            self.threads.append(t)
        threading.Thread(target=self._daily, name="cnskill-cleanup", daemon=True).start()

    def stop(self) -> None:
        self.stopping.set()
        for _ in self.threads:
            self.queue.put(None)

    def submit(self, job_id: str) -> None:
        if self.settings.inline_jobs:
            self.process(job_id)
        else:
            self.queue.put(job_id)

    def _loop(self) -> None:
        while True:
            job_id = self.queue.get()
            if job_id is None:
                return
            try:
                self.process(job_id)
            except Exception:  # 单个任务异常不能拖垮工作线程
                log.exception("任务 %s 处理失败", job_id)

    def _daily(self) -> None:
        while not self.stopping.wait(24 * 3600):
            try:
                self.cleanup()
            except Exception:
                log.exception("清理过期数据失败")

    def cleanup(self) -> None:
        with self.sessions() as s:
            s.execute(delete(LoginCode).where(LoginCode.expires_at < now() - timedelta(days=1)))
            s.execute(delete(UsageLog).where(UsageLog.created_at < now() - timedelta(days=2)))
            s.execute(delete(LoginSession).where(LoginSession.expires_at < now()))
            stale = s.scalars(select(Job).where(Job.status == "needs_input", Job.updated_at < now() - timedelta(days=7))).all()
            for job in stale:  # 一直没回答追问，关掉并退回次数
                self._fail(s, job, "七天没有补充信息，任务已关闭，次数已退回")
            busy = {m for ids in s.scalars(select(Job.material_ids).where(Job.status.in_(UNFINISHED))) for m in ids}
            s.execute(delete(Material).where(Material.data.is_not(None), Material.created_at < now() - timedelta(days=1), Material.id.not_in(busy)))
            gc_blobs(s)
            s.commit()

    # ---------- 执行 ----------
    def _emit(self, job_id: str, event: Event) -> None:
        with self.sessions() as s:
            # 锁住任务行再写，任务被删就停下
            if s.scalar(select(Job.id).where(Job.id == job_id).with_for_update(key_share=True)) is None:
                raise Gone
            s.add(JobEvent(job_id=job_id, data=event.model_dump()))
            s.commit()

    def _reserve(self, job_id: str, plan: TaskPlan) -> str:
        """确定 Skill 和版本号。新 Skill 先占住名称，重跑时沿用。"""
        with self.sessions() as s:
            job = s.get(Job, job_id)
            if job is None:
                raise Gone
            s.execute(select(User.id).where(User.id == job.owner_id).with_for_update())
            if job.skill_id:
                skill = s.get(Skill, job.skill_id)
                plan.slug = skill.slug
                return bump(skill.latest_version) if skill.latest_version else "0.1.0"
            taken = set(s.scalars(select(Skill.slug).where(Skill.owner_id == job.owner_id)))
            base, n = plan.slug, 2
            while plan.slug in taken:
                plan.slug, n = f"{base[:58]}-{n}", n + 1
            skill = Skill(owner_id=job.owner_id, slug=plan.slug)
            s.add(skill)
            s.flush()
            job.skill_id = skill.id
            s.commit()
            return "0.1.0"

    def _fail(self, s, job: Job, message: str) -> None:
        """记录失败、退回次数、放掉占住的名称。和调用方在同一个事务里。"""
        s.add(JobEvent(job_id=job.id, data=Event(stage="error", message=message, progress=1.0, level="error").model_dump()))
        job.status, job.error = "failed", message
        refund(s, job.owner_id, "job", job.id)
        s.flush()
        if job.skill_id:
            s.execute(delete(Skill).where(Skill.id == job.skill_id, Skill.latest_version.is_(None)))

    def _config(self, work: Path) -> PipelineConfig:
        c = self.settings
        return PipelineConfig(
            data_dir=work,
            max_chunks=c.max_chunks,
            max_units=c.max_units,
            max_source_chars=c.max_source_chars,
            max_repairs=c.max_repairs,
            max_cost_usd=c.max_cost_usd,
            sample_chars=c.sample_chars,
            compare=c.compare,
            concurrency=c.llm_concurrency,
            judge=c.judge,
            min_pass_rate=c.min_pass_rate,
            engine="strict" if c.engine == "strict" else "classic",
        )

    def _load(self, job_id: str, work: Path) -> JobInput | None:
        with self.sessions() as s:
            # 只有把 queued 改成 running 的那一个线程能继续
            if s.execute(update(Job).where(Job.id == job_id, Job.status == "queued").values(status="running", error=None)).rowcount != 1:
                return None
            job = s.get(Job, job_id)
            uploads = []
            for i, mid in enumerate(job.material_ids):
                m = s.get(Material, mid)
                if m is None or m.owner_id != job.owner_id:
                    continue
                if m.document:
                    uploads.append(Upload(None, m.filename, document=Document.model_validate(m.document), content_hash=m.content_hash, fetched_at=m.created_at.isoformat(timespec="seconds")))
                else:
                    path = work / f"media-{i}{Path(m.filename).suffix.lower()}"
                    path.write_bytes(m.data or b"")
                    uploads.append(Upload(path, m.filename))
            target = s.get(Skill, job.skill_id) if job.skill_id else None
            missing = len(job.material_ids) - len(uploads)
            out = JobInput(requirement=job.requirement, answers=dict(job.answers or {}), uploads=uploads, urls=list(job.urls or []), use_search=job.use_search, slug=target.slug if target else None, skip_questions=job.skip_questions)
            s.commit()
        if missing:
            self._emit(job_id, Event(stage="retrieve", message=f"有 {missing} 份资料已经删除，没有用上", progress=0.02, level="warning"))
            if not out.uploads and not out.urls:
                raise SourcesUnavailable("这次用的资料已经删除，已停止生成。请重新上传。")
        return out

    def process(self, job_id: str) -> None:
        with tempfile.TemporaryDirectory(prefix="job-", dir=self.settings.work_dir) as d:
            work = Path(d)

            def allocate(plan: TaskPlan) -> tuple[Path, str]:
                version = self._reserve(job_id, plan)
                out = work / "out" / version
                out.mkdir(parents=True, exist_ok=True)
                return out, version

            try:
                job_input = self._load(job_id, work)
                if job_input is None:
                    return
                result = run_pipeline(job_input, llm=self.llm, search=self.search, cfg=self._config(work), allocate=allocate, emit=lambda e: self._emit(job_id, e))
                files = read_dir(result.package_dir)
                self._save(job_id, result, files)
            except Gone:
                log.info("任务 %s 已被删除，停止处理", job_id)
            except NeedsInput as need:
                with self.sessions() as s:
                    s.execute(update(Job).where(Job.id == job_id).values(status="needs_input", plan=need.plan.model_dump(), questions=need.plan.questions, updated_at=now()))
                    s.commit()
            except Exception as exc:  # 记录错误，网页上显示
                known = isinstance(exc, (LLMError, SourcesUnavailable, SourcesTooLong))
                (log.warning if known else log.exception)("任务 %s 失败：%s", job_id, exc.__class__.__name__)
                with self.sessions() as s:
                    job = s.get(Job, job_id, with_for_update=True)
                    if job is not None:
                        self._fail(s, job, str(exc) if known else f"内部错误：{exc.__class__.__name__}")
                        s.commit()

    def _save(self, job_id: str, result, files: dict[str, bytes]) -> None:
        manifest = json.loads(files["manifest.json"])
        with self.sessions() as s:
            job = s.get(Job, job_id, with_for_update=True)
            if job is None or job.skill_id is None:
                raise Gone
            skill = s.get(Skill, job.skill_id)
            save_version(s, skill, files, version=manifest["version"], mode=manifest["generator"]["mode"], passed=result.report.passed, report=result.report.to_dict(), job_id=job_id)
            skill.name_zh, skill.description_zh, skill.tags = manifest["name_zh"], manifest["description_zh"], manifest["tags"]
            job.status, job.plan, job.result_version, job.stats = "succeeded", result.plan.model_dump(), manifest["version"], result.stats
            if not result.report.passed:
                refund(s, job.owner_id, "job", job.id)
                s.add(JobEvent(job_id=job_id, data=Event(stage="validate", message="成品没有通过检查，这次生成的次数已退回", progress=1.0, level="warning").model_dump()))
            s.commit()
