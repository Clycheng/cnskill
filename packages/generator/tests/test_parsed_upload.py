from cnskill_gen.models import TaskPlan
from cnskill_gen.parse import parse_bytes
from cnskill_gen.pipeline import JobInput, PipelineConfig, Upload, gather_sources
from cnskill_gen.retrieve.search import NoSearch


def test_parsed_upload_equals_reading_the_file(tmp_path):
    data = "# 复盘\n\n## 流程\n\n先回顾目标，再对比结果。\n".encode()
    path = tmp_path / "a.md"
    path.write_bytes(data)
    plan = TaskPlan.model_construct(search_queries=[])
    cfg = PipelineConfig(data_dir=tmp_path)
    run = lambda up: gather_sources(JobInput("x", uploads=[up]), plan, NoSearch(), cfg, lambda e: None)
    [a] = run(Upload(path, "复盘.md"))
    [b] = run(Upload(None, "复盘.md", document=parse_bytes(data, filename="复盘.md"), content_hash=a.content_hash, fetched_at=a.fetched_at))
    assert a == b and b.id == "S01"
