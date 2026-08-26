# 平台会话、收藏夹与工作台改进实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不绕过平台权限的前提下，为本机视频文字稿应用加入官方扫码登录、收藏夹批量导入，并完成任务分页、删除、封面、独立详情页和一键复制。

**Architecture:** 使用 Playwright 持久化浏览器资料管理 B站和抖音独立会话；平台适配器负责登录状态、收藏夹、字幕后备读取和带会话解析。任务 API 改为服务器分页，删除服务负责数据库级联和 `.runtime` 内文件回收，Vue 使用应用内路由式详情视图保存列表上下文。

**Tech Stack:** Python 3.11、FastAPI、SQLAlchemy、SQLite、Playwright、yt-dlp、Vue 3、TypeScript、Vite、Vitest、pytest。

## Global Constraints

- 所有浏览器资料、Cookie 临时文件、媒体、数据库和缓存必须位于项目 `.runtime`，不得写入 C 盘大文件目录。
- 只使用用户本人通过平台官方页面完成的登录会话；不收集密码，不绕过验证码、访问控制或平台安全验证。
- 平台代码只能通过 `BilibiliAdapter` 和 `DouyinAdapter` 暴露，不能耦合 ASR 或文稿整理。
- API Key、Cookie、授权头不进入日志、Git 或前端响应。
- 完整音频仍始终执行 ASR；平台字幕只是参考来源。
- 新功能必须先有失败测试；每批结束运行对应测试和回归测试后提交。

## 文件地图

- `backend/app/platforms/session.py`：平台会话接口、Playwright 持久化资料和状态类型。
- `backend/app/platforms/collections.py`：收藏夹/收藏视频通用数据类型和协议。
- `backend/app/platforms/bilibili.py`：B站登录检测、播放器字幕后备和收藏夹实现。
- `backend/app/platforms/douyin.py`：抖音带会话解析、登录检测和收藏页实现。
- `backend/app/platforms/runtime.py`：yt-dlp Cookie 注入与敏感信息边界。
- `backend/app/main.py`：会话、收藏夹、导入、分页任务和删除 API。
- `backend/app/tasks/repository.py`、`backend/app/tasks/deletion.py`：分页查询和彻底删除事务。
- `backend/app/db/models/*`、`backend/migrations/versions/*`：必要的收藏夹、会话和级联数据结构。
- `backend/tests/platforms/*`、`backend/tests/tasks/*`、`backend/tests/test_task_api.py`：后端测试。
- `frontend/src/api.ts`：新增 API 类型和调用函数。
- `frontend/src/App.vue`、`frontend/src/components/PlatformSessions.vue`、`frontend/src/components/CollectionBrowser.vue`、`frontend/src/components/TranscriptPanel.vue`：工作台、登录收藏夹和复制交互。
- `frontend/src/router.ts`：应用内任务详情路径与列表上下文。
- `frontend/src/*.test.ts`：前端行为测试。

## 批次 1：浏览器会话基础设施

**Files:** 创建 `backend/app/platforms/session.py`、`backend/tests/platforms/test_session.py`；修改 `backend/app/core/paths.py`、`.gitignore`、`pyproject.toml`（仅在缺少 Playwright 时添加已批准依赖）。

**Interfaces:** `SessionStatus = Literal["logged_out", "logging_in", "logged_in", "expired", "verification_required"]`；`PlatformSessionManager.login(platform) -> None`；`status(platform) -> SessionStatus`；`cookies(platform) -> tuple[dict[str, str], ...]`；`close() -> None`。

- [ ] 写测试：资料目录必须是 `.runtime/browsers/{platform}`；状态不返回 Cookie；Cookie 导出不会出现在日志；重复登录调用复用同一上下文。
- [ ] 运行 `pytest backend/tests/platforms/test_session.py -v`，确认因模块/接口不存在而失败。
- [ ] 实现 Playwright `launch_persistent_context` 封装，使用项目 `.runtime/browsers`，登录页由平台配置提供；所有状态检测使用页面 DOM/官方页面结果。
- [ ] 重新运行单测并执行 `pytest backend/tests/platforms backend/tests/test_config.py -q`。
- [ ] 提交 `feat: add persistent platform sessions`。

## 批次 2：抖音带会话解析与 B站字幕后备

**Files:** 修改 `backend/app/platforms/runtime.py`、`backend/app/platforms/douyin.py`、`backend/app/platforms/bilibili.py`、`backend/app/platforms/payloads.py`；创建 `backend/tests/platforms/test_authenticated_parsing.py`。

**Interfaces:** `YtDlpMetadataResolver.extract(url, cookies=())`；`BilibiliAdapter.fetch_subtitles(..., session=...)`；`DouyinAdapter.resolve_video(..., session=...)`；错误继续使用现有 `PlatformError` 子类。

- [ ] 写失败测试：抖音解析命令包含仅来自会话的 Cookie；Cookie/验证码错误分类且敏感值不在错误文本；B站通用字幕为空时播放器后备返回时间轴段落。
- [ ] 运行对应 pytest，确认失败。
- [ ] 实现临时 Cookie 文件写入 `.runtime/temp`、调用结束立即删除；B站按 aid/cid 请求官方播放器字幕接口并规范化 JSON/VTT；不改变完整 ASR 流程。
- [ ] 运行平台测试和现有融合/流水线测试；提交 `fix: use authenticated platform parsing`。

## 批次 3：收藏夹适配器与导入 API

**Files:** 创建 `backend/app/platforms/collections.py`、`backend/app/collections/service.py`、测试文件；修改两平台适配器、`backend/app/main.py`、`backend/app/tasks/catalog.py`。

**Interfaces:** `CollectionSummary(id, name, count)`；`CollectionVideo(platform, video_id, title, url, cover_url, duration_seconds)`；适配器 `list_collections(session)`、`list_collection_videos(collection_id, page, page_size, session)`；`POST /api/collections/import` 返回 `created`, `existing`, `failed`。

- [ ] 写失败测试：分页收藏夹、节流回调、登录失效/验证码停止、平台+视频 ID 去重和部分失败不阻塞其他视频。
- [ ] 运行收藏夹测试确认失败。
- [ ] B站使用登录后官方页面/API；抖音使用真实 Playwright 收藏页读取用户可见卡片；请求间隔由设置控制；导入复用 `VideoImportService`。
- [ ] 运行全部后端测试；提交 `feat: import authenticated collections`。

## 批次 4：任务服务器分页、封面和彻底删除

**Files:** 修改 `backend/app/tasks/repository.py`、`backend/app/main.py`、数据库模型；创建 `backend/app/tasks/deletion.py`、迁移和 `backend/tests/tasks/test_deletion.py`。

**Interfaces:** `TaskRepository.list_page(page, page_size, status=None, query=None) -> TaskPage`；`DELETE /api/tasks/{id}`；任务 JSON 增加 `cover_url`，列表返回 `items/page/page_size/total/total_pages`。

- [ ] 写失败测试：分页边界、筛选搜索、封面返回；只有 `CANCELLED` 可删除；项目外路径拒绝；数据库失败恢复临时回收目录。
- [ ] 运行测试确认失败。
- [ ] 实现 SQLAlchemy 分页查询；删除前收集并校验 `.runtime` 路径，移动到任务临时回收目录，事务成功后清理，失败恢复；保持外键级联和孤儿视频清理。
- [ ] 运行 `pytest backend -q` 和数据库迁移测试；提交 `feat: paginate and delete cancelled tasks`。

## 批次 5：前端登录、收藏夹和任务列表

**Files:** 创建 `frontend/src/components/PlatformSessions.vue`、`frontend/src/components/CollectionBrowser.vue`；修改 `frontend/src/api.ts`、`frontend/src/App.vue`、`frontend/src/styles.css`；测试对应组件和 `App.test.ts`。

**Interfaces:** API 函数 `listPlatformSessions`、`startPlatformLogin`、`checkPlatformSession`、`listCollections`、`listCollectionVideos`、`importCollectionVideos`、`deleteTask`；页面每页固定 `page_size=10`。

- [ ] 写失败测试：登录按钮调用并显示状态；收藏夹分页选择并导入；任务封面/占位图；取消任务删除确认；换页清空勾选。
- [ ] 运行 `npm test -- --run` 观察失败。
- [ ] 实现左侧账号与收藏夹区域、列表分页控件、封面、删除按钮和明确错误提示；保留已有批量开始/暂停/取消。
- [ ] 运行 `npm test -- --run`、`npm run build`；提交 `feat: add session collection and task list UI`。

## 批次 6：独立详情页和一键复制

**Files:** 创建 `frontend/src/router.ts`、`frontend/src/views/TaskDetailView.vue`；修改 `frontend/src/App.vue`、`frontend/src/components/TranscriptPanel.vue`、样式和测试。

**Interfaces:** 路由 `/tasks/:id`；`TaskDetailView` 接收任务 ID并提供返回回调；`TranscriptPanel` 为平台字幕、ASR、融合稿、优化稿均提供 `copyText` 事件和成功/失败状态。

- [ ] 写失败测试：点击已完成任务进入 `/tasks/{id}`；返回恢复搜索、筛选和页码；四个稿件复制正确文本；优化稿复制未保存编辑内容。
- [ ] 运行前端测试确认失败。
- [ ] 实现应用内全屏详情视图，不开新标签；使用 `navigator.clipboard.writeText`，失败时给出提示；不改动稿件数据流。
- [ ] 运行前端全量测试和构建；提交 `feat: add task detail view and copy actions`。

## 批次 7：集成回归与实际扫码验证

**Files:** 修改 `README.md`、启动/预检脚本和相关测试文档；不把真实会话资料加入 Git。

- [ ] 运行后端 `pytest backend -q`、前端 `npm test -- --run`、`npm run build`、Ruff、运行时 E 盘存储测试。
- [ ] 启动本地前后端，确认健康检查和登录按钮能打开官方页面。
- [ ] 用户手动扫码登录 B站和抖音；检查状态变为已登录，读取至少一个收藏夹并选择视频导入。
- [ ] 实测一个抖音链接和一个带平台字幕的 B站链接；记录真实结果和平台限制，不绕过验证码。
- [ ] 更新 README 的扫码登录、收藏夹导入、删除规则和已知限制；提交 `docs: document authenticated collection workflow`。

## 自检结果

- 规格中的会话目录、平台适配器边界、Cookie 脱敏、字幕后备、收藏夹分页/节流、去重、任务分页/封面/删除、独立详情页、一键复制和实测均有对应批次。
- 计划中的接口均已定义；所有后续批次使用的接口在前置批次中明确。
- 每个批次都先写失败测试，再实现，再运行对应测试和回归测试；真实扫码验证单独保留给最后批次。
