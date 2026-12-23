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


def check_static(pkg: Path, chunks: list[Chunk] | None = None) -> tuple[list[str], list[str]]:
    """不用模型的检查：结构、安全、原文复制。"""
    errors, warnings = check_structure(pkg)
    e, w = check_safety(pkg)
    errors += e
    warnings += w
    if chunks:
        errors += check_copying(pkg, chunks)
    return errors, warnings


def make_report(errors: list[str], warnings: list[str], tests: dict, min_pass_rate: float = 0.8) -> Report:
    errors, warnings = list(errors), list(warnings)
    total, ok = tests.get("total", 0), tests.get("passed", 0)
    if total and ok / total < min_pass_rate:
        errors.append(f"测试通过率 {ok}/{total}，低于要求的 {int(min_pass_rate * 100)}%")
    compare = tests.get("compare")
    if compare and compare["items"] and compare["better"] <= compare["worse"]:
        warnings.append(f"和不装 Skill 的回答相比没有优势：更好 {compare['better']} 题，差不多 {compare['same']} 题，更差 {compare['worse']} 题")
    tests = {k: v for k, v in tests.items() if k != "answers"}
    return Report(passed=not errors, errors=errors, warnings=warnings, tests=tests, judge_score=tests.get("judge_score"), checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))


def validate_package(pkg: Path, *, llm: LLM | None = None, chunks: list[Chunk] | None = None, judge: bool = False, min_pass_rate: float = 0.8, concurrency: int = 4) -> Report:
    errors, warnings = check_static(pkg, chunks)
    tests: dict = {}
    if llm is None:
        warnings.append("未运行测试用例（没有可用的模型）")
    elif not errors:
        tests = run_tests(pkg, llm, judge=judge, concurrency=concurrency)
    return make_report(errors, warnings, tests, min_pass_rate)
