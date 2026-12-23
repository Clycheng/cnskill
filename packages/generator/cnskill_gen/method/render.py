"""能力卡的正文。编译和测试用的是同一份文字。"""
from __future__ import annotations

EFFORT = "每一项都写到用户能直接照做：具体动作、时间、示例或话术。"
DETAIL = f"上面是最低要求。{EFFORT}任务需要而卡片没写到的常识内容也要补上，注明是一般经验，不说成原书的方法。"
KIND = {"not_for": "不适用", "warning": "作者警告", "blind_spot": "作者盲点", "confusable": "容易混淆"}


def lines(items: list[str]) -> str:
    return "\n".join(f"- {x}" for x in items) if items else "- （无）"


def render_card(c: dict) -> str:
    r = c["r"][0]
    quote = f"> {r['quote']}" + (f"\n>\n> 译：{r['zh']}" if r["zh"].strip() else "")
    more = f"\n\n还见于：{'；'.join(c['r_more'])}" if c["r_more"] else ""
    cases = [f"**{a['kind']}{f'（{a_type}）' if (a_type := a.get('type')) else ''}**：{a['situation']} → {a['action']} → {a['outcome']}" + (f"（{a['source']}）" if a.get("source") else "") for a in c["a1"]]
    note = f"{c['case_note']}，下面是虚构的演练，只用来说明怎么做。\n\n" if c["case_note"] else ""
    differs = f"\n\n**和相邻方法的区别**：\n{lines([d['text'] for d in c['differs']])}" if c.get("differs") else ""
    steps = "\n".join(f"{n}. {s['action']}\n   - 完成标准：{s['done_when']}" for n, s in enumerate(c["steps"], 1))
    inputs = [f"{i['name']}（{'必需' if i['required'] else '可选'}）。缺了先问：{i['ask']}" for i in c["inputs"]]
    related = f"\n\n## 相关能力\n\n{lines([d['text'] for d in c['related']])}" if c.get("related") else ""
    return f"""# {c['title']}

## R · 原文

{quote}

出处：{r['source']}{more}

## I · 解释

{chr(10).join(x + '  ' for x in c['i']).rstrip()}

## A1 · 案例

{note}{lines(cases)}

## A2 · 什么时候用

{lines([f"{t['scene']}。用户会说：“{t['says']}”" for t in c['triggers']])}

关键词：{'、'.join([*c['keywords_zh'], *c['keywords_en']])}{differs}

## E · 执行

**需要的信息**：

{lines(inputs)}

**步骤**：

{steps}

**分支**：

{lines(c['branches'])}

**交付**：

{lines(c['outputs'])}
- {DETAIL}

## B · 边界

{lines([f"{KIND[b['kind']]}：{b['text']}" for b in c['boundaries']])}{related}
"""
