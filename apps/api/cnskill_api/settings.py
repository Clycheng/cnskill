"""全部配置来自环境变量，启动时读取一次。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    return default if raw is None else raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("DATA_DIR", "./data")).resolve())
    # 人工收录的 Skill 目录（仓库的 skills/），留空则不同步
    curated_dir: str = field(default_factory=lambda: os.environ.get("CURATED_DIR", ""))
    database_url: str = field(default_factory=lambda: os.environ.get("DATABASE_URL", ""))
    worker_concurrency: int = field(default_factory=lambda: int(os.environ.get("WORKER_CONCURRENCY", "1")))
    inline_jobs: bool = field(default_factory=lambda: _bool("INLINE_JOBS", False))
    max_upload_mb: int = field(default_factory=lambda: int(os.environ.get("MAX_UPLOAD_MB", "25")))
    max_media_mb: int = field(default_factory=lambda: int(os.environ.get("MAX_MEDIA_MB", "300")))
    max_chunks: int = field(default_factory=lambda: int(os.environ.get("MAX_CHUNKS", "24")))
    max_units: int = field(default_factory=lambda: int(os.environ.get("MAX_UNITS", "12")))
    engine: str = field(default_factory=lambda: os.environ.get("ENGINE", "classic"))
    max_cost_usd: float = field(default_factory=lambda: float(os.environ.get("MAX_COST_USD") or 0))
    sample_chars: int = field(default_factory=lambda: int(os.environ.get("SAMPLE_CHARS") or 0))
    max_source_chars: int = field(default_factory=lambda: int(os.environ.get("MAX_SOURCE_CHARS", "600000")))
    max_repairs: int = field(default_factory=lambda: int(os.environ.get("MAX_REPAIRS", "2")))
    compare: bool = field(default_factory=lambda: _bool("COMPARE_WITH_PLAIN", True))
    llm_concurrency: int = field(default_factory=lambda: int(os.environ.get("LLM_CONCURRENCY", "4")))
    judge: bool = field(default_factory=lambda: _bool("LLM_JUDGE", True))
    min_pass_rate: float = field(default_factory=lambda: float(os.environ.get("MIN_PASS_RATE", "0.8")))
    rate_limit_per_minute: int = field(default_factory=lambda: int(os.environ.get("RATE_LIMIT_PER_MINUTE", "10")))
    # 每日上限，保护模型账户；0 表示不限
    daily_jobs_total: int = field(default_factory=lambda: int(os.environ.get("DAILY_JOBS_TOTAL", "0")))
    daily_jobs_per_ip: int = field(default_factory=lambda: int(os.environ.get("DAILY_JOBS_PER_IP", "0")))
    daily_tries_total: int = field(default_factory=lambda: int(os.environ.get("DAILY_TRIES_TOTAL", "0")))
    cors_origins: list[str] = field(default_factory=lambda: [o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()])

    def __post_init__(self) -> None:
        if not self.database_url:
            self.database_url = f"sqlite:///{self.data_dir / 'cnskill.db'}"
        for sub in ("uploads", "skills", "cache"):
            (self.data_dir / sub).mkdir(parents=True, exist_ok=True)

    @property
    def skills_dir(self) -> Path:
        return self.data_dir / "skills"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"
