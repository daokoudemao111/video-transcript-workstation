# AI 分段生成与抖音 Fake-IP 兼容实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让优化稿三部分可靠、完整地生成，并让代理 Fake-IP 环境中的可信抖音 CDN 媒体能够在保留 SSRF 防护的前提下下载。

**Architecture:** 将在线优化客户端拆成按 section 请求和校验，服务层组合 summary、chapters、article 并只在全部成功后原子保存。下载信息安全校验继续拒绝所有普通私网地址，只由 Douyin 调用方为明确 CDN 后缀启用 `198.18.0.0/15` 例外，同时修正错误分类优先级。

**Tech Stack:** Python 3.11、FastAPI、httpx、SQLAlchemy、pytest、Vue 3、TypeScript、Vitest、Electron、PyInstaller、electron-builder。

## Global Constraints

- 所有修改保留在 `codex/deepseek-api-compatibility`；不合并 main，不推送 GitHub。
- 不裁剪 ASR，不记录 API Key、Cookie、签名媒体 URL或模型原始响应。
- AI 三部分全部成功后才写数据库；失败不覆盖旧稿、不保存半成品。
- Fake-IP 例外只能用于可信抖音媒体 CDN 的 `198.18.0.0/15`；其他私网、环回、本地和未知域名继续拒绝。
- 完成后生成 `视频文字稿工作台-0.1.0-localfix7-x64.exe`，由用户人工验收真实 API 和抖音流程。

---

### Task 1: AI 单部分请求与严格解析

**Files:**
- Modify: `backend/app/optimization/client.py`
- Modify: `backend/tests/optimization/test_client.py`

**Interfaces:**
- Consumes: `OnlineOptimizationClient._post()`、Responses/Chat Completions 兼容层。
- Produces: `generate_summary(prompt) -> str`、`generate_chapters(prompt) -> tuple[OptimizationChapter, ...]`、`generate_article(prompt) -> str`，每个方法内部最多两次完整重试。

- [ ] **Step 1: 写失败测试**：分别断言三种 section 使用各自 JSON schema；summary 第一次空响应时只重试 summary；章节缺字段时报“章节生成”；article 占位文本被拒绝；重试 prompt 包含完整原始 ASR 且不包含第一次响应。
- [ ] **Step 2: 运行聚焦测试确认 RED**：`scripts/test-backend.ps1 backend/tests/optimization/test_client.py`，预期新接口不存在或请求结构仍为整份 JSON。
- [ ] **Step 3: 实现最小 section 请求器**：为三种 section 建立 schema、prompt 示例、解析器和一次重试；传输/鉴权错误不盲目重试，空壳、JSON、结构与占位质量错误允许一次重试。
- [ ] **Step 4: 运行聚焦测试确认 GREEN**：同 Step 2，预期全部通过。

### Task 2: 服务层组合、分块和原子保存

**Files:**
- Modify: `backend/app/optimization/service.py`
- Modify: `backend/tests/optimization/test_service.py`
- Modify: `backend/app/optimization/client.py`（保留兼容 `generate` 或更新协议）

**Interfaces:**
- Consumes: Task 1 的三个 section 方法及 `TranscriptRepository.save_optimization()`。
- Produces: 完整 `OptimizationResult`；多块 summary 全局合成、chapters 展平、article 拼接。

- [ ] **Step 1: 写失败测试**：单块严格调用三部分；article 首次失败时 summary/chapters 不重复；任一部分最终失败时 repository 未保存；多块章节按绝对时间合并且只在最终完整校验后保存。
- [ ] **Step 2: 运行 service 测试确认 RED**：`scripts/test-backend.ps1 backend/tests/optimization/test_service.py`。
- [ ] **Step 3: 实现组合流程**：每块分别请求三部分；错误增加安全 section 前缀；多块只额外生成全局 summary；最终校验后一次保存。
- [ ] **Step 4: 运行 client/service 测试确认 GREEN**：`scripts/test-backend.ps1 backend/tests/optimization/test_client.py backend/tests/optimization/test_service.py`。

### Task 3: 抖音 Fake-IP 窄范围兼容

**Files:**
- Modify: `backend/app/platforms/download_info.py`
- Modify: `backend/app/media/douyin_download.py`
- Modify: `backend/tests/media/test_douyin_download.py`
- Modify: `backend/tests/platforms/test_security.py`

**Interfaces:**
- Consumes: `resolve_public_url(..., trusted_fake_ip_domains=...)` 已有安全机制。
- Produces: `temporary_download_info(..., trusted_fake_ip_domains=())`；Douyin 调用传入最小 CDN 后缀集合。

- [ ] **Step 1: 写失败测试**：可信抖音 CDN 解析到 `198.18.x.x` 可进入临时 info；未知域名、相似后缀、`127.0.0.1`、`10.0.0.0/8` 仍拒绝；非 Douyin 调用默认拒绝 Fake-IP。
- [ ] **Step 2: 运行安全/下载测试确认 RED**：`scripts/test-backend.ps1 backend/tests/platforms/test_security.py backend/tests/media/test_douyin_download.py`。
- [ ] **Step 3: 实现调用方限定的 Fake-IP 例外**：参数透传给 `resolve_public_url`；Douyin 仅配置已确认媒体 CDN 根域；不改变全局默认。
- [ ] **Step 4: 运行测试确认 GREEN**：同 Step 2。

### Task 4: 403 与 Cookie 刷新分类

**Files:**
- Modify: `backend/app/platforms/runtime.py`
- Modify: `backend/tests/platforms/test_runtime.py`
- Modify: `backend/tests/platforms/test_douyin_recovery.py`

**Interfaces:**
- Consumes: yt-dlp 脱敏前 stderr。
- Produces: `_classify_resolver_error()` 在 `403 + Fresh cookies` 时返回 `session_refresh`，普通 403 才返回 `access_denied`。

- [ ] **Step 1: 写失败测试**：组合错误优先归类 session_refresh；纯 403 仍是 access_denied；private/not-found、验证码和限流行为保持。
- [ ] **Step 2: 运行分类测试确认 RED**：`scripts/test-backend.ps1 backend/tests/platforms/test_runtime.py backend/tests/platforms/test_douyin_recovery.py`。
- [ ] **Step 3: 调整最小分类顺序**：Cookie 刷新标志移到普通 403 之前，不扩展原始错误对外暴露。
- [ ] **Step 4: 运行分类与下载恢复测试确认 GREEN**。

### Task 5: 文档、审查、完整验证与 localfix7

**Files:**
- Modify: `docs/technical-reference/2026-09-07-ai-section-generation-and-douyin-fake-ip/implementation-plan.md`
- Create: `docs/technical-reference/2026-09-07-ai-section-generation-and-douyin-fake-ip/verification.md`

**Interfaces:**
- Consumes: Tasks 1–4 的代码与测试结果。
- Produces: 当前分支提交、本地安装包和可复查验证记录。

- [ ] **Step 1: 完整验证**：运行后端全量 pytest、Ruff、前端 Vitest/build、桌面 typecheck；如统一脚本受宿主运行时门禁影响，记录原始门禁结果并分别运行等价业务检查。
- [ ] **Step 2: 独立代码审查**：处理所有 Critical/Important 发现，再重新运行受影响测试。
- [ ] **Step 3: 构建桌面包**：运行 `scripts/build-desktop.ps1` 和 electron-builder，输出 localfix7，拒绝覆盖已有同名文件。
- [ ] **Step 4: 校验交付物**：运行 `scripts/test-desktop.ps1`，比较安装包复制哈希及包内 backend/frontend 与本次构建产物。
- [ ] **Step 5: 写验证记录并提交**：记录真实通过项、环境限制、SHA-256 和人工验收步骤；提交当前测试分支，不合并、不推送。
