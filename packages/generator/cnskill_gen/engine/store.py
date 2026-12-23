"""产物存取。下一阶段只能通过 require 读上游，没过关就读不到。"""
from __future__ import annotations

import copy
import hashlib
import json
import threading
from typing import Any, Protocol

from pydantic import BaseModel


class GateNotPassed(RuntimeError):
    """上游阶段还没过关，或过关之后内容又变了。"""


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class Violation(BaseModel):
    rule_id: str
    key: str  # 出问题的那一件；"*" 表示整个阶段
    reason: str
    redo: tuple[str, str] | None = None  # （阶段，编号）；不填就重做本件


class GateResult(BaseModel):
    rule_id: str
    violations: list[Violation] = []

    @property
    def passed(self) -> bool:
        return not self.violations


class Artifact(BaseModel):
    run_id: str
    stage: str
    key: str
    revision: int
    data: dict
    input_hash: str
    content_hash: str


class Store(Protocol):
    def put(self, run_id: str, stage: str, key: str, data: dict, input_hash: str) -> Artifact: ...
    def history(self, run_id: str, stage: str, key: str) -> list[Artifact]: ...
    def activate(self, run_id: str, stage: str, keys: list[str]) -> None: ...
    def current(self, run_id: str, stage: str) -> dict[str, Artifact]: ...
    def pass_stage(self, run_id: str, stage: str, results: list[GateResult]) -> None: ...
    def is_passed(self, run_id: str, stage: str) -> bool: ...
    def require(self, run_id: str, stage: str) -> dict[str, Artifact]: ...
    def log_gate(self, run_id: str, stage: str, results: list[GateResult]) -> None: ...
    def state(self, run_id: str) -> dict: ...
    def save_state(self, run_id: str, state: dict) -> None: ...


class MemoryStore:
    """内存版，供测试和命令行使用。产物只新增，不覆盖。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._items: dict[tuple[str, str, str], list[Artifact]] = {}
        self._active: dict[tuple[str, str], list[str]] = {}
        self._passed: dict[tuple[str, str], str] = {}
        self._state: dict[str, dict] = {}
        self.gate_log: list[tuple[str, str, list[GateResult]]] = []

    def put(self, run_id, stage, key, data, input_hash):
        with self._lock:
            past = self._items.setdefault((run_id, stage, key), [])
            item = Artifact(run_id=run_id, stage=stage, key=key, revision=len(past) + 1, data=copy.deepcopy(data), input_hash=input_hash, content_hash=digest(data))
            past.append(item)
            return item.model_copy(deep=True)

    def history(self, run_id, stage, key):
        with self._lock:
            return [a.model_copy(deep=True) for a in self._items.get((run_id, stage, key), [])]

    def activate(self, run_id, stage, keys):
        """只有应交清单里、且没被移出的产物才算数。"""
        with self._lock:
            self._active[run_id, stage] = list(keys)

    def current(self, run_id, stage):
        with self._lock:
            found = {k: self._items.get((run_id, stage, k)) for k in self._active.get((run_id, stage), [])}
            return {k: v[-1].model_copy(deep=True) for k, v in found.items() if v}

    def _fingerprint(self, run_id: str, stage: str) -> str:
        return digest([self._active.get((run_id, stage)), {k: a.content_hash for k, a in self.current(run_id, stage).items()}])

    def pass_stage(self, run_id, stage, results):
        failed = [r.rule_id for r in results if not r.passed]
        if failed:
            raise ValueError(f"{stage} 还有没通过的规则：{failed}")
        with self._lock:
            if set(self.current(run_id, stage)) != set(self._active.get((run_id, stage), [])):
                raise ValueError(f"{stage} 还有没交的产物")
            self._passed[run_id, stage] = self._fingerprint(run_id, stage)

    def is_passed(self, run_id, stage):
        with self._lock:
            return self._passed.get((run_id, stage)) == self._fingerprint(run_id, stage)

    def require(self, run_id, stage):
        if not self.is_passed(run_id, stage):
            raise GateNotPassed(stage)
        return self.current(run_id, stage)

    def log_gate(self, run_id, stage, results):
        with self._lock:
            self.gate_log.append((run_id, stage, copy.deepcopy(results)))

    def state(self, run_id):
        with self._lock:
            return copy.deepcopy(self._state.get(run_id, {}))

    def save_state(self, run_id, state):
        with self._lock:
            self._state[run_id] = copy.deepcopy(state)
