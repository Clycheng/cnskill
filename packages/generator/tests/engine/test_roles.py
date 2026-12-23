"""模型结果里个别几条写坏时的处理。"""
import json

import pytest
from pydantic import BaseModel

from cnskill_gen.engine.roles import OutputInvalid, author


class Row(BaseModel):
    id: str
    level: int


class Rows(BaseModel):
    rows: list[Row]


class Words(BaseModel):
    problems: list[str]


class Fake:
    def __init__(self, data):
        self.data, self.asked = data, 0

    def complete(self, *a, **k):
        self.asked += 1
        return json.dumps(self.data)


def ask(data, schema):
    llm = Fake(data)
    return author(llm, "t", "s", schema), llm.asked


def test_one_bad_row_does_not_waste_the_good_ones():
    got, asked = ask({"rows": [{"id": "a", "level": 1}, {"id": "b"}]}, Rows)
    assert [r.id for r in got.rows] == ["a"] and asked == 2  # 先要求重写，还不行才去掉


@pytest.mark.parametrize("data,schema", [({"rows": [{"id": "b"}]}, Rows), ({"problems": ["漏了一项", None]}, Words), ({}, Rows)])
def test_nothing_usable_or_dropped_problems_still_fail(data, schema):
    with pytest.raises(OutputInvalid):
        ask(data, schema)


def test_only_missing_fields_are_asked_again():
    class Two(BaseModel):
        a: str
        b: str

    class Forgetful(Fake):
        def complete(self, task, system, user, **k):
            self.asked += 1
            return json.dumps({"b": "补"} if "漏了这些字段：b" in user else {"a": "好"})

    assert author(Forgetful(None), "t", "s", Two).model_dump() == {"a": "好", "b": "补"}
