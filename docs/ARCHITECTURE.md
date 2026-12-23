# CNskill 全栈版架构（第一版，已实现）

一句话：输入一个中文需求，系统找到相关资料，蒸馏成一个标准化、能校验的中文 Skill 包，可以在网页上浏览、试用、下载和导出。

## 第一版范围

**做（主链路端到端能跑通）**

1. 需求拆解：目标、输入输出、需要的知识、要不要脚本和工具；信息不够时追问。
2. 知识源：上传文件（PDF/EPUB/TXT/MD/DOCX/HTML）、粘贴网址、Web 搜索（可配置搜索服务）。按章节切分，带缓存，记录来源。
3. 蒸馏：按仓颉 RIA-TV++ 的简化版抽取方法、步骤、判断标准、反例、术语和工具需求，筛选后组装。
4. 生成：输出标准中文 Skill 包（结构见下）。
5. 校验：结构校验（JSON Schema）、脚本静态安全检查、测试用例试跑，可选 LLM 裁判打分。
6. 网页：输入需求、看生成进度、回答追问、浏览 Skill 列表和文件、在线试用、下载 zip、导出为 Claude Code skill 或 OpenAI tools。
7. 版本：同一个 Skill 重新生成会产生新版本，旧版本保留可下载。

**放到第二版**：批量生成、脚本沙盒执行、MCP 服务端和一键安装、PostgreSQL 和 Redis、用户账号。

## 目录树

```
cnskill/
├── skills/                      # 现有人工收录库，保留不动
├── scripts/  site/              # 现有静态官网，新版能部署前继续用
├── apps/
│   ├── web/                     # Next.js 15 App Router + TS + Tailwind + shadcn/ui
│   │   ├── app/
│   │   │   ├── page.tsx                 # 首页：输入需求
│   │   │   ├── jobs/[id]/page.tsx       # 生成进度（SSE）+ 追问
│   │   │   ├── skills/page.tsx          # Skill 列表
│   │   │   └── skills/[id]/page.tsx     # 详情：文件浏览、试用、版本、下载/导出
│   │   ├── components/  lib/api.ts
│   │   └── package.json
│   └── api/                     # FastAPI
│       ├── cnskill_api/
│       │   ├── main.py                  # 路由：/jobs /skills /sources /try /export
│       │   ├── db.py  models.py         # PostgreSQL，表见下
│       │   ├── worker.py                # 后台任务队列（进程内线程 + 任务表）
│       │   └── settings.py              # 环境变量配置
│       ├── tests/
│       └── pyproject.toml
├── packages/
│   ├── skill-schema/            # 唯一的格式定义：JSON Schema + 中文说明
│   │   ├── manifest.schema.json  io.schema.json  tools.schema.json
│   │   ├── tests.schema.json  sources.schema.json
│   │   └── README.md
│   └── generator/               # Python 包，流水线（每步可插拔）
│       └── cnskill_gen/
│           ├── llm.py                   # OpenAI 兼容客户端 + 离线 mock
│           ├── plan.py                  # 需求拆解与追问
│           ├── retrieve/                # upload.py url.py search.py（provider 接口）
│           ├── parse/                   # pdf epub docx html text → 章节
│           ├── cache.py                 # 按内容哈希缓存
│           ├── distill.py               # 抽取 → 筛选 → 组装
│           ├── build.py                 # 写出 Skill 包
│           ├── validate/                # schema.py scripts.py testrun.py judge.py
│           ├── export.py                # zip / Claude Code / OpenAI tools
│           └── pipeline.py              # 串起各步，产出进度事件
├── docker-compose.yml           # web + api，一条命令启动
├── .env.example
└── docs/ARCHITECTURE.md
```

## Skill 包格式

按你给的结构：`SKILL.md`、`manifest.json`、`schema.json`、`prompt.md`、`steps.md`、`tools.json`、`scripts/`、`tests/cases.json`、`tests/expected.json`、`examples/`、`sources.json`。补充两点：

- `manifest.json` 里有 `permissions`（只读、写文件、执行命令、联网、外部 API，可多选）和 `validation`（最近一次校验结果）。
- `SKILL.md` 带 `name` / `description` frontmatter，导出成 Claude Code skill 时可以直接用，和现有 `skills/` 收录库是同一种格式。

## 生成流水线

```
需求 ──plan──▶ 任务说明 ──(信息不够)──▶ 追问 ──▶ 用户回答
                  │
                  ▼
           retrieve ──▶ parse ──▶ 章节块（缓存）
                  │
                  ▼
           distill：抽取候选 → 来源与可执行性筛选 → 组装步骤/判断/反例
                  │
                  ▼
           build ──▶ Skill 包 ──▶ validate ──▶ 新版本入库
```

- 每一步是一个函数，输入输出都是有类型的对象，换实现不影响别的步骤。
- 进度事件写入任务表，网页通过 SSE 实时显示。
- 没有配置 API key 时用内置 mock 模型，整条链路照样能跑（产出明确标注为演示），方便开发和测试。

## 数据

全部存在 PostgreSQL，应用容器不保存文件。表结构由 `apps/api/cnskill_api/migrations` 的迁移脚本创建，启动时自动执行。

- `users`、`login_codes`、`sessions`：邮箱验证码登录，验证码和登录令牌只存哈希。
- `credit_entries`：次数流水，余额是各行之和；先扣次数再调用模型，失败退回，同一件事只记一次。`redeem_codes`：兑换码，只存哈希。
- `materials`：上传资料提取出的文字。音视频原文件最多暂存一天。
- `jobs`、`job_events`：需求、状态、追问和进度。
- `skills`、`skill_versions`、`version_files`、`blobs`：Skill 归生成它的账号私有，文件按内容哈希只存一份。人工收录的没有所有者，对所有人公开。

生成时在 `WORK_DIR`（容器里是内存盘）建临时目录，结果写进数据库后就清掉。生产环境的反向代理要对 `/api/materials` 关闭请求缓存，并覆盖 `X-Forwarded-For`。

不会自动备份。备份命令：`docker compose -f docker-compose.prod.yml exec -T db pg_dump -U cnskill -Fc cnskill > cnskill.dump`。

旧版（SQLite + 数据目录）的 Skill 用 `python -m cnskill_api.migrate_legacy --data-dir 旧目录 --owner 邮箱 --dry-run` 先试跑，去掉 `--dry-run` 正式迁移。

## 配置

```
LLM_BASE_URL  LLM_API_KEY  LLM_MODEL      # 任意 OpenAI 兼容服务；不填就用 mock
SEARCH_PROVIDER  SEARCH_API_KEY           # Web 搜索服务，可选
DATABASE_URL  SECRET_KEY  SMTP_*          # 数据库、登录；完整说明见 .env.example
```

## 来源与版权

- 自动检索走正规渠道：搜索 API、公开网页和文档、开源仓库、用户自己上传的文件。不接盗版电子书站点。
- 每个 Skill 都带 `sources.json`。生成内容以结构化步骤、模板和测试为主，引用原文有长度上限，由校验步骤检查。

## 安全

- 脚本静态检查：拦截 `rm -rf /`、`mkfs`、`dd of=/dev/`、`curl ... | sh`、fork 炸弹、改系统权限等明显的破坏性写法，命中就不能通过校验。
- 第一版不执行生成的脚本，只做静态检查；试用时模型只能用 Skill 声明过的工具，而且这些工具在试用时都是模拟的。

## 部署

`docker compose up` 启动 web（3000）、api（8000）和数据库。cnskill.org 现在是 GitHub Pages 静态站。新版需要服务器（Pages 跑不了后端），部署到哪台机器等第一版跑通后再定。

## 实现时的调整（2026-12-21）

- **蒸馏完全按仓颉流程走**：`packages/generator/cnskill_gen/cangjie/` 原样随附 cangjie-skill v2.5.0 的方法文档和五个抽取器提示词（MIT），各阶段调用模型时作为方法说明；“写文件、等人确认”的部分由 `prompts.py` 改成自动执行并输出 JSON。
- **引文核对是程序做的**：候选单元的引文必须逐字出现在它声称的资料块里，否则直接淘汰，不交给模型判断；能力卡 R 段只用核对过的引文。
- **没有资料时**：先让模型整理一份知识笔记作为资料，再走同样的流程；`sources.json` 标为 `model_knowledge`，校验报告提醒“未核对外部来源”。
- **前端转发**：浏览器只访问同源 `/api`，由 `apps/web/app/api/[...path]/route.ts` 在运行时转发到 `API_ORIGIN`（Next 的 rewrites 在构建时固定地址，部署时不能改，所以没用）。SSE 和文件上传都以流的形式透传。
- **版本号在计划之后分配**：slug 要等需求拆解后才知道，流水线通过 `allocate` 回调向后端申请输出目录和版本号；同一 Skill 每次重新生成递增次版本号（0.1.0 → 0.2.0）。
- **限流**：任务、上传、试用按 IP 每分钟限次，进程内实现；多副本部署时应改到网关。
