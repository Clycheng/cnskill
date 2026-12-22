import pytest

SAMPLE_MD = """# 发票核对指南

## 核对流程

首先核对发票抬头和税号是否与公司信息一致。然后核对金额、税率和价税合计是否计算正确。最后在台账中登记发票号码，防止重复报销。

## 判断标准

每张发票必须能在税务平台查验真伪。关键是发票内容要与合同和订单一致。

## 常见错误

不要只看发票图片就入账。例如有员工把同一张电子发票打印两次分别报销，台账登记可以发现这种重复。
"""


@pytest.fixture
def sample_md(tmp_path):
    p = tmp_path / "invoice.md"
    p.write_text(SAMPLE_MD, encoding="utf-8")
    return p
