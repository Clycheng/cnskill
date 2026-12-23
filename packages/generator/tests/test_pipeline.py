import io
import json
import zipfile

import pytest

from cnskill_gen.export import export_claude, export_openai_tools, export_zip
from cnskill_gen.mock import MockLLM
from cnskill_gen.pipeline import JobInput, NeedsInput, PipelineConfig, SourcesUnavailable, Upload, run_pipeline
from cnskill_gen.retrieve.search import NoSearch
from cnskill_gen.validate import validate_package


def run(tmp_path, job):
    events = []
    result = run_pipeline(job, llm=MockLLM(), search=NoSearch(), cfg=PipelineConfig(data_dir=tmp_path / "data"), allocate=lambda plan: (tmp_path / "out" / plan.slug / "0.1.0", "0.1.0"), emit=events.append)
    return result, events


def test_full_pipeline_with_upload(tmp_path, sample_md):
    result, events = run(tmp_path, JobInput(requirement="帮我做一个发票核对 Skill", uploads=[Upload(sample_md, "invoice.md")]))
    pkg = result.package_dir
    assert result.report.passed, result.report.errors
    assert result.stats["cards"] >= 1
    trace = result.stats["trace"]
    assert len(trace) == result.stats["candidates"]
    assert {t["group"] for t in trace if t["group"]} == {g["id"] for g in result.stats["groups"]}
    manifest = json.loads((pkg / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["generator"]["mode"] == "mock" and manifest["validation"]["passed"]
    sources = json.loads((pkg / "sources.json").read_text(encoding="utf-8"))
    assert sources[0]["kind"] == "upload" and sources[0]["path"] == "invoice.md"
    assert "演示模式" in (pkg / "SKILL.md").read_text(encoding="utf-8")
    assert events[-1].stage == "validate" and events[-1].progress == 1.0
    card = next((pkg / "references" / "capabilities").glob("*.md")).read_text(encoding="utf-8")
    for h in ("## R", "## I", "## A1", "## A2", "## E", "## B"):
        assert h in card


def test_pipeline_without_sources_uses_model_knowledge(tmp_path):
    result, events = run(tmp_path, JobInput(requirement="生成一个本地日志诊断 Skill"))
    assert result.sources[0].kind == "model_knowledge"
    assert any("未核对外部来源" in w for w in result.report.warnings)
    assert any(e.level == "warning" for e in events)


def test_short_requirement_asks_questions(tmp_path):
    with pytest.raises(NeedsInput) as info:
        run(tmp_path, JobInput(requirement="复盘"))
    assert info.value.plan.questions
    result, _ = run(tmp_path, JobInput(requirement="复盘", answers={info.value.plan.questions[0]: "给项目经理用"}))
    assert result.report.passed


def test_validation_catches_broken_package(tmp_path, sample_md):
    result, _ = run(tmp_path, JobInput(requirement="帮我做一个发票核对 Skill", uploads=[Upload(sample_md, "invoice.md")]))
    pkg = result.package_dir
    (pkg / "scripts").mkdir()
    (pkg / "scripts" / "clean.sh").write_text("rm -rf /\n", encoding="utf-8")
    report = validate_package(pkg)
    assert not report.passed
    assert any("危险操作" in e for e in report.errors)
    assert any("run_commands" in e for e in report.errors)


def test_exports(tmp_path, sample_md):
    result, _ = run(tmp_path, JobInput(requirement="帮我做一个发票核对 Skill", uploads=[Upload(sample_md, "invoice.md")]))
    pkg, slug = result.package_dir, result.plan.slug
    names = zipfile.ZipFile(io.BytesIO(export_zip(pkg, slug))).namelist()
    assert f"{slug}/SKILL.md" in names and f"{slug}/tests/cases.json" in names
    claude = zipfile.ZipFile(io.BytesIO(export_claude(pkg, slug))).namelist()
    assert f"{slug}/SKILL.md" in claude and f"{slug}/manifest.json" not in claude
    tools = export_openai_tools(pkg)
    assert tools["tools"][0]["function"]["name"] == slug.replace("-", "_")


def test_unreadable_user_sources_stop_the_job(tmp_path):
    with pytest.raises(SourcesUnavailable):
        run(tmp_path, JobInput(requirement="帮我做一个发票核对 Skill", urls=["http://127.0.0.1/secret"]))
