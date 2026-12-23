"""读取规则登记表。"""
from __future__ import annotations

import importlib
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    source: str
    text: str
    check: Literal["code", "judge"]
    on_fail: Literal["redo", "stop"]
    gate: str | None = None
    pending_task: int | None = None

    @model_validator(mode="after")
    def _one_of(self):
        if (self.gate is None) == (self.pending_task is None):
            raise ValueError(f"{self.id}：gate 和 pending_task 必须且只能填一个")
        return self

    def resolve(self) -> Any:
        module, name = self.gate.split(":")
        return getattr(importlib.import_module(module), name)


@lru_cache(maxsize=1)
def _raw() -> dict:
    return yaml.safe_load((Path(__file__).parent / "rules.yaml").read_text(encoding="utf-8"))


def load_rules() -> list[Rule]:
    return [Rule(**r) for r in _raw()["rules"]]


def reviewed_digest() -> str:
    return _raw()["reviewed_digest"]
