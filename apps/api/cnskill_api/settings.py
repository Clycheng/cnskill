"""全部配置来自环境变量，启动时读取一次。"""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    return default if raw is None else raw.strip().lower() in ("1", "true", "yes", "on")


def _str(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


@dataclass
class Settings:
    # development / production。生产环境缺少必要配置时拒绝启动
    app_env: str = field(default_factory=lambda: _str("APP_ENV", "development"))
    secret_key: str = field(default_factory=lambda: _str("SECRET_KEY"))
    # 网站地址，写操作只接受来自这里的请求
    public_origin: str = field(default_factory=lambda: _str("PUBLIC_ORIGIN", "http://localhost:3000").rstrip("/"))
    admin_emails: list[str] = field(default_factory=lambda: [e.strip().lower() for e in _str("ADMIN_EMAILS").split(",") if e.strip()])
    smtp_host: str = field(default_factory=lambda: _str("SMTP_HOST"))
    smtp_port: int = field(default_factory=lambda: int(_str("SMTP_PORT", "587")))
    smtp_username: str = field(default_factory=lambda: _str("SMTP_USERNAME"))
    smtp_password: str = field(default_factory=lambda: _str("SMTP_PASSWORD"))
    smtp_from: str = field(default_factory=lambda: _str("SMTP_FROM"))
    smtp_security: str = field(default_factory=lambda: _str("SMTP_SECURITY", "starttls"))
    # 生成时的临时目录，用完就删；生产环境是内存盘
    work_dir: Path = field(default_factory=lambda: Path(_str("WORK_DIR") or Path(tempfile.gettempdir()) / "cnskill"))
    user_storage_mb: int = field(default_factory=lambda: int(_str("USER_STORAGE_MB", "200")))
    # 模型服务不能转写音视频时设为 0，网页会相应隐藏
    media_uploads: bool = field(default_factory=lambda: _bool("MEDIA_UPLOADS", True))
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
    # 每人每天免费几次，北京时间零点恢复
    free_daily_jobs: int = field(default_factory=lambda: int(_str("FREE_DAILY_JOBS", "1")))
    free_daily_tries: int = field(default_factory=lambda: int(_str("FREE_DAILY_TRIES", "3")))
    # 全站每天的免费名额，失败的也算；充值的不受影响
    daily_free_jobs_total: int = field(default_factory=lambda: int(_str("DAILY_FREE_JOBS_TOTAL", "0")))
    daily_free_tries_total: int = field(default_factory=lambda: int(_str("DAILY_FREE_TRIES_TOTAL", "0")))
    # 充值，两项都填才开放
    stripe_secret_key: str = field(default_factory=lambda: _str("STRIPE_SECRET_KEY"))
    stripe_webhook_secret: str = field(default_factory=lambda: _str("STRIPE_WEBHOOK_SECRET"))
    daily_jobs_total: int = field(default_factory=lambda: int(os.environ.get("DAILY_JOBS_TOTAL", "0")))
    daily_tries_total: int = field(default_factory=lambda: int(os.environ.get("DAILY_TRIES_TOTAL", "0")))
    cors_origins: list[str] = field(default_factory=lambda: [o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()])

    def __post_init__(self) -> None:
        if self.stripe_secret_key and not self.stripe_webhook_secret:
            raise RuntimeError("填了 STRIPE_SECRET_KEY，还要填 STRIPE_WEBHOOK_SECRET，否则收不到到账通知")
        if self.app_env == "production":
            missing = [name for name, ok in {
                "DATABASE_URL": self.database_url,
                "SECRET_KEY": len(self.secret_key) >= 32,
                "SMTP_HOST": self.smtp_host,
                "SMTP_FROM": self.smtp_from,
                "PUBLIC_ORIGIN": self.public_origin.startswith("https://"),
            }.items() if not ok]
            if missing:
                raise RuntimeError(f"生产环境缺少配置或配置不合格：{'、'.join(missing)}。SECRET_KEY 至少 32 个字符，PUBLIC_ORIGIN 必须是 https 地址")
        self.database_url = self.database_url or "postgresql+psycopg://cnskill:cnskill@localhost:5432/cnskill"
        self.secret_key = self.secret_key or "development-only"
        self.work_dir.mkdir(parents=True, exist_ok=True)
