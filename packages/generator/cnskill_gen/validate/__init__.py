"""校验：结构、安全、原文复制、测试试跑、可选 LLM 裁判。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from ..llm import LLM
from ..models import Chunk
from .copyright import check_copying
from .safety import check_safety
from .structure import check_structure
from .testrun import run_tests


@dataclass
class Report:
    passed: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    tests: dict = field(default_factory=dict)
    judge_score: float | None = None
    checked_at: str = ""

    def to_dict(self) -> dict:
        return {
            "passed": self.passed,
            "errors": self.errors,
            "warnings": self.warnings,
            "tests": self.tests,
            "judge_score": self.judge_score,
            "checked_at": self.checked_at,
        }


def validate_package(pkg: Path, *, llm: LLM | None = None, chunks: list[Chunk] | None = None, judge: bool = False, min_pass_rate: float = 0.8, concurrency: int = 4) -> Report:
    errors, warnings = [], []
    e, w = check_structure(pkg)
    errors += e
    warnings += w
    e, w = check_safety(pkg)
    errors += e
    warnings += w
    if chunks:
        errors += check_copying(pkg, chunks)
    tests: dict = {}
    score = None
    if llm is not None and not errors:
        tests = run_tests(pkg, llm, judge=judge, concurrency=concurrency)
        total, ok = tests["total"], tests["passed"]
        if total and ok / total < min_pass_rate:
            errors.append(f"测试通过率 {ok}/{total}，低于要求的 {int(min_pass_rate * 100)}%")
        score = tests.get("judge_score")
    elif llm is None:
        warnings.append("未运行测试用例（没有可用的模型）")
    return Report(passed=not errors, errors=errors, warnings=warnings, tests=tests, judge_score=score, checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
