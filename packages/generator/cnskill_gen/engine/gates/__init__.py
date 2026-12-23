"""关卡函数。只看产物数据，不看模型怎么说。函数名就是规则编号，和 rules.yaml 一一对应。"""
from __future__ import annotations

from typing import Iterable

from ..store import GateResult, Violation


def result(rule_id: str, faults: Iterable[tuple[str, str] | tuple[str, str, tuple[str, str]]]) -> GateResult:
    """faults 里每项是（编号，原因）或（编号，原因，退回到哪里）。"""
    return GateResult(rule_id=rule_id, violations=[Violation(rule_id=rule_id, key=f[0], reason=f[1], redo=f[2] if len(f) > 2 else None) for f in faults])


def blank(value: object) -> bool:
    return not str(value or "").strip()
