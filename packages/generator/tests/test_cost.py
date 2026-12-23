"""花费：每次调用都记账，到上限就停，没有上限或单价就不开始。"""
import json
import threading

import httpx
import pytest

from cnskill_gen.cost import BudgetExceeded, Meter, Metered, Price, estimate, guess_tokens, price_for
from cnskill_gen.llm import LLMConfig, LLMError, LLMUnavailable, OpenAICompatLLM

PRICE = Price(input=2, cached=0.5, output=8)


class Fake:
    mode, model = "llm", "fake"

    def __init__(self, reply="好"):
        self.reply, self.asked = reply, []

    def complete(self, task, system, user, *, json_mode=False, context=None):
        self.asked.append(task)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def real(handler):
    return OpenAICompatLLM(LLMConfig(base_url="http://fake/v1", api_key="k", model="m"), client=httpx.Client(transport=httpx.MockTransport(handler)))


def answer(usage):
    return lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "好"}}], **({"usage": usage} if usage else {})})


def test_bill_uses_the_numbers_the_service_reports():
    m = Meter()
    Metered(real(answer({"prompt_tokens": 1_000_000, "completion_tokens": 100_000, "prompt_tokens_details": {"cached_tokens": 400_000}})), m, PRICE).complete("s4_pick", "s", "u")
    r = m.report()
    assert r["cost_usd"] == pytest.approx(0.6 * 2 + 0.4 * 0.5 + 0.1 * 8) and r["guessed_calls"] == 0
    assert r["by_task"]["s4_pick"]["calls"] == 1 and r["input_tokens"] == 1_000_000


def test_without_reported_usage_it_guesses_and_says_so():
    m = Meter()
    Metered(real(answer(None)), m, PRICE).complete("a", "系统" * 50, "用户" * 50)
    assert m.report()["guessed_calls"] == 1 and m.report()["input_tokens"] >= 150


def test_stops_before_the_call_that_would_go_over():
    m, inner = Meter(limit=0.05), Fake("长" * 2000)
    llm = Metered(inner, m, PRICE)
    with pytest.raises(BudgetExceeded, match="上限"):
        for _ in range(100):
            llm.complete("a", "", "字" * 1000)
    assert 0 < len(inner.asked) < 10 and m.report()["cost_usd"] <= 0.05
    assert issubclass(BudgetExceeded, LLMUnavailable)  # 引擎会停下，不会当成“回答不合格”继续重试


def test_parallel_calls_cannot_slip_past_the_limit():
    m = Meter(limit=0.1)
    llm = Metered(Fake("长" * 1500), m, PRICE)

    def work():
        try:
            for _ in range(50):
                llm.complete("a", "", "字" * 1000)
        except BudgetExceeded:
            pass

    ts = [threading.Thread(target=work) for _ in range(24)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert m.report()["cost_usd"] <= 0.1


def test_failed_call_is_charged_as_if_it_ran():
    m = Meter()
    with pytest.raises(LLMError):
        Metered(Fake(LLMError("断了")), m, PRICE).complete("a", "", "字" * 100)
    assert m.report()["cost_usd"] > 0


def test_simple_tasks_go_to_the_cheap_model_and_the_rest_do_not():
    m, big, small = Meter(), Fake(), Fake()
    llm = Metered(big, m, PRICE, fast=small, fast_price=Price(0.4, 0.1, 1.6))
    for t in ("s4_pick", "s2_cards", "s1_extract:framework"):
        llm.complete(t, "s", "u")
    assert small.asked == ["s4_pick"] and big.asked == ["s2_cards", "s1_extract:framework"]


def test_known_price_only_applies_to_the_official_service(monkeypatch):
    for k in ("INPUT", "CACHED", "OUTPUT"):
        monkeypatch.delenv(f"LLM_PRICE_{k}", raising=False)
    assert price_for("gpt-4.1", "https://api.openai.com/v1") == Price(2, 0.5, 8)
    assert price_for("gpt-4.1", "https://relay.example/v1") is None and price_for("new-model", "https://api.openai.com/v1") is None
    monkeypatch.setenv("LLM_PRICE_INPUT", "3")
    monkeypatch.setenv("LLM_PRICE_OUTPUT", "9")
    assert price_for("gpt-4.1", "https://relay.example/v1") == Price(3, 3, 9)


def test_estimate_grows_with_the_source_and_shrinks_with_a_cheap_model():
    low, high = estimate(300_000, PRICE)
    assert 0 < low < high and estimate(30_000, PRICE)[1] < high and estimate(300_000, PRICE, Price(0.4, 0.1, 1.6))[1] < high


def test_guess_never_counts_chinese_as_free():
    assert guess_tokens("定位" * 100) >= 200 and guess_tokens("a" * 300) == 100


def job(tmp_path, llm, **cfg):
    from cnskill_gen import pipeline as p
    from cnskill_gen.retrieve.search import NoSearch

    f = tmp_path / "a.md"
    f.write_text("# 一\n\n先问客户现在怎么解决这个问题。\n\n# 二\n\n再写出两个备选方案。\n" * 40, encoding="utf-8")
    said = []
    args = dict(llm=llm, search=NoSearch(), cfg=p.PipelineConfig(data_dir=tmp_path / "d", engine="strict", **cfg), allocate=lambda plan: (tmp_path / "o", "0.1.0"), emit=said.append)
    return p, p.JobInput(requirement="准备报价", uploads=[p.Upload(f, "a.md")], skip_questions=True), args, said


def test_paid_strict_run_refuses_to_start_without_a_limit_or_price(tmp_path, monkeypatch):
    for k in ("INPUT", "OUTPUT"):
        monkeypatch.delenv(f"LLM_PRICE_{k}", raising=False)
    calls = []
    llm = real(lambda r: calls.append(1))
    for cfg, word in (({}, "上限"), ({"max_cost_usd": 1}, "单价")):
        p, j, args, _ = job(tmp_path, llm, **cfg)
        with pytest.raises(LLMError, match=word):
            p.run_pipeline(j, **args)
    assert not calls


def test_run_stops_before_reading_when_even_the_low_estimate_is_too_much(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PRICE_INPUT", "2000")
    monkeypatch.setenv("LLM_PRICE_OUTPUT", "8000")
    calls = []

    def handler(r):
        calls.append(1)
        text = json.dumps({"goal": "准备报价", "name_zh": "报价助手", "slug": "q", "description_zh": "报价"}, ensure_ascii=False)
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}})

    p, j, args, said = job(tmp_path, real(handler), max_cost_usd=60)
    with pytest.raises(BudgetExceeded, match="预计"):
        p.run_pipeline(j, **args)
    assert len(calls) == 1 and any("已花" in e.message for e in said)


def test_sample_reads_only_a_part_and_says_so(tmp_path, monkeypatch):
    p, j, args, said = job(tmp_path, Fake('{"goal":"准备报价","name_zh":"报价助手","slug":"q","description_zh":"报价"}'), sample_chars=300)
    got = {}

    def stop(job, plan, sources, chunks, **k):
        got["n"] = sum(len(c.text) for c in chunks)
        raise RuntimeError("到这里就够")

    monkeypatch.setattr(p, "_strict", stop)
    with pytest.raises(RuntimeError, match="够"):
        p.run_pipeline(j, **args)
    assert 0 < got["n"] <= 900 and any("试跑" in e.message for e in said)


def test_deepseek_is_priced_at_its_peak_rate_so_the_limit_holds_all_day(monkeypatch):
    for k in ("INPUT", "OUTPUT"):
        monkeypatch.delenv(f"LLM_PRICE_{k}", raising=False)
    assert price_for("deepseek-flash", "https://api.deepseek.com") == Price(0.3, 0.006, 1.2)
    assert price_for("deepseek-v4-pro", "https://api.deepseek.com/v1") == Price(1.32, 0.044, 3.96)


@pytest.mark.parametrize(("base", "off"), [("https://api.deepseek.com", True), ("http://fake/v1", False)])
def test_deepseek_thinking_is_off_unless_asked(monkeypatch, base, off):
    """它默认先思考再答，思考的字数也算在回答里。别家不认识这个参数，不能乱发。"""
    monkeypatch.delenv("LLM_THINKING", raising=False)
    seen = []
    llm = OpenAICompatLLM(LLMConfig(base_url=base, api_key="k", model="m"), client=httpx.Client(transport=httpx.MockTransport(lambda r: (seen.append(json.loads(r.content)), answer(None)(r))[1])))
    llm.complete("a", "s", "u")
    assert (seen[0].get("thinking") == {"type": "disabled"}) == off and ("thinking" in seen[0]) == off
    monkeypatch.setenv("LLM_THINKING", "1")
    llm.complete("a", "s", "u")
    assert "thinking" not in seen[1]


def test_payment_required_is_reported_as_an_empty_account():
    with pytest.raises(LLMUnavailable, match="额度"):
        real(lambda r: httpx.Response(402, json={"error": {"message": "Insufficient Balance"}})).complete("a", "s", "u")


def test_draft_from_a_sample_never_passes(tmp_path):
    from cnskill_gen import pipeline as p

    from .method.test_make_flow import CHUNKS, NEED, Maker

    llm = Maker()
    llm.mode, llm.model = "llm", "fake"
    plan = p.TaskPlan(goal="准备报价", name_zh="报价助手", slug="quote-helper", description_zh="帮人准备报价")
    r = p._strict(p.JobInput(requirement=NEED, uploads=[], skip_questions=True), plan, [], CHUNKS, llm=llm, cfg=p.PipelineConfig(data_dir=tmp_path / "d", engine="strict", sample_chars=10), allocate=lambda plan: (tmp_path / "o", "0.1.0"), emit=lambda e: None)
    assert not r.report.passed and any("试跑" in e for e in r.report.errors)


def test_separate_judge_without_a_price_also_blocks_the_start(monkeypatch):
    """裁判单独配了模型却不知道单价，就会有一笔钱不受上限管。"""
    from cnskill_gen.cost import metered

    for k, v in {"LLM_BASE_URL": "https://api.deepseek.com", "LLM_MODEL": "deepseek-flash", "LLM_JUDGE_MODEL": "unknown"}.items():
        monkeypatch.setenv(k, v)
    for k in ("LLM_PRICE_INPUT", "LLM_JUDGE_PRICE_INPUT", "LLM_FAST_MODEL"):
        monkeypatch.delenv(k, raising=False)
    llm = OpenAICompatLLM(LLMConfig.from_env())
    with pytest.raises(LLMError, match="单价"):
        metered(llm, 1, strict=True)
    monkeypatch.setenv("LLM_JUDGE_MODEL", "deepseek-v4-pro")
    assert metered(llm, 1, strict=True).price == Price(0.3, 0.006, 1.2)
