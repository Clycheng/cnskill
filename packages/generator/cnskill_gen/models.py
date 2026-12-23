"""流水线各阶段之间传递的数据结构。每一步只依赖这些类型，换实现不影响其他步骤。"""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
Permission = Literal["read_only", "write_files", "run_commands", "network", "external_api"]


class ToolSpec(BaseModel):
    name: str
    description: str
    parameters: dict = Field(default_factory=lambda: {"type": "object", "properties": {}})


class TaskPlan(BaseModel):
    """需求拆解结果。"""

    name_zh: str
    slug: str
    goal: str
    inputs: list[str] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)
    knowledge_needs: list[str] = Field(default_factory=list)
    search_queries: list[str] = Field(default_factory=list)
    needs_scripts: bool = False
    tools: list[ToolSpec] = Field(default_factory=list)
    agent_form: str = "对话式助手"
    permissions: list[Permission] = Field(default_factory=lambda: ["read_only"])
    questions: list[str] = Field(default_factory=list, description="信息不足时要追问的问题")

    @field_validator("permissions")
    @classmethod
    def _non_empty(cls, v: list[str]) -> list[str]:
        return sorted(set(v)) or ["read_only"]


class Section(BaseModel):
    title: str
    text: str


class Document(BaseModel):
    title: str
    author: str | None = None
    sections: list[Section]


class Source(BaseModel):
    """一个知识源及其元数据（写入 sources.json）。"""

    id: str  # S01
    title: str
    author: str | None = None
    kind: Literal["upload", "url", "search", "book", "model_knowledge"]
    url: str | None = None
    path: str | None = None
    fetched_at: str
    content_hash: str
    document: Document | None = Field(default=None, exclude=True)
    rights: str | None = None  # 自动找来的资料：凭什么可以用
    used_sections: list[str] = Field(default_factory=list)

    def metadata(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "author": self.author,
            "kind": self.kind,
            "url": self.url,
            "path": self.path,
            "sections": self.used_sections,
            "fetched_at": self.fetched_at,
            **({"rights": self.rights} if self.rights else {}),
            "content_hash": self.content_hash,
        }


class Chunk(BaseModel):
    id: str  # S01-c003
    source_id: str
    section: str
    text: str


class Overview(BaseModel):
    """阶段 0：整体理解。"""

    thesis: str
    skeleton: list[str] = Field(default_factory=list)
    key_tasks: list[str] = Field(default_factory=list)
    limits: list[str] = Field(default_factory=list)


CandidateType = Literal["framework", "principle", "case", "counter_example", "term"]


class Candidate(BaseModel):
    """阶段 1：抽取出的候选单元。"""

    id: str
    type: CandidateType
    title: str
    chunk_id: str | None = None
    source_quote: str = ""
    summary: str = ""
    steps: list[str] = Field(default_factory=list)
    conditions: str = ""
    members: list[str] = Field(default_factory=list, description="合并进来的其他候选 id，写卡片时一起作为依据")


class Verdict(BaseModel):
    """阶段 1.5：三重验证结论。"""

    candidate_id: str
    decision: Literal["verified", "reference", "needs_review", "rejected"]
    v1_source: bool
    v2_executable: bool
    v3_gain: bool
    reason: str
    merged_into: str | None = None


class TaskCoverage(BaseModel):
    """关键任务的去向：查漏用，也写进报告。"""

    task: str
    candidate_ids: list[str] = Field(default_factory=list)
    status: Literal["covered", "reference", "gap"] = "gap"
    reread: bool = False


class CardStep(BaseModel):
    title: str
    detail: str
    check: str = ""


class Card(BaseModel):
    """阶段 2：RIA++ 能力卡。"""

    slug: str
    title: str
    r_quote: str
    r_source: str  # 例如 "S01 · 第 2 章"
    r_more: list[str] = Field(default_factory=list, description="同一方法的其他出处")
    interpretation: str
    a1_cases: list[str] = Field(default_factory=list)
    a2_triggers: list[str] = Field(default_factory=list)
    a2_not_for: list[str] = Field(default_factory=list)
    e_inputs: list[str] = Field(default_factory=list)
    e_steps: list[CardStep] = Field(default_factory=list)
    e_outputs: list[str] = Field(default_factory=list)
    e_done_when: str = ""
    boundaries: list[str] = Field(default_factory=list)

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str) -> str:
        if not SLUG_RE.match(v):
            raise ValueError(f"能力卡 slug 不合法：{v}")
        return v


class IOField(BaseModel):
    name: str
    type: str = "string"
    description: str
    required: bool = True


class TestCase(BaseModel):
    id: str
    name: str
    kind: Literal["should_trigger", "should_not_trigger", "output"]
    input: str
    must_include: list[str] = Field(default_factory=list)
    must_not_include: list[str] = Field(default_factory=list)
    rubric: str = ""
    holdout: bool = False  # 保留题：返工时看不到，只用于最后验收


class SkillSpec(BaseModel):
    """组装阶段的结果：渲染成 Skill 包所需的全部内容。"""

    name_zh: str
    description_zh: str
    triggers: list[str]
    not_for: list[str]
    scenarios: list[str]
    limits: list[str]
    principles: list[str]
    steps: list[CardStep]
    prompt_system: str
    prompt_workflow: str
    inputs: list[IOField]
    outputs: list[IOField]
    example_input: str
    example_output: str
    tags: list[str] = Field(default_factory=list)
    permission_notes: dict[str, str] = Field(default_factory=dict)


class Event(BaseModel):
    """进度事件，写入任务表供网页实时显示。"""

    stage: str
    message: str
    progress: float = Field(ge=0, le=1)
    level: Literal["info", "warning", "error"] = "info"
