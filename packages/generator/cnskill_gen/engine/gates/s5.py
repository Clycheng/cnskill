"""阶段 5 的关卡：同一份能力包、结构合格、长文只写验证过的内容、每个能力都能找到。"""
from __future__ import annotations

from typing import Iterable

from ..store import GateResult
from . import blank, result


def S5_01(out: dict) -> GateResult:
    """两种成品必须来自同一份能力包，能力卡逐字相同。"""
    faults = [] if out["bundle_hash"] == out["single_from"] == out["pack_from"] else ["两种成品不是来自同一份能力包"]
    pick = lambda files: {p.rsplit("references/capabilities/", 1)[1]: t for p, t in files.items() if "references/capabilities/" in p}  # noqa: E731
    if pick(out["single"]) != pick(out["pack"]):
        faults.append("两种成品的能力卡不一样")
    return result("S5-01", [("package", f) for f in faults])


def S5_02(out: dict) -> GateResult:
    return result("S5-02", [("package", f"结构校验没过：{e}") for e in out["errors"]] + ([] if out["checked"] else [("package", "没有运行结构校验")]))


def S5_03(digest: dict, live: Iterable[str]) -> GateResult:
    """digest：sections 每节写了哪些方法，text 是全文。"""
    ids, used = set(live), [i for s in digest["sections"] for i in s["ids"]]
    out = [f"写进了没有通过验证的内容 {i}" for i in sorted(set(used) - ids)] + [f"漏写了 {i}" for i in sorted(ids - set(used))]
    out += [f"缺少“{h}”一节" for h in ("容易踩的坑", "作者的局限") if f"## {h}\n" not in digest["text"] or blank(digest["text"].split(f"## {h}\n")[1].split("\n## ")[0])]
    return result("S5-03", [("digest", f) for f in out])


def S5_04(out: dict, routed: dict[str, str]) -> GateResult:
    """routed：没晋级的能力 → 文件名。总入口的路由表里要有，文件也要在。"""
    faults = []
    for name in ("single", "pack"):
        files = out[name]
        entry = next((t for p, t in files.items() if p.endswith("SKILL.md") and "references/capabilities/" in t), "")
        for k, slug in routed.items():
            path = f"references/capabilities/{slug}.md"
            if path not in entry or not any(p.endswith(path) for p in files):
                faults.append(("package", f"{k} 从总入口走不到（{name}）"))
    return result("S5-04", faults)


def S5_05(decision: dict) -> GateResult:
    ok = decision.get("decision_policy") == "single-first-v1" and decision.get("requested") == "auto" and decision.get("selected") in ("single", "pack") and decision.get("reasons")
    return result("S5-05", [] if ok else [("package", "输出形式没有按仓颉的选型规则决定，或没有写理由")])
