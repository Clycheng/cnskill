"""阶段 5：写精华长文，用仓颉自带的脚本把能力包编译成成品。编译不调用模型，同样的输入得到同样的文件。"""
from __future__ import annotations

import importlib
import json
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

import jsonschema
import yaml
from pydantic import BaseModel
from referencing import Registry, Resource

from .. import __version__
from ..engine.gates import result, s5
from ..engine.roles import JudgeCase, author, judge
from ..engine.runner import Context, Job
from ..engine.store import digest
from ..validate.copyright import cut_copies
from .base import CANGJIE, STYLE, MethodStage, corpus, data, source_of
from .render import render_card
from .s0_overview import Problems
from .s4_tests import RUNS, live, suites
from .s4_tests import MADE as BEFORE

NEEDS = (*BEFORE, "s4_suite", *RUNS, "s4_entry", "s4_compare", "s4_settle")
WEIGHT = ("low", "medium", "high", "critical")


class Section(BaseModel):
    n: int
    ids: list[str]


class Outline(BaseModel):
    sections: list[Section]


class Prose(BaseModel):
    text: str


OUTLINE = f"""把每个方法放进最合适的一条主要论点下面。{STYLE}
每个方法恰好放一处，不能漏。输出 JSON：{{"sections":[{{"n":1,"ids":["U01"]}}]}}"""

PROSE = f"""把这张能力卡写成给普通读者看的一小节，250–450 字。{STYLE}
顺序：它解决什么问题；核心道理和做法；一个例子（卡片注明是虚构演练的，要说明是虚构的）；什么时候会失效。
写成连贯的段落，不用小标题和列表。只写卡片里有的内容，不加新的事实、数字和评价。输出 JSON：{{"text":""}}"""

FACTS = f"""你是独立审核员。依据是能力卡，待评内容是根据它写的一小节文章。只找卡片里没有的事实、数字、步骤或结论，换说法不算。{STYLE}
没有就返回空列表。输出 JSON：{{"problems":[""]}}"""


@lru_cache(maxsize=1)
def tools():
    """仓颉原脚本，原样使用。"""
    path = str(CANGJIE / "scripts")
    sys.path.insert(0, path)
    try:
        return {n: importlib.import_module(n) for n in ("compile_single", "compile_pack", "select_output_strategy")}
    finally:
        sys.path.remove(path)


@lru_cache(maxsize=1)
def _validator():
    load = lambda n: json.loads((CANGJIE / "schemas" / n).read_text(encoding="utf-8"))  # noqa: E731
    cap, bundle = load("capability.schema.json"), load("capability-bundle.schema.json")
    return jsonschema.Draft202012Validator(bundle, registry=Registry().with_resource(cap["$id"], Resource.from_contents(cap)))


def make_bundle(ctx: Context) -> dict:
    """能力包：唯一的编译来源。字段全部由前面过关的产物换算。"""
    now, entry = live(ctx), ctx.require("s3_entry")["entry"].data
    homes = ctx.require("s16_promote")["destinations"].data["destinations"]
    answers = data(ctx.require("s16_answers"))
    tasks = {t["id"]: t for t in ctx.require("s0_tasks")["tasks"].data["tasks"]}
    units = {u["id"]: u for u in ctx.require("s15_merge")["merge"].data["units"]}
    slug, name = ctx.config["slug"], ctx.config["name"]
    principles = [p["text"] for p in entry["principles"] if set(p["from"]) <= set(now)]  # 提到已移出能力的原则不能留
    spare = [c["one_liner"] for c in now.values()] + [x["action"] for c in now.values() for x in c["steps"]] + [x for c in now.values() for x in c["i"]]
    principles += [x for x in dict.fromkeys(spare) if x not in principles][: max(0, 3 - len(principles))]  # 有能力被移出时，用剩下卡片里的话补足
    caps = []
    for k, c in now.items():
        mine = sorted((tasks[t] for t in units[k]["task_ids"]), key=lambda t: -WEIGHT.index(t["importance"]))
        caps.append({
            "capability_id": f"cap.{slug}.{c['slug']}", "revision": 1, "status": "active", "slug": c["slug"], "title": c["title"],
            "importance": mine[0]["importance"] if mine else "medium",
            "importance_rationale": f"对应任务：{'、'.join(t['task'] for t in mine)}。{mine[0]['rationale']}" if mine else "不在任务清单里，但和资料主题有关，并通过了三重验证。",
            "one_liner": c["one_liner"], "intents": c["intents"], "keywords": [*c["keywords_zh"], *c["keywords_en"]], "also_read": c["also_read"], "card": f"cards/{c['slug']}.md",
            "frontmatter": {"description": c["description"], "tags": c["keywords_zh"][:5]},
            "source_evidence": [{"source_id": source_of(q["chunk_id"]), "location": q["source"], "chunk_ids": [q["chunk_id"]]} for q in c["r"]],
            "promotion": {"destination": homes[k]["destination"], "gate": {"independent_intent": answers[k]["intent"]["passed"], "independent_contract": answers[k]["contract"]["passed"], "independent_run": answers[k]["standalone"]["passed"], "independent_reuse": answers[k]["reuse"]["passed"], "independent_eval": answers[k]["testable"]["passed"]}, "notes": homes[k]["reason"]},
        })
    return {
        "schema_version": 1, "bundle_id": f"bundle.{slug}", "book": {"title": name, "source_pack": slug},
        "entry": {"name": slug, "description": entry["description"], "core_principles": principles[:7], "out_of_scope": entry["out_of_scope"], "stop_conditions": entry["stop_conditions"]},
        "router_entry": {"name": f"{slug}-guide" if slug in {c["slug"] for c in now.values()} else slug, "description": entry["description"]},
        "promotion_budget": 8, "capabilities": caps,
    }


def compile_package(bundle: dict, cards: dict[str, str], book: dict[str, str]) -> dict:
    """能力包 → 选型 → 两种成品 → 结构校验。用临时目录，出错也会删掉。"""
    errors = [f"{'/'.join(map(str, e.path))}：{e.message[:120]}" for e in _validator().iter_errors(bundle)]
    if errors:
        return {"decision": {}, "single": {}, "pack": {}, "errors": errors, "checked": False, "bundle_hash": digest(bundle), "single_from": "", "pack_from": ""}
    t = tools()
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = root / "bundle"
        t["compile_single"].write_tree({"verified.yaml": yaml.safe_dump(bundle, allow_unicode=True, sort_keys=False, width=1000), **{f"cards/{k}.md": v for k, v in cards.items()}, **{f"book/{k}": v for k, v in book.items()}}, src)
        used = lambda: digest(yaml.safe_load((src / "verified.yaml").read_text(encoding="utf-8")))  # noqa: E731
        decision = t["select_output_strategy"].decide(src, "auto", None)
        single, a = t["compile_single"].build_tree(src, "single"), used()
        try:
            pack, b = t["compile_pack"].compile_pack_tree(src), used()
        except SystemExit as exc:  # 仓颉脚本用退出表示不合格
            pack, b, errors = {}, a, [str(exc)]
        t["compile_single"].write_tree(single, root / "out" / bundle["entry"]["name"])
        t["compile_single"].write_tree(pack, root / "pack")
        for folder in ("out", "pack"):
            run = subprocess.run([sys.executable, "-B", str(CANGJIE / "scripts/validate_skill_pack.py"), str(root / folder)], capture_output=True, text=True, timeout=120)
            errors += [x.replace(str(root), "")[:300] for x in run.stdout.splitlines() if x.startswith("ERROR")] or ([] if run.returncode == 0 else [run.stderr[-300:] or "校验没有完成"])
    return {"decision": decision, "single": single, "pack": pack, "errors": errors, "checked": True, "bundle_hash": digest(bundle), "single_from": a, "pack_from": b}


class DigestStage(MethodStage):
    """精华长文的每一小节：写完由裁判对照卡片；改一次还有多余内容，就直接用卡片里的解释。"""

    name, needs = "s5_prose", NEEDS

    def jobs(self, ctx):
        return [Job(key=k, inputs={"card": render_card(c)}) for k, c in live(ctx).items()]

    def work(self, ctx, job, feedback):
        notes: list[str] = list(feedback)
        for _ in range(2):
            text = author(ctx.llm, "s5_prose", PROSE, Prose, source=job.inputs["card"], feedback=notes).text.strip()
            found = judge(ctx.judge_llm or ctx.llm, "s5_facts", FACTS, JudgeCase(question="有没有卡片以外的内容？", material=job.inputs["card"], work=text), Problems).problems
            if not found:
                return {"text": cut_copies(text, corpus(ctx).shingles), "fallback": False}
            notes = [f"卡片里没有：{x}" for x in found]
        return {"text": "".join(live(ctx)[job.key]["i"]), "fallback": True}

    def gate(self, ctx, artifacts):
        return [result("S5-03", [(k, "小节是空的") for k, a in artifacts.items() if not a.data["text"].strip()])]


class DigestAssemble(MethodStage):
    name, needs, max_redo = "s5_digest", (*NEEDS, "s5_prose"), 1

    def jobs(self, ctx):
        b = {k: {"id": k, "title": c["title"], "one_liner": c["one_liner"]} for k, c in live(ctx).items()}
        return [Job(key="digest", inputs={"points": [p["point"] for p in ctx.require("s0_read")["structure"].data["skeleton"]], "methods": list(b.values()), "prose": digest(data(ctx.require("s5_prose")))})]

    def work(self, ctx, job, feedback):
        now, prose, read = live(ctx), data(ctx.require("s5_prose")), ctx.require("s0_read")
        points = job.inputs["points"]
        got = author(ctx.llm, "s5_outline", OUTLINE, Outline, facts={"points": [f"{n}. {p}" for n, p in enumerate(points, 1)], "methods": job.inputs["methods"]}, feedback=feedback).sections
        home: dict[str, int] = {}
        for s in got:
            for i in s.ids:
                if i in now and 1 <= s.n <= len(points):
                    home.setdefault(i, s.n)
        for i in now:  # 漏放的归到最后一条，不能丢
            home.setdefault(i, len(points))
        sections = [{"title": p, "ids": [i for i in now if home[i] == n]} for n, p in enumerate(points, 1)]
        s, crit = read["structure"].data, read["critique"].data
        blocks = [f"# {ctx.config['name']}：精华长文\n\n{s['thesis']}\n\n要解决的问题：{s['problem']}\n\n只写通过验证和测试的方法。由程序全自动生成，没有经过人工确认。"]
        for x in sections:
            if x["ids"]:
                blocks.append(f"## {x['title']}\n\n" + "\n\n".join(f"### {now[i]['title']}\n\n{prose[i]['text']}\n\n[照着做：{now[i]['title']}](references/capabilities/{now[i]['slug']}.md)" for i in x["ids"]))
        traps = list(dict.fromkeys(b["text"] for c in now.values() for b in c["boundaries"] if b["kind"] == "warning"))
        traps = traps or list(dict.fromkeys(f"{c['title']}：{b['text']}" for c in now.values() for b in c["boundaries"] if b["kind"] == "not_for"))
        blocks.append("## 容易踩的坑\n\n" + "\n".join(f"- {t}" for t in traps))
        blocks.append("## 作者的局限\n\n" + "\n".join(f"- {'' if v['status'] == 'found' else '待核查：'}{v['text']}" for v in crit.values()))
        return {"sections": sections, "text": "\n\n".join(blocks) + "\n"}

    def gate(self, ctx, artifacts):
        return [s5.S5_03(artifacts["digest"].data, live(ctx))]


class CompileStage(MethodStage):
    name, needs, max_redo = "s5_compile", (*NEEDS, "s5_prose", "s5_digest"), 0

    def jobs(self, ctx):
        return [Job(key="package", inputs={"bundle": make_bundle(ctx), "cards": {c["slug"]: render_card(c) for c in live(ctx).values()}, "book": ctx.require("s3_book")["book"].data["files"], "digest": ctx.require("s5_digest")["digest"].data["text"]})]

    def work(self, ctx, job, feedback):
        x = job.inputs
        out = compile_package(x["bundle"], x["cards"], {p.split("/")[1]: t for p, t in x["book"].items()})
        return {**out, "bundle": x["bundle"], "digest": x["digest"]}

    def gate(self, ctx, artifacts):
        d, now = artifacts["package"].data, live(ctx)
        homes = ctx.require("s16_promote")["destinations"].data["destinations"]
        return [s5.S5_02(d), s5.S5_01(d), s5.S5_04(d, {k: c["slug"] for k, c in now.items() if homes[k]["destination"] == "router"}), s5.S5_05(d["decision"])]


def site_files(ctx: Context) -> dict[str, str]:
    """成品文件：仓颉编译结果原样保留，再加上网站需要的清单、测试和示例。"""
    d, cfg, now = ctx.require("s5_compile")["package"].data, ctx.config, live(ctx)
    show = lambda x: json.dumps(x, ensure_ascii=False, indent=2) + "\n"  # noqa: E731
    entry, files = d["bundle"]["entry"], {**d["single"], "DIGEST.md": d["digest"]}
    cases, expected, n = [], {}, 0
    for k, s in sorted(suites(ctx).items()):
        for c in s["cases"]:
            if c["group"] == "edge" or c["group"] == "sibling":  # 只测“选哪张卡”的题，对整个 Skill 没有意义
                continue
            n += 1
            i, kind = f"t{n:03d}", {"should": "should_trigger", "not": "should_not_trigger"}.get(c["group"], "output")
            cases.append({"id": i, "name": f"{now[k]['title'][:30]}：{ {'should': '该用', 'not': '不该用', 'normal': '正常任务', 'missing': '缺信息或越界'}[c['group']] }", "kind": kind, "input": c["prompt"]})
            expected[i] = ({"trigger": kind == "should_trigger"} if kind != "output" else {"rubric": "；".join(c["checks"])}) | ({"must_include": [f"{x:g}" for x in c["numbers"]]} if c["numbers"] else {}) | ({"holdout": True} if c["split"] == "hold" else {})
    done = [r for s in RUNS if s.endswith("output") for _, a in sorted(ctx.require(s).items()) for r in a.data["results"] if r["passed"] and r["group"] == "normal"]
    example = done[-1] if done else {"prompt": "（无示例）", "attempt": "（无示例）"}
    steps = ["读 SKILL.md 的路由表，按用户意图找到对应的能力卡；最多读两张。", "照卡片核对需要的信息。缺必需信息就先问，不猜。", "按卡片的步骤做，每一步都对照完成标准。", "按卡片写的格式交付，并说明用到的假设和不适用的地方。"]
    texts = lambda desc: {"type": "object", "properties": {"text": {"type": "string", "description": desc}}, "required": ["text"]}  # noqa: E731
    plan = cfg["plan"]
    files |= {
        "manifest.json": show({"id": entry["name"], "version": cfg["version"], "name_zh": cfg["name"][:40], "description_zh": entry["description"][:600], "tags": list(dict.fromkeys(t for c in now.values() for t in c["keywords_zh"]))[:12], "author": "CNskill 自动生成", "permissions": ["read_only"], "model_requirements": {"min_context_tokens": 16000, "needs_tool_calling": False, "notes": "支持中文的通用大模型即可"}, "generator": {"name": "cnskill-gen", "version": __version__, "mode": cfg["mode"], "model": cfg["model"]}, "capabilities": [{"slug": c["slug"], "title": c["title"]} for c in now.values()], "created_at": cfg["created_at"]}),
        "schema.json": show({"input": texts(f"用户的任务和材料，用来：{plan['goal']}"), "output": texts("按能力卡完成的交付物，或需要用户补充的问题")}),
        "prompt.md": f"# 系统提示词\n\n你是“{cfg['name']}”助手。先看路由表选能力卡，再照卡片做；没有合适的能力就直说，不硬套。\n",
        "steps.md": f"# {cfg['name']} · 执行计划\n\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(steps, 1)) + "\n",
        "tools.json": "[]\n",
        "tests/cases.json": show(cases),
        "tests/expected.json": show(expected),
        "tests/suite.json": show({k: {f: s[f] for f in ("locked", "cases", "changes")} for k, s in sorted(suites(ctx).items())}),
        "examples/input.md": example["prompt"] + "\n",
        "examples/output.md": example["attempt"] + "\n",
        "sources.json": show(cfg["sources"]),
        "capabilities.yaml": yaml.safe_dump(d["bundle"], allow_unicode=True, sort_keys=False, width=1000),
    }
    return files


STAGES = (DigestStage(), DigestAssemble(), CompileStage())
