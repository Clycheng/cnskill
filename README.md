# CNskill · 需求变成中文技能

输入一个中文需求，CNskill 会自动找资料、按仓颉 RIA-TV++ 方法蒸馏，生成一个可以直接给 AI 助手使用的**中文 Skill**，并跑一遍测试告诉你它靠不靠谱。

- 官网与收录库：<https://cnskill.org>
- 开源许可：MIT（随附的 cangjie-skill 方法文档同为 MIT，见 `packages/generator/cnskill_gen/cangjie/LICENSE`）

## 它做什么

```
中文需求 ─▶ 拆解需求（信息不够会追问）
         ─▶ 获取资料：上传文件或视频音频 / 指定网址 / 没给资料就自动找书，按章节切分并缓存
         ─▶ 蒸馏：整体理解 → 五路抽取（框架、原则、案例、反例、术语）
                 → 三重验证（来源、可执行性、任务增益；引文逐字核对原文）
                 → RIA++ 能力卡（R/I/A1/A2/E/B）
         ─▶ 组装中文 Skill 包，设计触发与输出测试
         ─▶ 校验：结构与格式、脚本安全、原文复制上限、测试试跑、可选 LLM 裁判
         ─▶ 网页浏览、试用、下载（Claude Code 版 / 完整包 / OpenAI tools）、版本管理
```

生成的 Skill 包结构见 [packages/skill-schema/README.md](packages/skill-schema/README.md)。

## 快速开始

### Docker

```bash
cp .env.example .env    # 填 LLM_BASE_URL、LLM_API_KEY、LLM_MODEL
docker compose up --build
```

打开 <http://localhost:3000>。不填模型配置也能启动，此时是演示模式：整条流程能跑通，但生成的内容不可直接使用，页面上会明确标注。

### 本地开发

需要 Python 3.11+ 和 Node 22。

```bash
make setup
make dev-db       # 本机数据库，把打印出来的 DATABASE_URL 写进 .env
make dev-api      # 后端 http://localhost:8000
make dev-web      # 前端 http://localhost:3000（另开一个终端）
make check        # 全部测试、类型检查、lint、构建
```

## 配置

全部通过环境变量，见 [.env.example](.env.example)。常用的：

| 变量 | 说明 |
|---|---|
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | 任意 OpenAI 兼容服务（云端或本地，如 Ollama、vLLM）。不填就是演示模式 |
| `MAX_COST_USD` | 单个任务最多花多少美元，到了就停。用付费模型跑 `strict` 时必填。读资料前会先估价，最低估价都超过上限就不开始 |
| `LLM_PRICE_INPUT` / `LLM_PRICE_CACHED` / `LLM_PRICE_OUTPUT` | 每百万 token 的美元价格。程序只认得几个 OpenAI、DeepSeek 官方模型的价格，其他要自己填 |
| `LLM_FAST_MODEL` | 可选。选择题这类简单判断改用更便宜的模型 |
| `SAMPLE_CHARS` | 只读这么多字试跑 `strict`，结果不能当成品 |
| `ENGINE` | `classic`（默认，现有蒸馏方法）、`strict`（试用：从读书到测试、打包全部按仓颉流程逐关检查，更慢） |
| `SEARCH_PROVIDER` | `model`（默认，用大模型服务自带的联网搜索）、`none`、`tavily`（配 `SEARCH_API_KEY`）、`searxng`（配 `SEARCH_BASE_URL`） |
| `LLM_JUDGE` | 设为 1 时用 LLM 裁判给输出用例打分 |
| `RATE_LIMIT_PER_MINUTE` | 每个 IP 每分钟的任务、上传、试用次数上限，保护模型额度 |

## 仓库结构

```
apps/web/              Next.js 15 前端（App Router、TypeScript、Tailwind 4、shadcn 风格组件）
apps/api/              FastAPI 后端：登录、次数、任务队列、Skill 存储、试用、导出
packages/generator/    生成流水线（Python 包 cnskill-gen），每个阶段可替换
packages/skill-schema/ Skill 包格式的 JSON Schema，生成和校验共用
skills/                人工收录的 Skill，后端启动时自动同步进技能库
scripts/ site/         只展示收录库的静态站（可选，不需要后端）
docs/ARCHITECTURE.md   架构说明
```

## 来源与安全

- 资料只来自用户上传的文件、用户给出的网址和搜索服务返回的公开网页，不接入盗版资源站。每个 Skill 都带 `sources.json`（标题、作者、网址或文件名、用到的章节、获取时间、内容哈希）。
- 引文逐字核对，每段不超过 150 字；生成内容与资料原文连续重合超过 150 字会判为校验失败。
- 每个 Skill 都声明权限（只读、写文件、执行命令、联网、外部 API）。生成的脚本只做静态检查，拦截明显的破坏性命令，不会被自动执行；试用时工具也不会真的执行。
- 抓取网址时拒绝内网和保留地址，并限制大小和跳转次数。

## 收录库（skills/）

`skills/` 里是人工收录的 Skill，规范见 [CONTRIBUTING.md](CONTRIBUTING.md)。安装方式：

```bash
curl -L -o obviously-awesome.zip https://cnskill.org/dl/obviously-awesome.zip
unzip -o obviously-awesome.zip -d ~/.claude/skills/
```

## 致谢

蒸馏方法来自 [cangjie-skill](https://github.com/kangarooking/cangjie-skill)（MIT）。
