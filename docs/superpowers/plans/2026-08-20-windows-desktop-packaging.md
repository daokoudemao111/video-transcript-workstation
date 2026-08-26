# Windows 桌面端与安装包实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将现有 Vue + FastAPI 工作台交付为可安装到其他 Windows 10/11 x64 电脑的 Electron 软件，并支持用户自选数据目录、独立选择本地/API 引擎以及按需安装大型组件。

**Architecture:** Electron 主进程负责单实例、窗口、首次启动、加密配置和 Python 后端进程；FastAPI 在动态回环端口同时提供 `/api` 与前端生产文件。基础安装包包含 Electron、目录式 Python 后端、FFmpeg/FFprobe、yt-dlp 和 uv；本地 ASR、Whisper 模型、Ollama 模型和 Playwright Chromium通过受管组件系统安装到用户选择的数据目录。

**Tech Stack:** Electron、TypeScript、Electron Builder/NSIS、Vue 3、Vite、Python 3.11、FastAPI、PyInstaller one-dir、SQLite、PowerShell、Vitest、pytest。

## Global Constraints

- 目标平台仅为 Windows 10/11 x64；不新增 Docker、WSL、云部署或自动更新。
- 桌面构建固定 Electron `43.4.1`、Electron Builder `26.15.3` 和 PyInstaller `6.22.2`；版本升级必须重新显示依赖清单并重新验证。
- 基础安装包预计 200～400 MB，实际大小必须构建后报告，不能提前声称满足。
- 用户电脑不需要预装 Python、Node.js、FFmpeg 或 yt-dlp。
- 大型业务数据只能写入用户明确选择的数据目录；Windows `AppData` 只保存少量桌面启动配置。
- ASR 与 LLM 模式分别选择；API 模式不得下载对应本地 AI 组件。
- 任何大型下载前必须显示名称、固定版本、下载量、落盘量和绝对目标路径，并由用户确认。
- API Key 使用 Electron `safeStorage` 加密；Cookie、Key、Token 和授权头不得写入日志、Git 或前端响应。
- Electron 必须启用 `contextIsolation: true`、`nodeIntegration: false` 和最小 preload 白名单。
- 后端只监听 `127.0.0.1` 动态端口；桌面退出只终止本应用拥有的子进程。
- 现有 `.runtime`、数据库、模型、媒体和平台会话必须可继续使用；迁移失败不得破坏原数据。
- 所有实现批次先运行失败测试，再实现最小行为，再运行定向和回归测试并提交。

## 文件地图

- `desktop/package.json`：Electron 依赖、测试、编译和 NSIS 构建命令。
- `desktop/tsconfig.json`、`desktop/vitest.config.ts`：主进程 TypeScript 与测试配置。
- `desktop/src/main.ts`：单实例、窗口、托盘和应用生命周期编排。
- `desktop/src/backend-supervisor.ts`：动态端口、后端启动、健康检查和进程树关闭。
- `desktop/src/config-store.ts`：少量启动配置、safeStorage 加密字段和原子写入。
- `desktop/src/component-manager.ts`：组件清单、下载确认、续传、校验和安装状态。
- `desktop/src/preload.ts`、`desktop/src/ipc.ts`：受限渲染进程 API 与 IPC 校验。
- `desktop/resources/components.json`：固定组件版本、来源、大小、目标和校验策略。
- `backend/app/desktop/entry.py`：桌面后端 CLI 入口与 uvicorn 生命周期。
- `backend/app/desktop/static.py`：前端生产文件和 SPA fallback。
- `backend/app/core/config.py`、`backend/app/core/paths.py`：外部受管数据根目录和路径边界。
- `backend/app/engine_config.py`：ASR/LLM 模式配置的后端只读视图与任务前检查。
- `frontend/src/desktop.ts`：类型安全的 `window.desktop` 能力检测。
- `frontend/src/components/DesktopSetupWizard.vue`：首次启动数据目录和引擎向导。
- `frontend/src/components/DesktopSettings.vue`：模式、组件、目录和空间状态。
- `packaging/backend.spec`：PyInstaller one-dir 后端清单和大型依赖排除。
- `packaging/electron-builder.yml`：NSIS、安装目录、快捷方式和资源清单。
- `scripts/build-desktop.ps1`：前端、后端、Electron 与安装包的可重复构建。
- `scripts/test-desktop.ps1`：桌面测试、打包清单和安装冒烟入口。

---

### Task 1: 支持用户选择的受管数据根目录

**Files:**
- Modify: `backend/app/core/config.py`
- Modify: `backend/app/core/paths.py`
- Modify: `scripts/lib/RuntimeStorage.psm1`
- Test: `backend/tests/test_config.py`
- Test: `backend/tests/test_paths.py`
- Test: `scripts/test-runtime.ps1`

**Interfaces:**
- Consumes: `VTW_RUNTIME_ROOT` 环境变量或 `Settings(runtime_root=Path)`。
- Produces: `validate_runtime_root(path: Path) -> Path`；`ensure_runtime_layout(path: Path) -> RuntimeLayout`；数据根目录标记文件 `.vtw-runtime.json`。

- [ ] **Step 1: 写失败测试**：临时的 D/E 风格外部绝对目录可作为 runtime；数据库、模型和媒体默认路径仍位于该目录；路径逃逸和把文件当目录继续被拒绝；现有项目 `.runtime` 行为不变。
- [ ] **Step 2: 验证测试失败**：运行 `& .\.venv\Scripts\python.exe -m pytest backend/tests/test_config.py backend/tests/test_paths.py -q`，预期因当前 `runtime_root must equal project .runtime` 失败。
- [ ] **Step 3: 最小实现**：删除“必须等于项目 `.runtime`”限制，改为解析绝对根目录后对所有派生路径调用 `ensure_inside_runtime`；创建布局时原子写入包含 `schema_version: 1` 和应用 ID 的标记文件；拒绝盘符根目录和 Windows 系统目录本身。
- [ ] **Step 4: 验证**：运行定向 pytest、`pwsh -NoProfile -File scripts/test-runtime.ps1` 和现有后端路径测试，预期全部通过。
- [ ] **Step 5: 提交**：`git commit -m "feat: support managed external runtime roots"`。

### Task 2: 增加桌面后端入口并提供前端生产文件

**Files:**
- Create: `backend/app/desktop/__init__.py`
- Create: `backend/app/desktop/entry.py`
- Create: `backend/app/desktop/static.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/desktop/test_entry.py`
- Test: `backend/tests/desktop/test_static.py`

**Interfaces:**
- Consumes: CLI `--host 127.0.0.1 --port <int> --runtime-root <absolute> --frontend-root <absolute>`。
- Produces: `build_desktop_app(runtime_root: Path, frontend_root: Path) -> FastAPI`；`mount_frontend(app: FastAPI, root: Path) -> None`；`main(argv: Sequence[str] | None = None) -> int`。

- [ ] **Step 1: 写失败测试**：缺失/越界前端目录时报中文启动错误；`/api/health` 正常；`/` 返回 `index.html`；未知非 API 路径返回 SPA 页面；未知 `/api/*` 仍返回 404。
- [ ] **Step 2: 验证测试失败**：运行 `& .\.venv\Scripts\python.exe -m pytest backend/tests/desktop -q`，预期因模块不存在失败。
- [ ] **Step 3: 最小实现**：让 `create_app` 接收明确 `Settings`；静态挂载放在 API 路由注册之后；入口只接受回环 host，使用 uvicorn `Server` 启动并把退出码返回调用方。
- [ ] **Step 4: 验证**：运行桌面入口测试及 `backend/tests/test_task_api.py`，确认既有 API 未变化。
- [ ] **Step 5: 提交**：`git commit -m "feat: add desktop backend entrypoint"`。

### Task 3: 创建 Electron 工程与安全配置存储

**Files:**
- Create: `desktop/package.json`
- Create: `desktop/tsconfig.json`
- Create: `desktop/vitest.config.ts`
- Create: `desktop/src/config-store.ts`
- Create: `desktop/tests/config-store.test.ts`
- Modify: `.gitignore`

**Interfaces:**
- Consumes: Electron `app.getPath('userData')`、`safeStorage.encryptString/decryptString`。
- Produces: `DesktopConfig { schemaVersion: 1; dataRoot: string | null; setupComplete: boolean; asr: EngineChoice; llm: EngineChoice }`；`ConfigStore.load()`、`save()`、`setSecret()`、`getSecret()`。

- [ ] **Step 1: 下载前确认**：查询 Electron `43.4.1` 和 Electron Builder `26.15.3` 的包及二进制清单，向用户显示预计下载/落盘量与 `E:\company\xiangmu\bilibili，抖音视频抓取\desktop\node_modules`，获得批准后才执行安装。
- [ ] **Step 2: 写失败测试**：不存在配置返回安全默认值；损坏 JSON 被隔离并返回错误状态；保存采用临时文件替换；密钥文件中不出现明文；不支持 safeStorage 时拒绝保存 API Key。
- [ ] **Step 3: 验证测试失败**：运行 `npm test -- --run`（目录 `desktop`），预期因实现不存在失败。
- [ ] **Step 4: 最小实现**：固定 schema、严格解析枚举、本地路径不写日志；使用依赖注入包装 Electron API，使测试不启动真实窗口。
- [ ] **Step 5: 验证并提交**：运行桌面测试与 TypeScript 编译，提交 `feat: add encrypted desktop configuration`。

### Task 4: 后端进程监督、动态端口和单实例窗口

**Files:**
- Create: `desktop/src/backend-supervisor.ts`
- Create: `desktop/src/main.ts`
- Create: `desktop/tests/backend-supervisor.test.ts`
- Create: `desktop/tests/main-lifecycle.test.ts`

**Interfaces:**
- Consumes: `BackendLaunch { executable; args; cwd; runtimeRoot; frontendRoot }`。
- Produces: `BackendSupervisor.start() -> Promise<{ origin: string; pid: number }>`；`stop(graceMs: number) -> Promise<void>`；`createMainWindow(origin: string) -> BrowserWindow`。

- [ ] **Step 1: 写失败测试**：只绑定 `127.0.0.1`；从操作系统获取可用端口；健康检查成功才返回 origin；提前退出保留经过脱敏的错误；超时终止本应用进程树；第二实例只唤醒原窗口。
- [ ] **Step 2: 验证测试失败**：运行 desktop Vitest 定向测试，预期模块不存在。
- [ ] **Step 3: 最小实现**：使用参数数组启动后端且 `shell: false`；记录子进程 PID；窗口配置固定 `contextIsolation: true`、`nodeIntegration: false`、`sandbox: true`；导航仅允许当前本地 origin。
- [ ] **Step 4: 验证**：测试动态端口、启动失败、停止超时和单实例；运行 TypeScript 编译。
- [ ] **Step 5: 提交**：`git commit -m "feat: supervise desktop backend process"`。

### Task 5: 最小 preload API 与首次数据目录向导

**Files:**
- Create: `desktop/src/preload.ts`
- Create: `desktop/src/ipc.ts`
- Create: `desktop/tests/ipc.test.ts`
- Create: `frontend/src/desktop.ts`
- Create: `frontend/src/components/DesktopSetupWizard.vue`
- Create: `frontend/src/components/DesktopSetupWizard.test.ts`
- Modify: `frontend/src/App.vue`
- Modify: `frontend/src/env.d.ts`

**Interfaces:**
- Produces renderer API：`getSetupState()`、`chooseDataRoot()`、`validateDataRoot(path)`、`saveSetup(input)`、`getComponentState()`；不暴露 `ipcRenderer`、文件系统或任意命令执行。

- [ ] **Step 1: 写失败测试**：Web 模式不显示向导；桌面未配置时只显示向导；目录选择取消不改变状态；不可写/空间不足显示中文原因；保存后请求主进程启动后端并进入工作台；IPC 拒绝未知字段和相对路径。
- [ ] **Step 2: 验证测试失败**：分别运行 desktop IPC 测试和 frontend 组件测试，预期失败。
- [ ] **Step 3: 最小实现**：preload 仅使用 `contextBridge.exposeInMainWorld('desktop', Object.freeze(...))`；目录通过 Electron 原生对话框选择；主进程验证路径后写配置。
- [ ] **Step 4: 验证**：运行 desktop/frontend 定向测试和前端生产构建。
- [ ] **Step 5: 提交**：`git commit -m "feat: add desktop first-run setup"`。

### Task 6: 独立 ASR/LLM 模式与加密 API 配置

**Files:**
- Create: `frontend/src/components/DesktopSettings.vue`
- Create: `frontend/src/components/DesktopSettings.test.ts`
- Create: `backend/app/engine_config.py`
- Create: `backend/tests/test_engine_config.py`
- Modify: `desktop/src/config-store.ts`
- Modify: `desktop/src/ipc.ts`
- Modify: `frontend/src/App.vue`

**Interfaces:**
- `EngineChoice = { mode: 'local' } | { mode: 'api'; baseUrl: string; model: string; hasKey: boolean }`。
- Renderer 只接收 `hasKey`，不接收解密后的 API Key；主进程启动后端时通过受控匿名管道或仅对子进程可见的环境值传递。

- [ ] **Step 1: 写失败测试**：ASR/LLM 可独立选择；API 配置要求 HTTPS 或明确允许的本机 HTTP；界面不回显旧 Key；日志和序列化响应不含 Key；API 模式 readiness 不要求本地模型；本地模式明确指出缺少的组件。
- [ ] **Step 2: 验证测试失败**：运行后端引擎配置测试、desktop 配置测试和前端设置测试。
- [ ] **Step 3: 最小实现**：配置更新采用完整 schema 校验；只在用户保存非空新 Key 时替换密钥；服务器上传许可机制继续生效且默认关闭失败回退。
- [ ] **Step 4: 验证**：运行三层定向测试，再运行后端和前端全量测试。
- [ ] **Step 5: 提交**：`git commit -m "feat: configure desktop AI engines"`。

### Task 7: 受管可选组件与按需下载

**Files:**
- Create: `desktop/resources/components.json`
- Create: `desktop/src/component-manager.ts`
- Create: `desktop/tests/component-manager.test.ts`
- Create: `frontend/src/components/ComponentManager.vue`
- Create: `frontend/src/components/ComponentManager.test.ts`
- Modify: `scripts/install-component.ps1`

**Interfaces:**
- `ComponentManifest { id; version; source; expectedDownloadBytes; expectedInstalledBytes; targetSubdir; integrity }`。
- `ComponentManager.plan(id)` 只返回清单；`approve(id, manifestDigest)` 后才允许 `install(id)`；状态为 `missing | downloading | verifying | ready | failed`。

- [ ] **Step 1: 写失败测试**：未批准不能联网；批准摘要与清单任一字段绑定；目标必须在数据根目录；`.part` 续传；校验失败保留错误但不标记 ready；API 模式不自动计划 AI 组件；重定向和来源域名经过安全校验。
- [ ] **Step 2: 验证测试失败**：运行 desktop 组件测试和现有 PowerShell 下载批准测试。
- [ ] **Step 3: 最小实现**：组件清单固定 Playwright Chromium、uv 管理的 faster-whisper/CTranslate2/CUDA 包、Whisper `large-v3` 固定 Hugging Face revision、Ollama Windows 包；下载缓存和安装均在数据根目录；组件版本与完整性写入原子状态文件。
- [ ] **Step 4: 前端实现**：显示精确下载量、落盘量、目标、进度、取消、重试和低显存模型选项；只有用户确认后调用安装。
- [ ] **Step 5: 验证并提交**：使用本机假 HTTP 服务器验证续传/校验，不下载真实大型组件；运行全部相关测试，提交 `feat: add optional component manager`。

### Task 8: 托盘、运行任务关闭确认与日志入口

**Files:**
- Create: `desktop/src/tray.ts`
- Create: `desktop/src/logging.ts`
- Create: `desktop/tests/tray.test.ts`
- Modify: `desktop/src/main.ts`
- Modify: `desktop/src/preload.ts`
- Modify: `frontend/src/components/DesktopSettings.vue`

**Interfaces:**
- `CloseDecision = 'background' | 'stop-and-exit' | 'cancel'`；`openManagedPath(kind: 'data' | 'exports' | 'logs')` 只能打开配置推导出的目录。

- [ ] **Step 1: 写失败测试**：有处理中任务时关闭显示三选项；继续后台时隐藏窗口并保留后端；无任务默认退出；托盘可恢复/退出；路径打开拒绝用户传入任意路径；日志自动脱敏并轮转。
- [ ] **Step 2: 验证失败并实现最小行为**：使用依赖注入测试对话框、托盘和 shell.openPath，不启动真实 GUI。
- [ ] **Step 3: 验证**：运行 desktop 全量测试和 TypeScript 编译。
- [ ] **Step 4: 提交**：`git commit -m "feat: add tray and safe desktop shutdown"`。

### Task 9: 旧 `.runtime` 检查和复制式迁移

**Files:**
- Create: `backend/app/desktop/migration.py`
- Create: `backend/tests/desktop/test_migration.py`
- Modify: `desktop/src/ipc.ts`
- Modify: `frontend/src/components/DesktopSettings.vue`

**Interfaces:**
- `inspect_runtime(path: Path) -> RuntimeInspection`；`copy_runtime(source, destination, progress, cancel_requested) -> MigrationResult`；复制完成后校验数据库可打开、受管文件计数和大小，再切换配置。

- [ ] **Step 1: 写失败测试**：现有数据库和浏览器会话可识别；目标非空时拒绝覆盖；源目标相同直接复用；取消/磁盘不足保留源和未启用目标；校验失败不切换；不跟随指向根目录外的链接。
- [ ] **Step 2: 验证测试失败**：运行 migration 测试，预期模块不存在。
- [ ] **Step 3: 最小实现**：复制到目标内临时迁移目录，完成校验后原子改名；数据库迁移使用现有 Alembic/事务边界；仅在成功后由 Electron 更新 `dataRoot`。
- [ ] **Step 4: 验证并提交**：使用临时小型 runtime 样本验证，不复制用户真实 3 GB 模型；提交 `feat: migrate desktop runtime safely`。

### Task 10: 目录式后端、内置工具和 NSIS 安装包

**Files:**
- Create: `packaging/backend.spec`
- Create: `packaging/electron-builder.yml`
- Create: `scripts/build-desktop.ps1`
- Create: `scripts/test-desktop.ps1`
- Modify: `desktop/package.json`
- Modify: `scripts/test.ps1`

**Interfaces:**
- `scripts/build-desktop.ps1 -OutputRoot <project .runtime/build> [-Installer]`；所有构建缓存和产物位于项目 `.runtime/build` 与 `desktop/node_modules`。

- [ ] **Step 1: 安装前显示清单**：显示 PyInstaller `6.22.2`、Electron `43.4.1` 和 Electron Builder `26.15.3` 的下载量及 E 盘目标；获得用户批准后才安装。
- [ ] **Step 2: 写失败清单测试**：安装包必须包含后端 exe、前端 index、FFmpeg、FFprobe、yt-dlp、uv 和组件清单；不得包含 `.env`、Cookie、数据库、媒体、模型、浏览器资料、测试缓存或 API Key。
- [ ] **Step 3: 构建后端**：PyInstaller one-dir 显式排除 faster-whisper、CTranslate2、Torch、模型和浏览器；运行打包后端健康检查。
- [ ] **Step 4: 构建 Electron/NSIS**：每用户 assisted installer、允许选择安装目录、创建桌面/开始菜单快捷方式；关闭自动更新和发布上传。
- [ ] **Step 5: 验证**：运行 `pwsh -NoProfile -File scripts/test-desktop.ps1`，记录安装包 SHA-256、字节数和资源清单；运行现有项目全量测试。
- [ ] **Step 6: 提交**：`git commit -m "build: package Windows desktop installer"`。

### Task 11: 实际安装、旧数据和卸载验收

**Files:**
- Modify: `README.md`
- Create: `docs/desktop-validation.md`

**Interfaces:** 无新增代码接口；本批只记录实际运行证据，不把未执行步骤标成通过。

- [ ] **Step 1: 当前电脑安装**：在非项目目录运行 NSIS，确认桌面图标、开始菜单、安装目录和无命令行窗口启动。
- [ ] **Step 2: 新数据目录验收**：选择非系统盘空目录，检查数据库、缓存、日志和临时文件实际位置；API 模式不得下载本地 AI。
- [ ] **Step 3: 旧数据验收**：选择当前 `.runtime`，确认历史任务、稿件、B站/抖音登录状态、收藏夹和封面可读取。
- [ ] **Step 4: 桌面生命周期验收**：确认动态端口、单实例、运行任务关闭提示、托盘继续运行、停止退出和再次启动恢复。
- [ ] **Step 5: 组件验收**：只显示本地 ASR/LLM/浏览器的真实下载计划；未获得本轮大型下载批准时停在确认页，不执行下载。
- [ ] **Step 6: 卸载验收**：卸载程序，确认默认保留用户数据；重新安装可重新选择并读取该目录。
- [ ] **Step 7: 文档与提交**：README 写清安装、未知发布者提示、API/本地选择、数据目录、组件大小、迁移、卸载和已知限制；提交 `docs: document Windows desktop installation`。

## 最终验证命令

```powershell
pwsh -NoProfile -File scripts/test.ps1
Push-Location desktop
npm test -- --run
npm run typecheck
Pop-Location
pwsh -NoProfile -File scripts/test-desktop.ps1
git diff --check
git status --short
```

预期结果：后端、前端、桌面端和运行目录测试全部通过；前端与 Electron 编译成功；后端打包健康检查成功；NSIS 安装包存在且资源清单无隐私数据。真实安装、扫码、旧数据和卸载结果单独记录，未执行的大型组件下载保持“等待用户批准”。

## 自检结果

- 规格中的 Electron、动态回环端口、单实例、后台进程、首次设置、外部数据目录、独立 ASR/LLM 模式、safeStorage、按需组件、续传校验、托盘、迁移、NSIS、卸载保留数据和实际验收均有对应任务。
- 基础安装包不包含本地 AI 和浏览器大组件；API 用户可直接使用基础软件。本地组件使用固定官方来源和版本清单，不依赖当前仓库尚不存在的发布服务器。
- 后续任务使用的 `DesktopConfig`、`BackendSupervisor`、preload API、组件清单和迁移接口均在前置任务中定义，命名一致。
- 计划不包含自动更新、代码签名购买、macOS/Linux、多人账号或云部署。
