# Skill 包格式

CNskill 生成的每个 Skill 都是一个目录，结构如下。这里的 JSON Schema 是格式的唯一定义，生成器和网站都用它校验。

```
<id>/
├── SKILL.md                    # frontmatter（name、description）+ 中文正文：触发条件、适用场景、限制、步骤、能力路由
├── manifest.json               # manifest.schema.json
├── schema.json                 # io.schema.json：输入输出
├── prompt.md                   # 系统提示词与工作流提示词
├── steps.md                    # 多步执行计划
├── tools.json                  # tools.schema.json（OpenAI tools 格式，可以是空数组）
├── scripts/                    # 可选；只做静态检查，不会自动执行
├── references/capabilities/    # 能力卡（仓颉 RIA++：R/I/A1/A2/E/B 六段）
├── tests/cases.json            # tests.schema.json#/$defs/cases
├── tests/expected.json         # tests.schema.json#/$defs/expected
├── examples/input.md
├── examples/output.md
└── sources.json                # sources.schema.json
```

`SKILL.md` 的 frontmatter 和 Claude Code skill 一致，整个目录复制到 `~/.claude/skills/` 就能用。
