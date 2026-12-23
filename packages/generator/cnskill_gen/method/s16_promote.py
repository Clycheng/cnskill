"""阶段 1.6：哪些方法值得成为独立入口。模型回答判据，去向和预算由代码算。"""
from __future__ import annotations

from pydantic import BaseModel, Field

from ..engine.gates import s16
from ..engine.roles import JudgeCase, judge
from ..engine.runner import Context, Job
from ..engine.store import digest
from .base import STYLE, MethodStage, data, source_of
from .s15_verify import decisions, final_units, method_text

WEIGHT = {"critical": 8, "high": 4, "medium": 2, "low": 1}


class Answer(BaseModel):
    passed: bool
    reason: str


class Answers(BaseModel):
    intent: Answer
    contract: Answer
    standalone: Answer
    reuse: Answer
    testable: Answer
    frequency: int = Field(ge=1, le=5)


ASK = f"""你是独立审核员，判断一个方法值不值得成为用户能单独找到、单独使用的 Skill。{STYLE}
依据是同一本书里其他方法的名称，待评内容是这个方法。逐条回答是或否，写一句理由，从严判断：
- intent 独立意图：用户不提书名，会不会单独提出这个任务？只是大流程里的一小步，用户不会单独要求的，算否。
- contract 独立契约：有没有自己的输入、步骤、输出和完成标准？
- standalone 独立运行：不先做完其他方法也能正确执行？需要的信息可以直接向用户问到的，算是；必须先跑完另一个方法、用户自己答不上来的，才算否。
- reuse 独立复用：会不会在多个项目里反复用到？
- testable 独立评测：能不能写出明确的该用、不该用和结果对错的测试？
- frequency：预计使用频率，1 很少，5 经常。
输出 JSON：{{"intent":{{"passed":true,"reason":""}},"contract":{{...}},"standalone":{{...}},"reuse":{{...}},"testable":{{...}},"frequency":3}}"""


def verified(ctx: Context) -> list[str]:
    return [k for k, d in decisions(ctx).items() if d["decision"] == "verified"]


NEEDS = ("s0_tasks", "s1_extract", "s1_cover", "s15_merge", "s15_build", "s15_verify", "s15_settle")


class AnswerStage(MethodStage):
    name, needs = "s16_answers", NEEDS

    def jobs(self, ctx):
        built = final_units(ctx)
        names = {k: built[k]["title"] for k in verified(ctx)}
        return [Job(key=k, inputs={"unit": built[k], "others": [v for i, v in names.items() if i != k]}) for k in names]

    def work(self, ctx, job, feedback):
        case = JudgeCase(question="逐条回答五条判据。", material="、".join(job.inputs["others"]), work=method_text(job.inputs["unit"]))
        return judge(ctx.judge_llm or ctx.llm, "s16_answers", ASK, case, Answers).model_dump()

    def gate(self, ctx, artifacts):
        return [s16.S16_01(data(artifacts))]


class PromoteStage(MethodStage):
    """纯代码：算去向、排预算。"""

    name, needs, max_redo = "s16_promote", (*NEEDS, "s16_answers"), 0

    def jobs(self, ctx):
        return [Job(key="destinations", inputs={"answers": digest(data(ctx.require("s16_answers")))})]

    def work(self, ctx, job, feedback):
        answers, built = data(ctx.require("s16_answers")), final_units(ctx)
        weight = {t["id"]: WEIGHT[t["importance"]] for t in ctx.require("s0_tasks")["tasks"].data["tasks"]}
        score = {k: (answers[k]["frequency"], max((weight[t] for t in built[k]["task_ids"]), default=0), len({source_of(p["chunk_id"]) for g in ("conditions", "steps", "judgement") for p in built[k][g]})) for k in answers}
        return {"destinations": s16.settle(answers, sorted(answers, key=lambda k: (*(-x for x in score[k]), k)))}

    def gate(self, ctx, artifacts):
        d = artifacts["destinations"].data["destinations"]
        return [s16.S16_02(d), s16.S16_03(d, data(ctx.require("s16_answers")), verified(ctx))]


STAGES = (AnswerStage(), PromoteStage())
