# B站与抖音平台适配器实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用统一、可替换且可离线测试的协议识别B站/抖音链接，并把解析器结果转换为标准视频、字幕和媒体描述。

**Architecture:** `platforms/base.py` 只定义标准数据和协议；两个平台模块各自拥有URL规则和字段映射。外部解析通过注入的 `MetadataResolver`/`SubtitleFetcher` 协议完成，首版测试使用固定样本，后续接入yt-dlp不改变领域接口。短链跳转在共享安全模块中限制次数并拒绝环回、本机和私网目标。

**Tech Stack:** Python 3.11、标准库 `urllib.parse`/`ipaddress`、Pydantic dataclass、pytest；不新增依赖。

## Global Constraints

- 平台模块不得导入ASR、融合、整理或任务执行实现。
- 只处理用户有权访问的内容；登录失效、权限不足、验证码和风控转成可操作错误，不得绕过。
- 固定响应样本离线测试；本批不访问真实B站/抖音、不安装yt-dlp或Playwright。
- 所有短链最多跳转3次；环回、本机、链路本地和私网IP必须拒绝。
- 核心逻辑测试先失败后实现。

### Task 1: 统一协议、描述对象与注册表

**Files:** `backend/app/platforms/base.py`, `registry.py`, `errors.py`, `backend/tests/platforms/test_registry.py`。

- [ ] 测试标准 `VideoDescriptor`、`SubtitleDocument`、`MediaDescriptor` 与适配器选择。
- [ ] 确认模块缺失失败。
- [ ] 实现最小协议、不可变数据类、错误分类和注册表。
- [ ] 运行测试并提交 `feat: add platform adapter contracts`。

### Task 2: 平台URL识别与规范化

**Files:** `backend/app/platforms/bilibili.py`, `douyin.py`, `backend/tests/platforms/test_urls.py`。

- [ ] 测试B站BV/av链接、b23短链、抖音video/share/短链及不支持域名。
- [ ] 实现 `can_handle`、`normalize_url`、`extract_video_id`；长链移除查询和片段，短链保留安全路径。
- [ ] 运行测试并提交 `feat: recognize bilibili and douyin urls`。

### Task 3: 固定解析样本映射

**Files:** `backend/tests/platforms/fixtures/*.json`, `test_payloads.py`, 修改两个适配器。

- [ ] 用注入的假解析器测试标题、作者、封面、时长、字幕时间轴、格式选择和缺失字段。
- [ ] 实现 `resolve_video`、`fetch_subtitles`、`resolve_media`，平台字段不得泄漏到标准对象。
- [ ] 将权限、登录、验证码、限流和不存在映射为 `PlatformError` 子类。
- [ ] 运行测试并提交 `feat: map platform metadata and subtitles`。

### Task 4: 短链安全和综合验证

**Files:** `backend/app/platforms/security.py`, `backend/tests/platforms/test_security.py`, `README.md`。

- [ ] 测试私网IP、localhost、DNS解析到私网、超过3次跳转均被拒绝。
- [ ] 实现可注入DNS解析器的目标验证和受限跳转器。
- [ ] README明确本批仅离线样本验证，尚未真实访问平台。
- [ ] 运行完整项目检查并提交 `test: verify platform adapter isolation`。
