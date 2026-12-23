"""后台任务：进程内线程池 + 任务表。服务重启时把未完成的任务重新排队。"""
from __future__ import annotations

import json
import logging
import queue
import re
import threading
from pathlib import Path

from sqlalchemy import select

from cnskill_gen.llm import LLM, LLMError
from cnskill_gen.models import Event, TaskPlan
from cnskill_gen.pipeline import JobInput, NeedsInput, PipelineConfig, Upload as PipelineUpload, run_pipeline, SourcesTooLong, SourcesUnavailable
from cnskill_gen.retrieve.search import SearchProvider

from .db import Job, Skill, SkillVersion, SourceRecord, Upload
from .settings import Settings

log = logging.getLogger("cnskill.worker")
_version_lock = threading.Lock()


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

    # ---------- 生命周期 ----------
    def start(self) -> None:
        with self.sessions() as s:
            for job in s.scalars(select(Job).where(Job.status.in_(["queued", "running"]))):
                job.status = "queued"
                self.queue.put(job.id)
            s.commit()
        if self.settings.inline_jobs:
            return
        for i in range(max(1, self.settings.worker_concurrency)):
            t = threading.Thread(target=self._loop, name=f"cnskill-worker-{i}", daemon=True)
            t.start()
            self.threads.append(t)

    def stop(self) -> None:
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

    # ---------- 执行 ----------
    def _emit(self, job_id: str, event: Event) -> None:
        with self.sessions() as s:
            job = s.get(Job, job_id)
            job.events = [*job.events, event.model_dump()]
            s.commit()

    def _allocate(self, plan: TaskPlan) -> tuple[Path, str]:
        with _version_lock, self.sessions() as s:
            if s.scalar(select(SkillVersion.id).where(SkillVersion.slug == plan.slug, SkillVersion.mode == "curated").limit(1)):
                plan.slug = f"{plan.slug}-custom"  # 不能盖掉人工收录的同名 Skill
            versions = s.scalars(select(SkillVersion.version).where(SkillVersion.slug == plan.slug)).all()
            version = bump(max(versions, key=version_key)) if versions else "0.1.0"
            out = self.settings.skills_dir / plan.slug / version
            while out.exists():  # 同一 slug 的任务并发时避免撞目录
                version = bump(version)
                out = self.settings.skills_dir / plan.slug / version
            out.mkdir(parents=True)
            return out, version

    def process(self, job_id: str) -> None:
        with self.sessions() as s:
            job = s.get(Job, job_id)
            if job is None or job.status not in ("queued",):
                return
            job.status = "running"
            job.error = None
            uploads = [s.get(Upload, uid) for uid in job.upload_ids]
            job_input = JobInput(
                requirement=job.requirement,
                answers=dict(job.answers or {}),
                uploads=[PipelineUpload(Path(u.path), u.filename) for u in uploads if u],
                urls=list(job.urls or []),
                use_search=job.use_search,
                slug=job.target_slug,
                skip_questions=job.skip_questions,
            )
            s.commit()
        cfg = PipelineConfig(
            data_dir=self.settings.data_dir,
            max_chunks=self.settings.max_chunks,
            max_units=self.settings.max_units,
            max_source_chars=self.settings.max_source_chars,
            max_repairs=self.settings.max_repairs,
            max_cost_usd=self.settings.max_cost_usd,
            sample_chars=self.settings.sample_chars,
            compare=self.settings.compare,
            concurrency=self.settings.llm_concurrency,
            judge=self.settings.judge,
            min_pass_rate=self.settings.min_pass_rate,
            engine="strict" if self.settings.engine == "strict" else "classic",
        )
        try:
            result = run_pipeline(job_input, llm=self.llm, search=self.search, cfg=cfg, allocate=self._allocate, emit=lambda e: self._emit(job_id, e))
        except NeedsInput as need:
            with self.sessions() as s:
                job = s.get(Job, job_id)
                job.status = "needs_input"
                job.plan = need.plan.model_dump()
                job.questions = need.plan.questions
                s.commit()
            return
        except Exception as exc:  # 记录错误，网页上显示
            log.exception("任务 %s 失败", job_id)
            message = str(exc) if isinstance(exc, (LLMError, SourcesUnavailable, SourcesTooLong)) else f"内部错误：{exc.__class__.__name__}: {exc}"
            self._emit(job_id, Event(stage="error", message=message, progress=1.0, level="error"))
            with self.sessions() as s:
                job = s.get(Job, job_id)
                job.status = "failed"
                job.error = message
                s.commit()
            return
        manifest_version = result.package_dir.name
        with self.sessions() as s:
            job = s.get(Job, job_id)
            plan = result.plan
            manifest = json.loads((result.package_dir / "manifest.json").read_text(encoding="utf-8"))
            skill = s.get(Skill, plan.slug)
            if skill is None:
                skill = Skill(slug=plan.slug, name_zh=manifest["name_zh"], description_zh=manifest["description_zh"], tags=manifest["tags"], latest_version=manifest_version)
                s.add(skill)
            else:
                skill.name_zh, skill.description_zh, skill.tags = manifest["name_zh"], manifest["description_zh"], manifest["tags"]
                if version_key(manifest_version) > version_key(skill.latest_version):
                    skill.latest_version = manifest_version
            s.flush()
            s.add(SkillVersion(slug=plan.slug, version=manifest_version, job_id=job_id, path=str(result.package_dir), mode=manifest["generator"]["mode"], passed=result.report.passed, report=result.report.to_dict()))
            for src in result.sources:
                s.add(SourceRecord(job_id=job_id, source_id=src.id, title=src.title, author=src.author, kind=src.kind, url=src.url, path=src.path, fetched_at=src.fetched_at, content_hash=src.content_hash))
            job.status = "succeeded"
            job.plan = plan.model_dump()
            job.result_slug, job.result_version = plan.slug, manifest_version
            job.stats = result.stats
            s.commit()
