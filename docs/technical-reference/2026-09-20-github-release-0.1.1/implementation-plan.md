# GitHub 0.1.1 Release Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将已验证的本地修复统一标记为 0.1.1，生成并验证正式 Windows x64 安装包，然后发布 GitHub `v0.1.1` Release。

**Architecture:** 版本号由 Python 包、健康检查响应、前端和 Electron 清单共同维护，发布前通过显式一致性检查防止某一层遗漏。构建阶段沿用项目现有 PowerShell 脚本，产物通过桌面端自检后才允许创建标签和 Release；GitHub 发布采用草稿核对再公开的两阶段流程。

**Tech Stack:** Python 3.11、Flask、pytest、Ruff、TypeScript、React/Vite、Electron、Vitest、PowerShell、Git、GitHub CLI。

## Global Constraints

- 发布版本固定为 `0.1.1`，Git 标签固定为 `v0.1.1`。
- 正式安装包名称固定为 `视频文字稿工作台-0.1.1-x64.exe`。
- GitHub 线上资产名称固定为 `video-transcript-workstation-0.1.1-x64.exe`，避免 GitHub 剥除中文前缀后形成不完整名称。
- GitHub Release 标题固定为 `0.1.1`。
- Release 只手动上传一个 Windows x64 安装包；GitHub 自动源代码归档不受影响。
- 不上传 `.blockmap`、`builder-debug.yml`、截图、日志或其他调试文件。
- 不提交 `clash_stderr.txt`、`clash_stdout.txt`、`flask_demo/` 等本地无关文件。
- 不修改或覆盖既有 `v0.1.0` 标签和 Release。
- 所有测试、构建和安装包自检成功之前，不创建或推送 `v0.1.1` 标签。
- GitHub 访问令牌不得写入命令、文件、提交或日志。

---

## File Map

- `backend/tests/test_health.py`: 定义健康检查公开版本的预期值。
- `backend/app/__init__.py`: 后端运行时版本来源。
- `pyproject.toml`: Python 项目发布版本。
- `desktop/package.json`: Electron 应用及安装包版本来源。
- `desktop/package-lock.json`: Electron 锁文件中的根项目版本。
- `frontend/package.json`: 前端项目版本。
- `frontend/package-lock.json`: 前端锁文件中的根项目版本。
- `README.md`: 用户可见的正式安装包路径示例。
- `docs/technical-reference/2026-09-20-github-release-0.1.1/release-notes.md`: GitHub Release 正文。
- `docs/technical-reference/2026-09-20-github-release-0.1.1/verification.md`: 发布验证结果、提交、标签、产物大小和 SHA256。
- `.runtime/build/release/视频文字稿工作台-0.1.1-x64.exe`: 唯一手动上传的 Release 资产，不提交到 Git。

### Task 1: 以失败测试驱动后端版本升级

**Files:**
- Modify: `backend/tests/test_health.py:27`
- Modify: `backend/app/__init__.py:3`
- Modify: `pyproject.toml:3`

**Interfaces:**
- Consumes: `GET /health` 返回包含字符串字段 `version` 的 JSON。
- Produces: Python 项目元数据与运行时健康检查均报告 `0.1.1`。

- [ ] **Step 1: 先更新健康检查测试预期**

将断言改为：

```python
assert body["version"] == "0.1.1"
```

- [ ] **Step 2: 运行单测并确认版本不匹配**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/test_health.py -q
```

Expected: FAIL，实际版本为 `0.1.0`，预期为 `0.1.1`。

- [ ] **Step 3: 更新 Python 项目与运行时版本**

`backend/app/__init__.py`：

```python
__version__ = "0.1.1"
```

`pyproject.toml`：

```toml
version = "0.1.1"
```

- [ ] **Step 4: 重新运行健康检查测试**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/test_health.py -q
```

Expected: 测试全部 PASS。

- [ ] **Step 5: 提交后端版本升级**

```powershell
git add -- pyproject.toml backend/app/__init__.py backend/tests/test_health.py
git commit -m "chore: bump backend version to 0.1.1"
```

### Task 2: 同步桌面端、前端和文档版本

**Files:**
- Modify: `desktop/package.json:3`
- Modify: `desktop/package-lock.json:3,9`
- Modify: `frontend/package.json:4`
- Modify: `frontend/package-lock.json:3,9`
- Modify: `README.md:20`

**Interfaces:**
- Consumes: Task 1 产生的统一版本 `0.1.1`。
- Produces: Electron 打包器生成 `视频文字稿工作台-0.1.1-x64.exe`，所有根项目清单和 README 使用同一版本。

- [ ] **Step 1: 更新两个 npm 项目的根版本字段**

在 `desktop/package.json`、`desktop/package-lock.json`、`frontend/package.json` 和 `frontend/package-lock.json` 的根项目版本字段使用：

```json
"version": "0.1.1"
```

只修改两个 lock 文件顶部及 `packages[""]` 的版本，不改动 `cross-dirname`、`fs-extra`、`universalify`、`yocto-queue` 等依赖版本。

- [ ] **Step 2: 更新 README 的正式安装包路径**

```text
.runtime\build\release\视频文字稿工作台-0.1.1-x64.exe
```

- [ ] **Step 3: 运行精确版本一致性检查**

Run:

```powershell
$desktop = Get-Content -Raw desktop/package.json | ConvertFrom-Json -AsHashtable
$desktopLock = Get-Content -Raw desktop/package-lock.json | ConvertFrom-Json -AsHashtable
$frontend = Get-Content -Raw frontend/package.json | ConvertFrom-Json -AsHashtable
$frontendLock = Get-Content -Raw frontend/package-lock.json | ConvertFrom-Json -AsHashtable
@($desktop.version, $desktopLock.version, $desktopLock.packages[''].version, $frontend.version, $frontendLock.version, $frontendLock.packages[''].version) | ForEach-Object { if ($_ -ne '0.1.1') { throw "version mismatch: $_" } }
rg -n '视频文字稿工作台-0\.1\.0-x64\.exe' README.md
```

Expected: PowerShell 不抛出异常；`rg` 不返回旧安装包名称。

- [ ] **Step 4: 确认依赖版本没有被误改**

Run:

```powershell
git diff -- desktop/package-lock.json frontend/package-lock.json
```

Expected: 每个 lock 文件只显示两个根版本字段从 `0.1.0` 变为 `0.1.1`。

- [ ] **Step 5: 提交客户端与文档版本升级**

```powershell
git add -- desktop/package.json desktop/package-lock.json frontend/package.json frontend/package-lock.json README.md
git commit -m "chore: bump desktop release to 0.1.1"
```

### Task 3: 编写发布说明并完成源码验证

**Files:**
- Create: `docs/technical-reference/2026-09-20-github-release-0.1.1/release-notes.md`

**Interfaces:**
- Consumes: 已确认的 0.1.1 发布设计和 Task 1-2 的版本提交。
- Produces: 可直接传给 `gh release create --notes-file` 的中文发布说明。

- [ ] **Step 1: 写入正式 Release 正文**

```markdown
# 视频文字稿工作台 0.1.1

本版本集中修复近期发现的稳定性与兼容性问题。

## 主要修复

- 改善 DeepSeek 文稿优化接口兼容性，增强无效响应、空内容和长文稿分段结果的校验与恢复。
- 修复任务进度可能停留在 2% 或 10% 的相关流程问题，改善暂停、继续、重试和主界面状态同步。
- 增强视频元数据和媒体下载的超时、重试、恢复机制及错误提示。
- 改善抖音登录检查、收藏夹读取、深分页封面加载和部分媒体地址处理。
- 修复若干桌面安装版运行与接口调用问题。

## 下载

请下载 `视频文字稿工作台-0.1.1-x64.exe`。

## 说明

平台登录、地区限制、视频权限或平台风控仍可能影响个别视频的访问和下载。
```

- [ ] **Step 2: 运行后端完整测试**

Run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/test-backend.ps1
```

Expected: pytest 全部 PASS。

- [ ] **Step 3: 运行 Ruff**

Run:

```powershell
.\.venv\Scripts\ruff.exe check --no-cache backend
```

Expected: `All checks passed!`。

- [ ] **Step 4: 运行前端测试与生产构建**

Run:

```powershell
npm --prefix frontend test -- --run
npm --prefix frontend run build
```

Expected: Vitest 全部 PASS；Vite build 成功。

- [ ] **Step 5: 运行桌面端测试与类型检查**

Run:

```powershell
npm --prefix desktop test -- --run
npm --prefix desktop run typecheck
```

Expected: Vitest 全部 PASS；TypeScript 无类型错误。

- [ ] **Step 6: 提交发布说明**

```powershell
git add -- docs/technical-reference/2026-09-20-github-release-0.1.1/release-notes.md
git commit -m "docs: add 0.1.1 release notes"
```

### Task 4: 构建并验证正式安装包

**Files:**
- Create: `.runtime/build/release/视频文字稿工作台-0.1.1-x64.exe`
- Create: `docs/technical-reference/2026-09-20-github-release-0.1.1/verification.md`

**Interfaces:**
- Consumes: `desktop/package.json` 的 `0.1.1` 版本和通过测试的源代码。
- Produces: 可发布的 Windows x64 安装包、字节大小和 SHA256 校验值。

- [ ] **Step 1: 构建正式安装包**

Run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/build-desktop.ps1 -Installer
```

Expected: 命令成功，并生成 `.runtime\build\release\视频文字稿工作台-0.1.1-x64.exe`。

- [ ] **Step 2: 运行安装包自检**

Run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/test-desktop.ps1
```

Expected: 所有桌面端运行时和安装包检查 PASS。

- [ ] **Step 3: 记录文件属性与哈希**

Run:

```powershell
$installer = Get-Item -LiteralPath '.runtime\build\release\视频文字稿工作台-0.1.1-x64.exe'
$hash = Get-FileHash -Algorithm SHA256 -LiteralPath $installer.FullName
$installer | Select-Object FullName, Length, LastWriteTime
$hash | Select-Object Algorithm, Hash, Path
```

Expected: 文件大小大于 0，哈希为 64 位十六进制 SHA256。

- [ ] **Step 4: 写入验证记录**

创建标题为“0.1.1 发布验证”的 Markdown 文档，并逐行记录 `git rev-parse HEAD` 的完整提交值、三个测试套件各自的实际通过数量、Ruff 结果、前端构建结果、类型检查结果、安装包自检结果、安装包名称、实际字节数和完整 SHA256。每一项必须复制本轮命令的真实输出，不能使用估算值或示例值。

- [ ] **Step 5: 提交验证记录**

```powershell
git add -- docs/technical-reference/2026-09-20-github-release-0.1.1/verification.md
git commit -m "docs: record 0.1.1 release verification"
```

### Task 5: 核对远程状态并发布 GitHub Release

**Files:**
- Read: `docs/technical-reference/2026-09-20-github-release-0.1.1/release-notes.md`
- Read: `docs/technical-reference/2026-09-20-github-release-0.1.1/verification.md`
- Upload: `.runtime/build/release/视频文字稿工作台-0.1.1-x64.exe`

**Interfaces:**
- Consumes: 通过验证的 `main` HEAD、Release 正文和正式安装包。
- Produces: GitHub 上的 `main`、`v0.1.1` 标签和公开的 `0.1.1` Release。

- [ ] **Step 1: 确认本地提交范围与工作区安全**

Run:

```powershell
git status --short --branch
git log --oneline origin/main..main
git diff --check origin/main..main
```

Expected: 只允许已知的本地无关未跟踪文件；待推送提交中不包含日志、`flask_demo/` 或构建产物；diff check 无错误。

- [ ] **Step 2: 完成 GitHub CLI 授权**

Run:

```powershell
gh auth status
gh auth login --web
gh auth status
```

Expected: 最终状态显示已登录 `github.com`，且账号有该仓库写权限。若第一条命令已经显示有效登录，可跳过中间的登录命令。

- [ ] **Step 3: 获取远程状态并检查版本冲突**

Run:

```powershell
git fetch origin --prune --tags
git rev-list --left-right --count origin/main...main
git tag --list v0.1.1
gh release view v0.1.1
```

Expected: `origin/main` 不含本地缺失提交；本地和远程均不存在冲突的 `v0.1.1`。`gh release view` 应报告该 Release 不存在；若已经存在则停止发布并核查。

- [ ] **Step 4: 推送 main 并创建带说明标签**

Run:

```powershell
git push origin main
git tag -a v0.1.1 -m "视频文字稿工作台 0.1.1"
git push origin v0.1.1
```

Expected: `main` 和 `v0.1.1` 均成功推送，标签指向当前已验证提交。

- [ ] **Step 5: 创建只含安装包的草稿 Release**

Run:

```powershell
gh release create v0.1.1 '.runtime\build\release\视频文字稿工作台-0.1.1-x64.exe' --title '0.1.1' --notes-file 'docs\technical-reference\2026-09-20-github-release-0.1.1\release-notes.md' --draft --verify-tag
```

GitHub 上传完成后读取资产 ID，并将线上名称规范化：

```powershell
$assetId = gh release view v0.1.1 --json assets --jq '.assets[0].id'
gh api --method PATCH "repos/daokoudemao111/video-transcript-workstation/releases/assets/$assetId" -f name='video-transcript-workstation-0.1.1-x64.exe'
```

Expected: 创建草稿成功，手动上传资产只有 `video-transcript-workstation-0.1.1-x64.exe`；资产内容和 SHA256 不变。

- [ ] **Step 6: 核对草稿 Release**

Run:

```powershell
gh release view v0.1.1 --json name,tagName,isDraft,isPrerelease,url,assets
```

Expected: `name` 为 `0.1.1`，`tagName` 为 `v0.1.1`，`isDraft` 为 `true`，`isPrerelease` 为 `false`，资产数组只有一个安装包且大小与 `verification.md` 一致。

- [ ] **Step 7: 正式发布并最终核验**

Run:

```powershell
gh release edit v0.1.1 --draft=false
gh release view v0.1.1 --json name,tagName,isDraft,isPrerelease,url,assets
git status --short --branch
```

Expected: `isDraft` 为 `false`；Release URL 可访问；资产仍只有一个；本地 `main` 与 `origin/main` 同步，已知无关未跟踪文件未被提交。

### Task 6: 收尾记录

**Files:**
- Modify: `docs/technical-reference/2026-09-20-github-release-0.1.1/verification.md`

**Interfaces:**
- Consumes: 已公开 Release 的 URL 与最终标签提交。
- Produces: 可供未来维护者追溯的完整发布记录。

- [ ] **Step 1: 在验证记录追加发布结果**

追加“GitHub 发布结果”小节，记录固定标签 `v0.1.1`、`git rev-list -n 1 v0.1.1` 返回的完整提交、`gh release view v0.1.1 --json url --jq .url` 返回的真实 URL，以及手动上传资产数量 `1`。

- [ ] **Step 2: 提交并推送最终记录**

```powershell
git add -- docs/technical-reference/2026-09-20-github-release-0.1.1/verification.md
git commit -m "docs: record published 0.1.1 release"
git push origin main
```

Expected: 最终记录进入 GitHub `main`。标签继续指向发布时已验证的提交；收尾文档提交位于标签之后，这是预期行为。
