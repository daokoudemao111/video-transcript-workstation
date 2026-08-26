# Python/Vue工程、配置与数据库实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 复用现有 Python 3.11.15 基础解释器，在 E 盘建立独立后端与前端工程、集中配置和SQLite数据模型，为任务与处理流水线提供稳定持久化基础。

**Architecture:** `.venv`、npm依赖、SQLite和全部缓存均位于项目E盘；只读引用C盘已存在的Python基础解释器，不复用其他项目虚拟环境。后端采用FastAPI、SQLAlchemy 2、Alembic和Pydantic Settings；前端采用Vue 3、TypeScript和Vite。数据库模型与仓储分离，SQLite启用外键、WAL和busy timeout。

**Tech Stack:** Python 3.11.15、uv、FastAPI、SQLAlchemy 2、Alembic、Pydantic v2、pytest、Vue 3、TypeScript、Vite、Vitest、npm。

## Global Constraints

- 基础解释器允许只读位于 C 盘；所有新增项目虚拟环境、包、缓存、构建产物和数据库必须位于 E 盘项目目录。
- 不复用 `E:\company\hermes\liaotian\hermes-agent\venv`。
- 创建环境前核验基础解释器为64位CPython 3.11，且 `sys._base_executable` 文件存在。
- 第三方依赖安装会联网，必须先显示锁定清单、预计下载量、预计E盘落盘量和缓存位置并获得用户确认。
- 不安装faster-whisper、CUDA依赖、Ollama、模型、Playwright浏览器或FFmpeg。
- API Key不写入仓库或普通配置文件。
- 核心行为测试先行，提交前运行完整后端、前端和运行护栏测试。

---

### Task 1: 复用现有Python创建E盘虚拟环境

**Files:**
- Modify: `scripts/lib/RuntimeStorage.psm1`
- Create: `scripts/create-venv.ps1`
- Create: `tests/runtime/PythonEnvironment.Tests.ps1`
- Modify: `README.md`

**Interfaces:**
- Produces: `Resolve-ExistingPython311`，返回基础解释器绝对路径、版本、架构和来源；`create-venv.ps1 -DryRun` 仅验证，`create-venv.ps1 -Create` 使用该基础解释器创建项目 `.venv`。

- [ ] 写失败测试：拒绝其他项目虚拟环境作为创建源；解析其 `sys._base_executable`；要求3.11、64位且文件存在；要求目标严格为项目 `/.venv`。
- [ ] 运行 `pwsh -NoProfile -File tests/runtime/PythonEnvironment.Tests.ps1`，确认因函数和脚本缺失失败。
- [ ] 实现解析与dry-run，输出 `baseExecutable`、`version`、`architecture`、`venvTarget`、`downloadsStarted=false`。
- [ ] 运行dry-run并记录C盘基础解释器只读引用、E盘目标和零下载。
- [ ] 使用 `python.exe -m venv <E盘项目\.venv>` 创建环境；不得调用pip安装。
- [ ] 验证 `.venv\Scripts\python.exe` 的 `sys.prefix` 在E盘项目内、`sys.base_prefix`可在C盘，且 `.venv` 被Git忽略。
- [ ] 提交：`feat: create project venv from existing python`。

### Task 2: 后端依赖清单与联网安装批准

**Files:**
- Create: `pyproject.toml`
- Create: `uv.lock`
- Modify: `scripts/install-component.ps1`
- Create: `tests/runtime/DependencyManifest.Tests.ps1`

**Interfaces:**
- Produces: 固定Python依赖组 `app`、`dev`；安装清单包含包名、版本、预计下载、预计落盘、`.venv`目标和 `.runtime/cache/uv` 缓存。

- [ ] 先写依赖策略测试，要求Python `>=3.11,<3.12`，运行依赖只含FastAPI、Uvicorn、SQLAlchemy、Alembic、Pydantic Settings和HTTP客户端，开发依赖含pytest、pytest-asyncio、coverage、ruff；禁止CUDA/模型/Playwright依赖。
- [ ] 运行测试确认清单缺失失败。
- [ ] 编写`pyproject.toml`并使用已重定向的uv生成锁文件；锁解析可能联网，执行前先向用户展示估算并取得批准。
- [ ] 安装到E盘 `.venv`，验证uv缓存、site-packages和临时目录都不在C盘。
- [ ] 运行导入冒烟测试和 `ruff --version`、`pytest --version`。
- [ ] 提交：`build: pin backend foundation dependencies`。

### Task 3: 后端配置与应用骨架

**Files:**
- Create: `backend/app/__init__.py`
- Create: `backend/app/main.py`
- Create: `backend/app/core/config.py`
- Create: `backend/app/core/paths.py`
- Create: `backend/tests/test_config.py`
- Create: `backend/tests/test_health.py`

**Interfaces:**
- Produces: `Settings`、`get_settings()`、`create_app()`；健康接口 `GET /api/health` 返回版本、数据库状态和运行根，不返回密钥。

- [ ] 写失败测试：默认SQLite在 `.runtime/database/app.db`，媒体/导出路径来自统一配置；任何受管路径落到C盘时配置拒绝；API Key字段日志表示为掩码。
- [ ] 运行具体pytest测试确认目标模块缺失。
- [ ] 实现最小配置和FastAPI工厂。
- [ ] 运行配置和健康接口测试，再运行ruff。
- [ ] 提交：`feat: add backend configuration foundation`。

### Task 4: SQLAlchemy模型与唯一约束

**Files:**
- Create: `backend/app/db/base.py`
- Create: `backend/app/db/session.py`
- Create: `backend/app/db/models/*.py`
- Create: `backend/tests/db/test_models.py`
- Create: `backend/tests/db/test_sqlite_settings.py`

**Interfaces:**
- Produces用户规格中的 `PlatformAccount`、`Collection`、`Video`、`TranscriptionTask`、`TaskEvent`、`SubtitleSource`、`SubtitleSegment`、`ASRSegment`、`Transcript`、`TranscriptSegment`、`TranscriptConflict`、`Artifact`、`ExportRecord`、`EngineProfile`。

- [ ] 先写失败测试：`Video(platform, platform_video_id)`唯一；外键启用；WAL启用；busy timeout有效；删除Video不得静默留下孤儿记录；API Key只保存引用。
- [ ] 运行数据库测试确认模型缺失失败。
- [ ] 分文件实现枚举、公共时间字段和模型，避免单个模型文件承担全部实体。
- [ ] 实现SQLite连接事件，设置 `foreign_keys=ON`、`journal_mode=WAL`、`busy_timeout`。
- [ ] 运行模型和SQLite设置测试。
- [ ] 提交：`feat: add transcription database models`。

### Task 5: Alembic初始迁移与数据库初始化

**Files:**
- Create: `alembic.ini`
- Create: `backend/alembic/env.py`
- Create: `backend/alembic/versions/*_initial_schema.py`
- Create: `scripts/init-database.ps1`
- Create: `backend/tests/db/test_migrations.py`

**Interfaces:**
- Produces: 从空数据库升级到head、降级到base、再次升级；数据库只写 `.runtime/database/app.db`。

- [ ] 写失败测试：临时E盘数据库可upgrade/downgrade；初始迁移包含唯一约束和全部核心表；C盘URL被脚本拒绝。
- [ ] 运行迁移测试确认配置缺失失败。
- [ ] 实现迁移环境和显式初始迁移，不在导入模块时自动创建数据库。
- [ ] 运行迁移往返测试和实际E盘数据库初始化。
- [ ] 提交：`feat: add initial database migration`。

### Task 6: Vue/TypeScript/Vite工程与前端依赖批准

**Files:**
- Create: `frontend/package.json`
- Create: `frontend/package-lock.json`
- Create: `frontend/src/*`
- Create: `frontend/vite.config.ts`
- Create: `frontend/vitest.config.ts`
- Create: `frontend/src/App.test.ts`
- Modify: `scripts/start.ps1`

**Interfaces:**
- Produces: 启动即显示工作台骨架而非营销页；API客户端读取本机后端地址；依赖位于 `frontend/node_modules`，npm缓存位于 `.runtime/cache/npm`。

- [ ] 写最小前端测试，要求应用壳包含左/中/右三区和顶部批量操作占位。
- [ ] 编写固定依赖清单；安装前向用户显示预计下载量、E盘落盘量和缓存目标并确认。
- [ ] 使用已重定向npm配置安装，验证 `npm config get cache` 和 `node_modules`路径。
- [ ] 实现Vue工程最小壳，运行Vitest和Vite build。
- [ ] 更新start脚本并提交：`feat: add vue workstation shell`。

### Task 7: 批次02综合验证与文档

**Files:**
- Modify: `README.md`
- Create: `scripts/test.ps1`
- Create: `tests/runtime/ProjectStorage.Tests.ps1`

- [ ] 写失败测试，扫描 `.venv`、uv/npm缓存、SQLite和node_modules的实际位置；禁止新增项目工件出现在C盘已知缓存目录。
- [ ] 实现统一测试入口，顺序运行运行护栏、pytest、ruff、Vitest和Vite build。
- [ ] README记录复用C盘基础解释器不等于在C盘安装项目依赖，并列出已验证路径。
- [ ] 运行全部测试、迁移往返、后端健康检查和前端构建。
- [ ] 审计Git差异与 `.runtime`、`.venv`、node_modules忽略状态。
- [ ] 提交：`docs: document project foundation setup`。

## Completion Gate

- `.venv` 位于E盘，基础解释器只读引用现有C盘Python 3.11.15。
- 后端和前端依赖、缓存、数据库及构建产物均实际位于E盘。
- 未安装CUDA、Whisper、Ollama、模型、Playwright浏览器或新FFmpeg。
- 数据模型、唯一约束、SQLite设置和迁移往返测试通过。
- FastAPI健康接口和Vue工作台骨架测试、构建通过。
- 所有联网安装均有下载清单和用户批准证据。
