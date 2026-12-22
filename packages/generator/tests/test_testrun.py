import json

from cnskill_gen.validate.testrun import _expressed


class FakeLLM:
    mode, model = "llm", "fake"

    def __init__(self, points):
        self.points = points

    def complete(self, task, system, user, *, json_mode=False, context=None):
        return json.dumps({"points": self.points}, ensure_ascii=False)


ANSWER = "发票 10004：抬头与公司登记信息**不一致**，请重开。"


def test_paraphrase_counts_only_with_real_quote():
    ok = FakeLLM([{"point": "抬头不一致", "expressed": True, "quote": "抬头与公司登记信息不一致"}])
    assert "抬头不一致" in _expressed(ok, ANSWER, ["抬头不一致"])


def test_fabricated_quote_or_negative_verdict_is_rejected():
    fake = FakeLLM([{"point": "税号有误", "expressed": True, "quote": "税号与登记信息不符"}])
    assert _expressed(fake, ANSWER, ["税号有误"]) == {}
    no = FakeLLM([{"point": "税号有误", "expressed": False, "quote": "抬头与公司登记信息"}])
    assert _expressed(no, ANSWER, ["税号有误"]) == {}
