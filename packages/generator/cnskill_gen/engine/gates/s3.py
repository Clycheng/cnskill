"""阶段 3 的关卡：关系、区别、术语和参考内容的位置。"""
from __future__ import annotations

from typing import Iterable

from ..store import GateResult
from . import blank, result

KINDS = {"depends": "依赖", "contrasts": "对比", "composes": "组合"}


def cycle(links: list[dict]) -> list[str]:
    """依赖里成环的编号；没有环返回空。"""
    after: dict[str, set[str]] = {}
    for x in links:
        if x["kind"] == "depends":
            after.setdefault(x["source"], set()).add(x["target"])
    while after:
        free = [k for k, v in after.items() if not v & set(after)]
        if not free:
            return sorted(after)
        for k in free:
            del after[k]
    return []


def S3_01(links: list[dict], known: Iterable[str]) -> GateResult:
    ids, out = set(known), []
    for x in links:
        name = f"{x['source']}→{x['target']}"
        if x["kind"] not in KINDS or x["source"] == x["target"] or not {x["source"], x["target"]} <= ids:
            out.append(("links", f"{name} 的类型或指向不对"))
        if blank(x["reason"]):
            out.append(("links", f"{name} 没有写理由"))
    ring = cycle(links)
    return result("S3-01", out + ([("links", "依赖绕成了圈：" + "、".join(ring))] if ring else []))


def S3_02(links: list[dict], verdicts: dict[str, bool]) -> GateResult:
    """每条关系都要裁判认可；一条都没有是允许的。"""
    return result("S3-02", [("links", f"{x['id']} 没有得到裁判认可，不能保留") for x in links if verdicts.get(x["id"]) is not True])


def S3_03(links: list[dict], cards: dict[str, dict]) -> GateResult:
    """对比关系的两张卡都要写明什么时候改用对方。"""
    out = []
    for x in links:
        if x["kind"] == "contrasts":
            for a, b in ((x["source"], x["target"]), (x["target"], x["source"])):
                if a in cards and b in cards and not any(d["to"] == b and not blank(d["text"]) for d in cards[a].get("differs", [])):
                    out.append(("links", f"{a} 没有写和 {b} 的区别"))
    return result("S3-03", out)


def S3_04(files: dict[str, str], placed: dict[str, dict]) -> GateResult:
    """placed：参考内容编号 →（标题，登记的文件）。标题必须真的在那个文件里。"""
    out = [("book", f"{k}“{p['title']}”没有写进 {p['file']}") for k, p in placed.items() if p["title"] not in files.get(p["file"], "")]
    return result("S3-04", out + ([("book", "缺术语表")] if blank(files.get("references/glossary.md")) else []))


def S3_05(entry: dict, known: Iterable[str]) -> GateResult:
    """总入口写清原则、不负责的事和停止条件。"""
    ids, out = set(known), []
    if not 3 <= len(entry["principles"]) <= 7:
        out.append("核心原则要 3–7 条")
    out += [f"原则“{p['text'][:20]}”没有对应到方法" for p in entry["principles"] if blank(p["text"]) or not p["from"] or not set(p["from"]) <= ids]
    if not [x for x in entry["out_of_scope"] if not blank(x)]:
        out.append("没有写不负责的事")
    if not [x for x in entry["stop_conditions"] if not blank(x)]:
        out.append("没有写停止条件")
    if not 40 <= len(entry["description"].strip()) <= 600:
        out.append(f"说明有 {len(entry['description'].strip())} 字，要 40–600 字")
    return result("S3-05", [("entry", f) for f in out])
