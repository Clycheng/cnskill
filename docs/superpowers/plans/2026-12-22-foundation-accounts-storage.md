# 第一步：账号与数据库存储 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用户用邮箱登录后生成的 Skill、资料和记录都归自己私有，全部存进 PostgreSQL，网页下载由浏览器打包，应用容器不写文件。

**Architecture:** 生成器改为处理内存中的 `Package`；API 用 SQLAlchemy + Alembic 连接 CNskill 专用的 PostgreSQL，文件按内容哈希存成 blob；所有读取都经过 `access.py` 的归属检查。前端用同源 Cookie 登录，拿到文件列表后用 fflate 打包。

**Tech Stack:** Python 3.11+（镜像 3.12）、FastAPI、SQLAlchemy 2、psycopg 3、Alembic、PostgreSQL 17、Next.js 15、React 19、fflate、vitest、Docker Compose。

**Spec:** [2026-12-22-accounts-library-storage-design.md](../specs/2026-12-22-accounts-library-storage-design.md)，本计划只覆盖第 13 节的第 1 步。

## Global Constraints

- PostgreSQL 是唯一的持久存储，单独一个实例，不对外开放端口；不再支持以 SQLite 运行。
- 应用容器文件系统只读，`/tmp` 用内存盘；上传、生成、打包都不落盘。
- 新内容一律私有；这一步没有公开开关，技能库只有人工收录的内容。
- 访问不属于自己的私有内容一律 404，不透露是否存在。
- 验证码 6 位、10 分钟有效、最多试 5 次、同一邮箱 60 秒一次，库里只存哈希；无论邮箱是否注册，提示一致。
- 登录 Cookie：HttpOnly、Secure（生产）、SameSite=Lax、30 天，库里只存哈希。
- 每人每天生成 10 次、试用 30 次；全站每天生成 50 次；按北京时间零点重置；系统或模型错误导致失败的退回。
- 每人存储 200MB；上传单文件上限 25MB；网页缓存 7 天。
- 上传资料只存提取出的文字，不存原文件。
- 所有错误为 `{"detail": "中文说明"}`；页面文案用中文。
- 文档、代码和提交里不出现模型地址、密钥、服务器地址、本机路径和个人邮箱；测试邮箱用 `@example.com`。
- 提交只在本地分支 `accounts-storage`；推送、部署都要负责人明确同意。

## Review Focus

1. 任务运行时用户注销账号：任务安静结束，不报错刷屏，也不把已删除的内容写回来（Task 6）。
2. 连点两次“生成”或多个标签页同时提交：次数不会超过上限（Task 5）。
3. 生成到一半服务重启：任务重跑，不多出一个同名 Skill，不重复扣次数（Task 6）。
4. 上传扫描版 PDF，提取不出文字：当场提示“没有提取到文字”，而不是生成到一半才失败（Task 6）。
5. 填好需求和文件后登录已过期：原地重新登录，填的内容和选的文件都还在（Task 9）。

## File Structure

| 文件 | 职责 |
|---|---|
| `packages/generator/cnskill_gen/package.py`（新） | 内存文件包 `Package` |
| `packages/generator/cnskill_gen/{build,export,pipeline,cache}.py`、`validate/*.py` | 从目录改为 `Package` |
| `apps/api/cnskill_api/db.py` | 只放表定义和会话工厂 |
| `apps/api/alembic.ini`、`apps/api/cnskill_api/migrations/` | 数据库迁移 |
| `apps/api/cnskill_api/storage.py`（新） | 版本和 blob 的读写、清理、用量 |
| `apps/api/cnskill_api/{auth,mailer}.py`（新） | 验证码、会话、来源检查；发信 |
| `apps/api/cnskill_api/access.py`（新） | 唯一的归属和可见性判断 |
| `apps/api/cnskill_api/quota.py`（新） | 每日次数 |
| `apps/api/cnskill_api/fetch_cache.py`、`cleanup.py`（新） | 数据库网页缓存；过期数据清理 |
| `apps/api/cnskill_api/routes/{account,jobs,skills,public}.py`（新） | 从 `main.py` 拆出的接口 |
| `apps/api/cnskill_api/migrate_legacy.py`（新） | 旧 SQLite 和磁盘文件迁入 |
| `apps/web/lib/{server-api,package}.ts`（新） | 服务端带 Cookie 请求；浏览器打包 |
| `apps/web/components/{login-form,download-buttons,account-menu}.tsx`（新） | 登录、下载、账号入口 |
| `apps/web/app/{login,my,records,settings,u}/…`（新） | 新页面；沿用现有样式，等界面方向选定再换 |

---

### Task 1: 建分支并固定基线

工作区里有已验证但未提交的“收录 Obviously Awesome + 修复下载链接”，先单独成为一次提交，后面的改动才分得清。

**Files:** 现有未提交文件；`docs/superpowers/**`

- [ ] **Step 1:** `git switch -c accounts-storage`
- [ ] **Step 2:** `make test && .venv/bin/python scripts/check.py`，预期生成器 26 passed、API 8 passed、检查通过
- [ ] **Step 3:** 提交导入修复（不含 `docs/superpowers`）：`feat: 收录人工 Skill 并修复固定下载地址`
- [ ] **Step 4:** 提交设计和计划：`docs: 账号与存储的设计和第一步计划`。提交前扫描暂存内容，确认没有 Global Constraints 里禁止的信息

---

### Task 2: 生成器改用内存文件包

**Files:**
- Create: `packages/generator/cnskill_gen/package.py`、`packages/generator/tests/test_package.py`
- Modify: `build.py`、`export.py`、`pipeline.py`、`cache.py`、`mock.py`、`parse/epub.py`、`parse/docx.py`、`validate/{__init__,structure,safety,copyright,testrun}.py`、`retrieve/url.py`、现有测试
- Delete: `retrieve/upload.py`

**Interfaces（Produces）:**

```python
class PackageError(ValueError): ...

class Package:
    def __init__(self, files: dict[str, bytes] | None = None): ...
    files: dict[str, bytes]
    def write(self, path: str, data: str | bytes) -> None   # 路径非法时抛 PackageError
    def has(self, path: str) -> bool
    def text(self, path: str) -> str                         # UTF-8，errors="replace"
    def names(self, prefix: str = "", suffix: str = "") -> list[str]   # 已排序
    def content_hash(self) -> str
    @classmethod
    def from_dir(cls, root: Path, ignore: set[str] = frozenset()) -> "Package"
    def to_dir(self, root: Path) -> None                     # 只给本地命令行和调试用

class FetchCache(Protocol):
    def get(self, url: str) -> tuple[bytes, dict] | None: ...
    def put(self, url: str, data: bytes, meta: dict) -> None: ...

@dataclass
class Material:
    filename: str; document: Document; content_hash: str; fetched_at: str
```

- `build_package(*, plan, spec, cards, tests, sources, version, mode, model) -> Package`
- `validate_package(pkg: Package, …)`、`check_*`、`run_tests`、`try_run`、`run_skill` 的首个参数都是 `Package`
- `export_zip(pkg, name) -> bytes`；`export_claude(pkg, name, generated: bool = True) -> bytes`（`generated=False` 时原样打包）；`export_openai_tools(pkg) -> dict`
- `JobInput.uploads: list[Material]`；`PipelineConfig` 去掉 `data_dir`，增加 `cache: FetchCache | None = None`
- `run_pipeline(…, allocate: Callable[[TaskPlan], str], …) -> JobResult`：`allocate` 返回版本号，可以改 `plan.slug`；`JobResult.package: Package` 取代 `package_dir`

路径规则：相对 POSIX 路径；拒绝空路径、`..`、`.`、开头的 `/`、反斜杠、NUL、盘符。内容哈希：按路径的 UTF-8 字节排序，依次写入 `路径 + "\0" + 文件 sha256 十六进制 + "\n"`，对整体取 sha256。这个算法以后网页和命令行共用。

- [ ] **Step 1: 写失败的测试**

```python
@pytest.mark.parametrize("bad", ["", "../a", "a/../b", "/a", "a\\b", "C:/a", "./a", "a\0b"])
def test_rejects_unsafe_paths(bad):
    with pytest.raises(PackageError):
        Package().write(bad, "x")

def test_content_hash_is_stable_and_specified():
    a = Package({"b.md": b"2", "a.md": b"1"})
    line = lambda p, d: f"{p}\0{hashlib.sha256(d).hexdigest()}\n".encode()
    assert a.content_hash() == hashlib.sha256(line("a.md", b"1") + line("b.md", b"2")).hexdigest()
    assert a.content_hash() == Package({"a.md": b"1", "b.md": b"2"}).content_hash()

def test_binary_survives_dir_and_zip(tmp_path):
    data = bytes(range(256))
    Package({"SKILL.md": b"x", "assets/a.png": data}).to_dir(tmp_path)
    pkg = Package.from_dir(tmp_path)
    z = zipfile.ZipFile(io.BytesIO(export_claude(pkg, "s", generated=False)))
    assert z.read("s/assets/a.png") == data

def test_epub_bomb_is_rejected():
    with pytest.raises(ParseError, match="解压后"):
        parse_bytes(epub_with_chapter_of(101 * 1024 * 1024), filename="a.epub")
```

  现有 `test_pipeline.py`、`test_validate.py`、`test_testrun.py` 改用新签名，断言保持不变。`test_pipeline.py` 增加 `test_pipeline_writes_no_files`：切换到空的 `tmp_path` 后跑完整流程，`list(tmp_path.rglob("*")) == []`。

- [ ] **Step 2:** `cd packages/generator && ../../.venv/bin/pytest -q`，预期因缺少 `cnskill_gen.package` 失败
- [ ] **Step 3:** 实现 `package.py`；EPUB 和 DOCX 解析前按 zip 目录累加解压大小，超过 100MB 抛 `ParseError("解压后超过 100MB")`
- [ ] **Step 4:** 按上面的签名改完其余文件；`grep -rn "Path" cnskill_gen` 只剩 `package.py`、schema 目录和自带提示词的读取
- [ ] **Step 5:** 重跑测试，预期全部通过
- [ ] **Step 6:** 提交 `refactor(generator): 用内存文件包代替目录`

---

### Task 3: PostgreSQL 表结构、迁移和版本存储

**Files:**
- Create: `apps/api/alembic.ini`、`apps/api/cnskill_api/migrations/{env.py,versions/0001_foundation.py}`、`apps/api/cnskill_api/storage.py`、`apps/api/tests/conftest.py`、`apps/api/tests/test_storage.py`
- Modify: `apps/api/cnskill_api/{db,settings}.py`、`apps/api/pyproject.toml`、`Makefile`、`.github/workflows/app.yml`

**Interfaces:**
- Consumes: `Package`
- Produces:

```python
def make_session_factory(url: str) -> sessionmaker          # 不建表
def upgrade(url: str) -> None                               # alembic upgrade head
def save_version(s, skill: Skill, pkg: Package, *, version: str, mode: str, passed: bool,
                 report: dict, meta: dict, job_id: str | None) -> SkillVersion
def load_package(s, version_id: int) -> Package
def list_files(s, version_id: int) -> list[dict]            # {"path", "size"}
def gc_blobs(s) -> int
def storage_used(s, user_id: str) -> int
```

表（除注明外，`id` 为 `String(32)`，时间带时区，JSON 用 JSONB）：

| 表 | 列 |
|---|---|
| users | id, email（唯一，可空，小写）, handle（唯一，可空）, is_system, disabled_at, quota_overrides, created_at |
| login_codes | id, email, code_hash, expires_at, attempts, used_at, created_at |
| sessions | token_hash（主键）, user_id, user_agent, created_at, expires_at |
| skills | id, owner_id, name, origin（generated/imported/copied/curated）, origin_info, title_zh, description_zh, tags, latest_version_id（可空）, published_version_id（可空）, created_at, updated_at；唯一 (owner_id, name) |
| skill_versions | id 自增, skill_id, version, parent_version_id, content_hash, mode, passed, report, meta, job_id, created_at；唯一 (skill_id, version) |
| version_files | version_id, path, blob_hash；主键 (version_id, path) |
| blobs | hash（主键）, size, data BYTEA |
| materials | id, owner_id, filename, content_hash, document, text_size, created_at |
| jobs | 现有列，去掉 events、target_slug、result_slug、result_version；加 owner_id, skill_id（可空）, reserved（是否为本任务新占的名称）, material_ids, result_version_id |
| job_events | job_id, seq, data；主键 (job_id, seq) |
| sources | 现有列 |
| fetch_cache | url_hash（主键）, data, meta, expires_at；不存网址明文 |
| usage_events | id 自增, user_id, kind, ref, created_at, refunded_at；唯一 (kind, ref) |

属于用户的行在删除用户时级联删除；`version_files.blob_hash` 为 RESTRICT。`latest_version_id` 为空的 Skill 是生成中占用的名称，任何列表都不显示。

`save_version` 和 `gc_blobs` 用同一个 `pg_advisory_xact_lock`，避免清理时删掉刚被引用的内容。

测试库：`make test-db` 启动 `postgres:17-alpine`，只监听 `127.0.0.1:55432`，数据放内存盘；`TEST_DATABASE_URL` 默认指向它。`conftest.py` 提供会话级 `database_url`（执行一次 `upgrade`）和每个测试前清空所有表的 `sessions`。CI 用同版本的 service 容器。

- [ ] **Step 1: 写失败的测试**

```python
def test_roundtrip_is_byte_exact(sessions, skill):
    pkg = Package({"SKILL.md": "中文\r\n".encode(), "a/b.png": bytes(range(256)), "empty.txt": b""})
    v = save(sessions, skill, pkg, "0.1.0")
    assert load(sessions, v).files == pkg.files and v.content_hash == pkg.content_hash()

def test_same_content_is_stored_once_and_collected(sessions, two_skills):
    # 两个 Skill 存同一个文件：blobs 只有 1 行；删一个后 gc 返回 0；都删后 gc 返回 1

def test_second_version_links_parent(sessions, skill):
    # 0.2.0.parent_version_id == 0.1.0.id，skill.latest_version_id == 0.2.0.id

def test_storage_used_counts_versions_and_materials(sessions, user):
    # 版本文件 100 字节 + 资料文字 50 字节 → 150；其他用户为 0

def test_migration_matches_models(database_url):
    # alembic.autogenerate.compare_metadata(...) == []
```

- [ ] **Step 2:** `make test-db && cd apps/api && ../../.venv/bin/pytest tests/test_storage.py -q`，预期失败
- [ ] **Step 3:** 实现；依赖增加 `psycopg[binary]>=3.2`、`alembic>=1.13`，migrations 打进安装包
- [ ] **Step 4:** 重跑，预期通过
- [ ] **Step 5:** 提交 `feat(api): PostgreSQL 表结构和版本存储`

---

### Task 4: 邮箱验证码登录

**Files:**
- Create: `apps/api/cnskill_api/{auth,mailer}.py`、`routes/{__init__,account}.py`、`apps/api/tests/test_auth.py`
- Modify: `settings.py`、`main.py`

**Interfaces:**
- Consumes: Task 3 的表和会话工厂
- Produces:

```python
class Mailer(Protocol):
    def send_code(self, email: str, code: str) -> None: ...
class SmtpMailer; class LogMailer
def current_user(...) -> User          # FastAPI 依赖；未登录 401 “请先登录”，停用 403 “账号已停用”
def optional_user(...) -> User | None
def check_origin(...) -> None          # 全部写接口的依赖
create_app(settings, llm=None, search=None, mailer: Mailer | None = None)
```

设置项：`APP_ENV`（development 默认 / production）、`SECRET_KEY`、`PUBLIC_ORIGIN`（默认 `http://localhost:3000`）、`ADMIN_EMAILS`、`SMTP_HOST/PORT/USERNAME/PASSWORD/FROM/SECURITY`（SECURITY 为 starttls 默认 / ssl）。生产环境缺少 DATABASE_URL、SECRET_KEY（至少 32 字符）、SMTP_HOST、SMTP_FROM，或 PUBLIC_ORIGIN 不是 https，都在启动时抛出写明缺哪一项的错误。

接口：

| 接口 | 行为 |
|---|---|
| POST `/api/auth/code` `{email}` | 恒返回 202 `{"detail": "验证码已发送，10 分钟内有效"}`；60 秒内重发 429；同一 IP 每小时 20 次 |
| POST `/api/auth/login` `{email, code}` | 成功写 Cookie `cnskill_session` 并返回账号；失败恒为 400 “验证码不正确或已过期” |
| POST `/api/auth/logout`、`/api/auth/logout-all` | 204 |
| GET `/api/me` | `{id, email, handle, is_admin, quota, storage}`；`quota` 在 Task 5 填充 |
| DELETE `/api/me` `{email}` | 邮箱与账号一致才删除，204 |

验证码哈希用 `HMAC-SHA256(SECRET_KEY, email + ":" + code)`；会话令牌 32 字节随机，存 sha256。邮箱去空格、转小写后使用。校验时锁定验证码行，先累加次数再比较。来源检查：写请求的 `Origin` 必须等于 `PUBLIC_ORIGIN`，否则 403；缺少也算不符。发信失败返回 502 “验证码没有发出去，请稍后再试”，并作废该验证码。

- [ ] **Step 1: 写失败的测试**（邮件用记录验证码的假 `Mailer`，时间用可控时钟）
  - `test_login_creates_account_once`：` A@Example.com ` 与 `a@example.com` 两次登录是同一用户
  - `test_code_expires_after_10_minutes`、`test_code_is_single_use`
  - `test_code_locked_after_5_attempts`：错 5 次后正确的验证码也返回 400
  - `test_resend_within_60_seconds_is_429`
  - `test_response_same_for_known_and_unknown_email`
  - `test_cookie_flags`：生产设置下含 `HttpOnly`、`Secure`、`SameSite=lax`、`Max-Age=2592000`
  - `test_database_has_no_plain_code_or_token`
  - `test_wrong_or_missing_origin_is_403`
  - `test_logout_all_revokes_other_sessions`
  - `test_delete_account_removes_private_rows`：用户的 skills、materials、jobs、sessions 都为 0
  - `test_production_requires_settings`：逐项去掉，错误信息含该变量名
- [ ] **Step 2:** 运行，预期失败
- [ ] **Step 3:** 实现；`main.py` 只保留应用装配，账号接口放 `routes/account.py`
- [ ] **Step 4:** 重跑，预期通过
- [ ] **Step 5:** 提交 `feat(api): 邮箱验证码登录`

---

### Task 5: 每人每日额度

**Files:** Create `apps/api/cnskill_api/quota.py`、`apps/api/tests/test_quota.py`；Modify `settings.py`、`routes/account.py`

**Interfaces（Produces）:**

```python
def consume(s, user: User, kind: Literal["job", "try"], ref: str) -> None   # 超限抛 HTTPException 429
def refund(s, kind: str, ref: str) -> None
def remaining(s, user: User) -> dict[str, dict]   # {"job": {"limit": 10, "used": 1}, "try": {...}}
```

设置：`USER_DAILY_JOBS=10`、`USER_DAILY_TRIES=30`、`DAILY_JOBS_TOTAL=50`、`USER_STORAGE_MB=200`；删除 `DAILY_JOBS_PER_IP`、`DAILY_TRIES_TOTAL`。`users.quota_overrides` 如 `{"job": 20}` 优先。`consume` 在同一事务里先取全站 advisory 锁，再计数和写入；同一 `(kind, ref)` 重复调用不重复计。提示：“你今天的生成次数已用完，北京时间零点恢复”“今天全站的生成次数已用完，请明天再来”。

- [ ] **Step 1: 写失败的测试**：`test_11th_job_is_429`、`test_resets_at_beijing_midnight`（15:59Z 与 16:00Z 属于不同的天）、`test_refund_restores_one`、`test_override_wins`、`test_site_total`、`test_same_ref_counts_once`、`test_concurrent_requests_never_exceed_limit`（20 个线程同时 `consume`，恰好 10 个成功）
- [ ] **Step 2:** 运行，预期失败
- [ ] **Step 3:** 实现，并把 `remaining` 和 `storage_used` 接入 `/api/me`
- [ ] **Step 4:** 重跑，预期通过
- [ ] **Step 5:** 提交 `feat(api): 每人每日额度`

---

### Task 6: 归属检查、资料、生成任务

**Files:**
- Create: `access.py`、`fetch_cache.py`、`cleanup.py`、`routes/jobs.py`、`tests/{test_jobs,test_access}.py`
- Modify: `worker.py`、`main.py`；`tests/test_api.py` 的任务用例移入 `test_jobs.py`

**Interfaces:**
- Consumes: `run_pipeline`、`Material`、`save_version`、`consume`/`refund`、`current_user`
- Produces:

```python
def owned_skill(s, user: User, skill_id: str) -> Skill          # 否则 404
def readable_skill(s, user: User | None, skill_id: str) -> Skill # 本人的，或已公开的
def readable_version(s, user: User | None, skill: Skill, version: str) -> SkillVersion
    # 非本人只能读 published_version_id；"latest" 对非本人指公开版本
def owned_job(s, user: User, job_id: str) -> Job
def owned_material(s, user: User, material_id: str) -> Material
class DbFetchCache(FetchCache)                                    # 7 天过期
def run_cleanup(sessions) -> None                                # 过期验证码、会话、缓存、无主 blob；启动时和每天执行
```

接口（都要登录）：

| 接口 | 行为 |
|---|---|
| POST `/api/materials` | 上传并在内存里提取文字；返回 `{id, filename, sections, text_size}` |
| GET `/api/my/materials`、DELETE `/api/materials/{id}` | 列表、删除 |
| POST `/api/jobs` | 字段改为 `material_ids`、`skill_id`；扣一次额度 |
| GET `/api/my/jobs?cursor=` | 本人记录，新的在前，每页 20 条 |
| GET `/api/jobs/{id}`、`/events`；POST `/answers` | 仅本人；回答追问不再扣次数 |
| POST `/api/jobs/{id}/retry` | 仅失败任务；用原需求、资料和网址新建任务，扣一次 |

规则：
- 任务的 `result` 为 `{skill_id, name, version}`。
- `allocate`：指定了 `skill_id` 就在该 Skill 上递增版本，名称不变；否则在本人名下占用名称，重名依次加 `-2`、`-3`，并把 `skill_id` 和 `reserved=True` 写回任务。重跑时沿用已占用的名称。失败时删除没有版本的占用行。
- 同一 Skill 已有未完成任务时返回 409 “这个 Skill 正在生成，请等它完成”。
- `LLMError` 和内部错误退回额度；`SourcesUnavailable` 不退。
- 保存结果前重新读取任务，任务已不存在就直接结束。
- 解析放在线程池；没有文字时返回 400 “没有提取到文字，可能是扫描版，请换成可复制文字的版本”；超过 200MB 返回 413 “存储空间不够，请先删除一些资料”。

- [ ] **Step 1: 写失败的测试**
  - `test_end_to_end_private`：沿用现有端到端断言，改为登录后通过 `skill_id` 访问
  - `test_materials_keep_text_only`：库里没有原始文件字节
  - `test_scanned_pdf_is_rejected_on_upload`
  - `test_same_name_gets_suffix`、`test_other_users_can_use_same_name`
  - `test_busy_skill_is_409`
  - `test_llm_failure_refunds_and_releases_name`、`test_unreadable_sources_do_not_refund`
  - `test_restart_reruns_without_duplicates`：在 `allocate` 后模拟中断并新建 `Worker`，最终 1 个 Skill、1 个版本、1 条用量
  - `test_account_deleted_while_running`：在 `run_pipeline` 内删除用户，`process` 正常返回，skills 和 jobs 为 0
  - `test_retry_creates_new_job`、`test_records_paginate`
  - `test_fetch_cache_expires`、`test_cleanup_removes_expired_rows`
  - `test_access.py::test_stranger_and_anonymous_get_nothing`：对每个带 id 的任务、资料接口，他人 404、未登录 401；另有一个测试遍历 `app.routes`，发现没登记进这张表的带参数接口就失败
- [ ] **Step 2:** 运行，预期失败
- [ ] **Step 3:** 实现
- [ ] **Step 4:** `../../.venv/bin/pytest -q`，预期通过
- [ ] **Step 5:** 提交 `feat(api): 任务和资料归用户所有`

---

### Task 7: Skill 读取、试用、收录和下载接口

**Files:** Create `routes/{skills,public}.py`、`tests/{test_skills,test_curated}.py`；Modify `curated.py`、`main.py`、`tests/test_access.py`；Delete `tests/test_api.py`

**Interfaces:**
- Consumes: Task 6 的 `readable_*`、`load_package`、`try_run`、`export_*`
- Produces（前端依赖）：

| 接口 | 返回 |
|---|---|
| GET `/api/my/skills` | `[{id, name, title_zh, description_zh, tags, origin, latest_version, passed, tests, updated_at}]` |
| GET `/api/skills/{id}` | 上述字段 + `owner_handle`、`is_owner`、`published`、`versions`（非本人只含公开版本） |
| GET `/api/skills/{id}/versions/{version}` | `{version, mode, passed, report, meta, sources, files: [{path, size}]}` |
| GET `/api/skills/{id}/versions/{version}/bundle` | `{name, version, generated, files: [{path, encoding: "utf-8"\|"base64", content}]}` |
| GET `/api/skills/{id}/versions/{version}/openai` | OpenAI tools JSON；没有 prompt.md 的返回 400 |
| POST `/api/skills/{id}/try` | 需登录，扣一次试用；模型出错时退回 |
| GET `/api/public/skills` | 已公开的列表，含 `owner_handle` |
| GET `/api/public/skills/{handle}/{name}` | 同 `/api/skills/{id}` |
| GET `/api/public/dl/{handle}/{name}.zip` | 内存打包的公开版本，直接返回 |

规则：
- 能按 UTF-8 严格解码的文件用 `utf-8`，其余 `base64`。
- 非本人看到的来源去掉上传资料的 `title` 和 `path`，标题显示“用户上传的资料”；报告里不附带测试输入。
- 人工收录归系统用户 `cnskill`（`is_system=True`、无邮箱、不能登录），同步后把新版本设为公开版本；收录包的文件与 `skills/<名称>/` 逐字节一致，仅去掉 `cnskill.yaml` 和 `.DS_Store`；名称、来源说明和许可证存入 `meta`，不写进包里。

- [ ] **Step 1: 写失败的测试**
  - `test_bundle_is_byte_exact`（含二进制、CRLF、空文件和 BOM）
  - `test_curated_files_match_repo`、`test_curated_restart_adds_nothing`、`test_curated_change_bumps_and_publishes`
  - `test_public_download_zip_matches_repo`
  - `test_private_skill_is_absent_everywhere`：不在公开列表里；他人和未登录访问详情、版本、bundle、openai、dl 全为 404
  - `test_unpublished_newer_version_is_hidden`：公开 0.1.0、最新 0.2.0 时，他人的 `latest` 得到 0.1.0，直接请求 0.2.0 为 404
  - `test_upload_source_names_hidden_from_strangers`
  - `test_try_requires_login_and_counts`
- [ ] **Step 2:** 运行，预期失败
- [ ] **Step 3:** 实现，并删除旧的 `/download`、`/files/{path}` 接口
- [ ] **Step 4:** 全部 API 测试，预期通过
- [ ] **Step 5:** 提交 `feat(api): 按归属读取 Skill，收录内容入库`

---

### Task 8: 浏览器打包和前端数据层

**Files:** Create `apps/web/lib/{package,server-api}.ts`、`apps/web/lib/package.test.ts`、`apps/web/components/download-buttons.tsx`；Modify `apps/web/lib/api.ts`、`package.json`、`next.config.ts`、`app/dl/`、`.github/workflows/app.yml`、`Makefile`

**Interfaces（Produces）:**

```ts
export interface Bundle { name: string; version: string; generated: boolean;
  files: { path: string; encoding: "utf-8" | "base64"; content: string }[] }
export function zipBundle(bundle: Bundle, kind: "claude" | "full"): Uint8Array
export function saveFile(data: Uint8Array | string, filename: string, type: string): void
export function serverApi<T>(path: string): Promise<T>   // 服务端组件用，转发 Cookie
<DownloadButtons skillId version generated />
```

- `claude` 且 `generated` 时去掉 `manifest.json`、`tests/cases.json`、`tests/expected.json`；否则全部保留。zip 根目录是 Skill 名称。
- `/dl/@handle/name.zip` 直接转发后端响应；`/dl/obviously-awesome.zip` 等同 `/dl/@cnskill/obviously-awesome.zip`。
- `next.config.ts`：`/@:handle/:name` 重写到 `/u/:handle/:name`；`/skills/:slug` 跳转到 `/@cnskill/:slug`。
- `lib/api.ts` 的类型与 Task 4–7 的返回一致，删除旧类型。

- [ ] **Step 1: 写失败的测试**（vitest，用 fflate `unzipSync` 解开核对）：`keeps every byte`（0–255 二进制、CRLF、BOM、中文文件名）、`claude build drops test files only for generated skills`、`puts files under skill name`
- [ ] **Step 2:** `npm test`，预期失败
- [ ] **Step 3:** 实现；依赖加 `fflate`，开发依赖加 `vitest`，`make check` 和 CI 加 `npm test`
- [ ] **Step 4:** `npm test`，预期通过；类型检查留到 Task 9 页面改完再跑
- [ ] **Step 5:** 提交 `feat(web): 在浏览器打包下载`

---

### Task 9: 登录、我的 Skill、生成记录和设置页面

**Files:** Create `components/{login-form,account-menu}.tsx`、`app/{login,my,records,settings}/page.tsx`、`app/my/[id]/page.tsx`、`app/u/[handle]/[name]/page.tsx`；Modify `app/{layout,page}.tsx`、`app/skills/page.tsx`、`app/jobs/[id]/page.tsx`、`components/{generate-form,job-view,regenerate-button,skill-tabs}.tsx`；Delete `app/skills/[slug]/`

**Interfaces:** Consumes Task 4–8 的接口；Produces `<LoginForm onDone={() => void} />`

- 导航：未登录显示“登录”，登录后显示“我的 Skill”“生成记录”“设置”。
- 需要登录的页面，未登录时跳到 `/login?next=`；`next` 只接受以单个 `/` 开头的站内路径。
- 生成表单提交时遇到 401，在表单下方直接显示 `LoginForm`，登录成功后自动继续提交；需求和网址同时存在 `sessionStorage`，提交成功后清除。
- 表单说明改为“生成的 Skill 只有你能看到。资料内容会发给大模型处理；只保存提取出的文字，不保存原文件。”并显示今天剩余次数。
- `/my` 只做列表和空状态（“还没有 Skill。写下你的需求，生成第一个。”），导入、标签、批量操作在第 2 步。
- `/my/[id]` 与公开页共用现有详情布局；公开页没有“重新生成”。
- `/settings`：剩余次数、存储用量、资料列表和删除、退出所有设备、注销账号（要求输入自己的邮箱确认）。
- 文件浏览从 bundle 读取文本，二进制只显示名称和大小。

- [ ] **Step 1:** 实现上述页面
- [ ] **Step 2:** `npm run type-check && npm run lint && npm test && npm run build`，预期全部通过
- [ ] **Step 3:** 用模拟模型在本机浏览器走一遍：未登录填需求并选文件 → 提交 → 原地登录 → 自动继续 → 完成 → 下载解压核对 → 换一个浏览器会话登录找回记录
- [ ] **Step 4:** 用第二个账号打开第一个账号的 `/my/<id>` 和 `/jobs/<id>`，都显示“没有找到”；手机宽度 375 下无横向滚动
- [ ] **Step 5:** 提交 `feat(web): 登录、我的 Skill 和生成记录`

---

### Task 10: 旧数据迁移

**Files:** Create `apps/api/cnskill_api/migrate_legacy.py`、`apps/api/tests/test_migrate_legacy.py`

**Interfaces（Produces）:** `python -m cnskill_api.migrate_legacy --data-dir DIR --owner EMAIL [--dry-run]`，结束时输出 Skill、版本、文件、任务、资料的数量和校验结果；任何哈希不一致则整体回滚，退出码 1。

- 先用 `sqlite3` 的 `backup` 读入内存，再读取，避免漏掉 WAL 里的内容；旧目录只读不改。
- 旧的 `skill_versions.path` 是旧容器里的绝对路径，按 `--data-dir` 重新定位。
- 每个版本的全部文件都写入，写完从 PostgreSQL 读回比对 `content_hash`。
- 旧任务和它的事件、来源都归 `--owner`；旧上传文件重新提取文字存为资料，解析失败的列出来但不中断。
- 全部设为私有；模式为 curated 的跳过，由启动同步处理。
- 重复执行时跳过已有的任务和版本。

- [ ] **Step 1: 写失败的测试**：用代码构造一份旧格式数据，覆盖 `test_migrates_everything_private`、`test_second_run_adds_nothing`、`test_dry_run_writes_nothing`、`test_missing_file_rolls_back`
- [ ] **Step 2:** 运行，预期失败
- [ ] **Step 3:** 实现
- [ ] **Step 4:** 重跑，预期通过
- [ ] **Step 5:** 提交 `feat(api): 迁移旧数据`

---

### Task 11: 只读容器、备份和文档

**Files:** Modify `docker-compose.yml`、`docker-compose.prod.yml`、`apps/api/Dockerfile`、`apps/web/Dockerfile`、`.env.example`、`Makefile`、`.gitignore`、`README.md`、`docs/ARCHITECTURE.md`；Create `scripts/check_no_files.sh`

- 新增 `db` 服务：`postgres:17-alpine`，数据卷 `cnskill-pg`，不映射端口，带健康检查，生产限制内存 1g；`api` 等它健康后启动，启动命令先执行迁移。
- `api`、`web` 设 `read_only: true`；`api` 的 `/tmp` 为 256MB 内存盘，`web` 的 `/tmp` 和 `/app/.next/cache` 为内存盘。`api` 不再挂载 `cnskill-data`。
- `make backup HOST=<ssh 主机>`：通过 SSH 把 `pg_dump -Fc` 的输出直接写到本机 `backups/`，服务器不留文件；`backups/` 加入 `.gitignore`。文档写明恢复命令和“不会自动备份”。
- `ARCHITECTURE.md` 写明反向代理要求：覆盖 `X-Forwarded-For`；对 `/api/materials` 设 `proxy_request_buffering off`，请求体上限 26MB。

- [ ] **Step 1:** 写 `check_no_files.sh`：启动整套服务（模拟模型、开发发信），登录、上传、生成、下载各一次，然后对 `api` 和 `web` 执行 `docker diff`，有任何输出就失败
- [ ] **Step 2:** 用现有 compose 运行，预期失败
- [ ] **Step 3:** 按上面修改配置和文档
- [ ] **Step 4:** 重跑脚本，预期通过；`make check` 全部通过
- [ ] **Step 5:** 把备份恢复到一个空库，比对各表行数和 `skill_versions.content_hash`，预期一致
- [ ] **Step 6:** 提交 `chore: 只读容器、专用数据库和备份`

---

### Task 12: 上线（需要负责人明确同意）

前提：负责人已在服务器 `.env` 填好 SMTP、管理员邮箱和密钥；发信域名解析已生效。

- [ ] **Step 1:** 记录服务器上其他容器的状态，并抽查其他站点
- [ ] **Step 2:** 构建新镜像；停止旧的 `api`；启动 `db` 并执行迁移
- [ ] **Step 3:** 临时挂载旧数据卷，先 `--dry-run`，数量无误后正式执行 `migrate_legacy`
- [ ] **Step 4:** 启动新服务，更新反向代理的上传设置，先通过配置测试再重载
- [ ] **Step 5:** 在线核对：真实邮箱登录、生成一个 Skill、下载、`/dl/obviously-awesome.zip`、旧的公开地址打不开访客内容、未登录请求不能触发模型
- [ ] **Step 6:** 重新比对其他容器和站点，预期无变化。出问题时启动旧镜像和旧数据卷
- [ ] **Step 7:** 保留旧数据卷，由负责人决定何时删除

## 不在这一步

导入、GitHub 更新、标签、收藏、复制、批量下载、回收站（第 2 步）；编辑、AI 修改、版本对比、发布、举报、管理后台、用户名设置（第 3 步）；命令行（第 4 步）。每一步开工前单独写计划。
