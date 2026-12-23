import json

import pytest

from cnskill_gen.engine import runner, vendor
from cnskill_gen.engine.runner import Context, Job, check_refs, run
from cnskill_gen.engine.store import GateNotPassed, GateResult, MemoryStore, Violation
from cnskill_gen.llm import LLMError, LLMUnavailable


class Fake:
    """可编程的阶段：items 是应交清单，bad 里的编号前 n 次交出不合格内容。"""

    version, max_redo = "1", 2

    def __init__(self, name, items=("a", "b", "c"), needs=(), bad=None, sev="high", redo=None, raises=None):
        self.name, self.items, self.needs, self.bad, self.sev, self.redo, self.raises = name, items, needs, dict(bad or {}), sev, redo, dict(raises or {})
        self.calls, self.seen = [], {}

    def jobs(self, ctx):
        up = {n: {k: a.data for k, a in ctx.require(n).items()} for n in self.needs}
        return [Job(key=k, inputs={n: d.get(k) for n, d in up.items()}) for k in self.items if all(k in d for d in up.values())]

    def work(self, ctx, job, feedback):
        self.calls.append(job.key)
        self.seen[job.key] = feedback
        if job.key in self.raises:
            raise self.raises.pop(job.key)
        n = self.calls.count(job.key)
        return {"value": f"{job.key}{n}", "ok": n > self.bad.get(job.key, 0), "passed": True, "status": "complete"}

    def gate(self, ctx, artifacts):
        return [GateResult(rule_id="T", violations=[Violation(rule_id="T", key=k, reason=f"{k} 不合格", redo=(self.redo, k) if self.redo else None) for k, a in artifacts.items() if not a.data["ok"]])]

    def severity(self, ctx, v):
        return self.sev


def ctx(store=None, **kw):
    return Context(run_id="r", store=store or MemoryStore(), **kw)


# ---------- 存取 ----------
def test_require_raises_before_gate():
    s = MemoryStore()
    s.put("r", "s0", "a", {"x": 1}, "h")
    s.activate("r", "s0", ["a"])
    with pytest.raises(GateNotPassed):
        s.require("r", "s0")
    s.pass_stage("r", "s0", [])
    assert s.require("r", "s0")["a"].data == {"x": 1}


def test_revisions_are_append_only_and_change_reopens_gate():
    s = MemoryStore()
    s.put("r", "s0", "a", {"x": 1}, "h")
    s.activate("r", "s0", ["a"])
    s.pass_stage("r", "s0", [])
    s.put("r", "s0", "a", {"x": 2}, "h2")
    assert [(a.revision, a.data["x"]) for a in s.history("r", "s0", "a")] == [(1, 1), (2, 2)]
    with pytest.raises(GateNotPassed):  # 过关之后又改过，必须重新过关
        s.require("r", "s0")


def test_reader_cannot_modify_stored_artifact():
    s = MemoryStore()
    s.put("r", "s0", "a", {"x": [1]}, "h")
    s.activate("r", "s0", ["a"])
    s.pass_stage("r", "s0", [])
    s.require("r", "s0")["a"].data["x"].append(2)
    assert s.require("r", "s0")["a"].data["x"] == [1]


def test_pass_stage_rejects_failure_and_missing():
    s = MemoryStore()
    s.activate("r", "s0", ["a"])
    with pytest.raises(ValueError):
        s.pass_stage("r", "s0", [])
    with pytest.raises(ValueError):
        s.pass_stage("r", "s0", [GateResult(rule_id="T", violations=[Violation(rule_id="T", key="a", reason="x")])])


# ---------- 调度 ----------
def test_order_is_enforced():
    with pytest.raises(ValueError, match="顺序"):
        run([Fake("s1", needs=("s0",)), Fake("s0")], ctx())


def test_only_named_item_is_redone_with_reason():
    st = Fake("s0", bad={"b": 1})
    assert run([st], ctx()).status == "complete"
    assert sorted(st.calls) == ["a", "b", "b", "c"] and st.seen["b"] == ["b 不合格"] and st.seen["a"] == []


def test_exhausted_item_is_withdrawn_and_reported():
    first, second = Fake("s0", bad={"b": 9}), Fake("s1", needs=("s0",))
    c = ctx()
    state = run([first, second], c)
    assert state.status == "draft" and [(g.stage, g.key) for g in state.gaps] == [("s0", "b")]
    assert first.calls.count("b") == 3 and "b" not in second.calls  # 下游看不到被移出的内容
    assert c.withdrawn("s0") == {"b"}


def test_model_claims_are_ignored():
    st = Fake("s0", items=("a",), bad={"a": 9}, sev="stop")  # 产物里一直写着 passed / complete
    assert run([st], ctx()).status == "stopped"


def test_bad_output_is_redone_but_not_counted_as_empty():
    st = Fake("s0", raises={"b": LLMError("不是 JSON")})
    assert run([st], ctx()).status == "complete" and st.calls.count("b") == 2


def test_service_outage_pauses_and_resumes_without_repeating():
    store, st = MemoryStore(), Fake("s0", raises={"b": LLMUnavailable("503")})
    with pytest.raises(LLMUnavailable):
        run([st], ctx(store, concurrency=1))
    done = set(st.calls) - {"b"}
    assert runner.final_state([st], ctx(store)).status == "running"
    assert run([st], ctx(store, concurrency=1)).status == "complete"
    assert all(st.calls.count(k) == 1 for k in done | {"c"})


def test_upstream_redo_reworks_only_dependents():
    up = Fake("s0")
    down = Fake("s1", needs=("s0",), bad={"b": 1}, redo="s0")
    assert run([up, down], ctx()).status == "complete"
    assert sorted(up.calls) == ["a", "b", "b", "c"] and sorted(down.calls) == ["a", "b", "b", "c"]


def test_finished_run_repeats_nothing():
    store, st = MemoryStore(), Fake("s0")
    run([st], ctx(store))
    run([st], ctx(store))
    assert len(st.calls) == 3


def test_redo_target_must_be_upstream():
    with pytest.raises(ValueError, match="上游"):
        run([Fake("s0", bad={"a": 1}, redo="s9")], ctx())


def test_made_up_id_is_violation():
    s = MemoryStore()
    a = s.put("r", "s0", "a", {"refs": ["S01-c001", "S99-c999"]}, "h")
    result = check_refs("R", {"a": a}, lambda d: d["refs"], ["S01-c001"])
    assert not result.passed and "S99-c999" in result.violations[0].reason


# ---------- 仓颉版本 ----------
def test_vendored_cangjie_is_unchanged():
    assert vendor.recorded() == {"version": "2.5.0", "files": vendor.digests()}
    assert sum(k.startswith("methodology/") for k in vendor.digests()) == 9
