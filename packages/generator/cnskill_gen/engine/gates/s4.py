"""阶段 4 的关卡：题目够不够、有没有改题、有没有漏答、失败退回哪一段。"""
from __future__ import annotations

import random
import re
from typing import Iterable

from ..store import GateResult, digest
from . import blank, result

NEED = {"should": (3, 5), "not": (2, 3), "edge": (1, 3)}  # not 含 sibling
WANT = {"should": 4, "not": 2, "sibling": 1, "edge": 2, "normal": 2, "missing": 2}
SEED, HOLD = 42, 0.4
PART = {"should": "A2", "not": "A2", "sibling": "A2", "edge": "A2", "normal": "E", "missing": "B"}
OUTPUT = ("normal", "missing")


def split(key: str, cases: list[dict]) -> None:
    """每一类留出四成作验收，至少一道；只有一道时留给修改用。固定种子，同样的题分法不变。"""
    for g in WANT:
        mine = [c for c in cases if c["group"] == g]
        n = max(1, int(len(mine) * HOLD)) if len(mine) > 1 else 0
        held = {c["id"] for c in random.Random(f"{SEED}:{key}:{g}").sample(mine, n)}
        for c in mine:
            c["split"] = "hold" if c["id"] in held else "train"


def S4_01(suites: dict[str, dict]) -> GateResult:
    out = []
    for k, s in suites.items():
        n = {g: sum(c["group"] == g and not c.get("regression") for c in s["cases"]) for g in WANT}
        n["not"] += n["sibling"]
        out += [(k, f"{g} 题有 {n[g]} 道，要 {lo}–{hi} 道") for g, (lo, hi) in NEED.items() if not lo <= n[g] <= hi]
    return result("S4-01", out)


def S4_02(suites: dict[str, dict], known: Iterable[str]) -> GateResult:
    ids = set(known)
    return result("S4-02", [(k, "缺一道该由同书另一个能力处理的题") for k, s in suites.items() if len(ids) > 1 and not any(c["group"] == "sibling" and c["target"] in ids - {k} for c in s["cases"])])


def S4_03(suites: dict[str, dict], runs: dict[str, dict] | None = None) -> GateResult:
    out = [(k, f"缺{'正常' if g == 'normal' else '边界或缺信息'}任务题") for k, s in suites.items() for g in OUTPUT if not any(c["group"] == g for c in s["cases"])]
    for k, r in (runs or {}).items():
        out += [(k, f"{x['id']} 没有真的做出结果，却算通过") for x in r["results"] if x["passed"] and blank(x["attempt"])]
    return result("S4-03", out)


def S4_04(suites: dict[str, dict], runs: dict[str, dict] | None = None) -> GateResult:
    """题目在运行前锁定；每次改题都要有理由，并重新运行。"""
    out = []
    for k, s in suites.items():
        if digest(s["cases"]) != s["locked"]:
            out.append((k, "题目在锁定之后被改过"))
        out += [(k, f"改了 {c['id']} 却没写理由") for c in s["changes"] if blank(c["reason"])]
    out += [(k, "运行用的不是现在这一版题目") for k, r in (runs or {}).items() if k in suites and r["suite"] != suites[k]["locked"]]
    return result("S4-04", out)


def _faulty(x: dict) -> bool:
    return bool(x.get("fault"))


def S4_05(runs: dict[str, dict]) -> GateResult:
    """不该用却用了，一道都不行。"""
    return result("S4-05", [(k, _back(x), _target(k, x)) for k, r in runs.items() for x in r["results"] if x["group"] in ("not", "sibling") and not x["passed"]])


def S4_09(runs: dict[str, dict]) -> GateResult:
    """没过的按题型退回对应的段落：该用没用改 A2，做错改 E，越界或乱答改 B。"""
    return result("S4-09", [(k, _back(x), _target(k, x)) for k, r in runs.items() for x in r["results"] if x["group"] not in ("not", "sibling") and not x["passed"]])


def _back(x: dict) -> str:
    if _faulty(x):
        return f"题目有误 {x['id']}：{x['fault']}"
    if x["split"] == "hold":
        return f"验收题 {x['id']} 没过：{x['why']}"
    return f"【{PART[x['group']]}】用户说：“{x['prompt']}”。{x['why']}"


def _target(k: str, x: dict) -> tuple[str, str]:
    return ("s4_suite", k) if _faulty(x) or x["split"] == "hold" else ("s2_cards", k)


def tally(suites: dict[str, dict], results: list[dict]) -> dict:
    """每道题都在分母里，没有回答的按没过算。"""
    done = {(r["key"], r["id"]): r for r in results}
    planned = [(k, c["id"]) for k, s in suites.items() for c in s["cases"]]
    return {"planned": len(planned), "completed": sum(x in done and not done[x].get("missing") for x in planned), "passed": sum(x in done and done[x]["passed"] for x in planned)}


def S4_06(report: dict, suites: dict[str, dict], results: list[dict]) -> GateResult:
    real = tally(suites, results)
    out = [f"{name}应为 {real[f]}，写成了 {report[f]}" for f, name in (("planned", "计划数"), ("completed", "完成数"), ("passed", "通过数")) if report[f] != real[f]]
    out += [f"{r['key']} 的 {r['id']} 算错了关键数值，不能算过" for r in results if r["passed"] and r.get("wrong_number")]
    return result("S4-06", [("report", x) for x in out])


def S4_07(suites: dict[str, dict], seen: dict[str, list[str]]) -> GateResult:
    """改卡片时看到过的题，不能再当验收题。seen 是每张卡收到过的修改意见。"""
    return result("S4-07", [(k, f"验收题 {c['id']} 已经在修改时出现过") for k, s in suites.items() for c in s["cases"] if c["split"] == "hold" and any(c["prompt"] in f for f in seen.get(k, []))])


def S4_08(compared: dict[str, dict], claim: str = "") -> GateResult:
    """正反顺序各判一次；没有占优就不能写提升。"""
    out = [(k, f"{x['id']} 没有按正反顺序各比一次") for k, c in compared.items() for x in c["items"] if len(x["votes"]) != 2 or blank(x["plain"])]
    rows = [x["outcome"] for c in compared.values() for x in c["items"]]
    if re.search("提升|更好|优于", claim) and rows.count("better") <= rows.count("worse"):
        out.append(("report", "数据没有显示更好，不能宣称提升"))
    return result("S4-08", out)


def S4_10(entry: dict) -> GateResult:
    """总入口实测：该用时选中，不该用时不选。"""
    return result("S4-10", [("entry", f"【说明】用户说：“{x['prompt']}”，{'应该' if x['expect'] else '不应该'}用却{'没用' if x['expect'] else '用了'}", ("s3_entry", "entry")) for x in entry["results"] if not x["passed"]])
