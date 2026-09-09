# AI 分段生成与抖音 Fake-IP 兼容验证记录

验证日期：2026-09-09  
分支：`codex/deepseek-api-compatibility`  
实现范围：`f26c26f..635921d`

## 实现结果

- AI 优化稿的内容总结、章节和整理正文改为独立请求、独立校验与有限重试；不裁剪原始 ASR。
- 任一部分失败均不写数据库，不覆盖已有优化稿；章节为空时客户端会重试，服务层同时按每个分块拒绝空章节。
- 多分块任务只有全部分块三部分成功后才进行合并并一次保存。
- 抖音下载仅对 `douyinvod.com` 本域或子域解析出的 `198.18.0.0/15` Clash Fake-IP 开放窄例外；其他私网、本地、相似后缀及非抖音调用仍拒绝。
- `HTTP 403` 同时包含 `Fresh cookies`/`cookies are needed` 时归类为会话刷新；普通 403、验证码、私有视频、限流和超时保持原分类，恢复流程仍最多三次。

## 自动验证

- 后端全量：`scripts/test-backend.ps1`，Python 3.11.15，`480 passed in 26.41s`。
- Python 静态检查：`.venv\\Scripts\\ruff.exe check --no-cache backend`，`All checks passed!`。
- 前端测试：`frontend/npm test`，8 个测试文件、79 项测试全部通过。
- 前端生产构建：`frontend/npm run build`，Vite 构建成功。
- 桌面类型检查：`desktop/npm run typecheck`，通过。
- 最终独立代码审查：`f26c26f..635921d`，Critical/Important/Minor 均无，Approved；审查相关测试 119 项通过。
- 桌面构建：`scripts/build-desktop.ps1` 与 electron-builder 均退出码 0。
- 桌面包自检：`scripts/test-desktop.ps1 -ReleaseRoot <worktree release>`，退出码 0。
- 包内后端：构建文件与 `win-unpacked/resources/backend/video-transcript-backend.exe` 大小、SHA-256 一致。
- 包内前端：构建目录与 `win-unpacked/resources/frontend` 均为 3 个文件，逐文件 SHA-256 不一致数为 0。

## 统一脚本的宿主环境门禁

`scripts/test.ps1` 在进入业务测试前由运行时门禁退出，原始问题如下：

- 固定运行时文件计数期望 26847，实际 26850。
- 系统默认现有 Python 为 3.12.7，而门禁要求 3.11；本项目 `.venv` 实际使用 Python 3.11.15，后端全量测试通过。
- 外部 runtime root 的 `cache` 写入测试被 Windows ACL 拒绝。

这些是宿主运行时/固定快照门禁，不是本次业务代码测试失败。为避免掩盖问题，已分别执行后端、Ruff、前端测试与构建、桌面类型检查和安装包自检。

## 安装包

- 文件：`E:\\company\\xiangmu\\bilibili，抖音视频抓取\\.runtime\\build\\release\\视频文字稿工作台-0.1.0-localfix7-x64.exe`
- 大小：376,223,573 字节。
- SHA-256：`ABAF31E64C5388708BDFE1718DD105D9B0A33029A6478BBDD92D57CC5BFB3902`。
- 工作树原始安装器与 `localfix7` 副本 SHA-256 相同。
- 包内后端 SHA-256：`930DF1189C767FF93E058A0108AFC071F56545412CC7EC8686A55A50C8A5642F`。

## 人工验收建议

1. 安装 `localfix7`，确认软件设置中仍保留原有 API Key、火山引擎配置和平台登录信息。
2. 对已有完整 ASR 的长视频生成优化稿，确认内容总结、章节、整理正文三部分均有真实内容。
3. 人为使用无效模型配置或断网触发失败，确认旧优化稿不被空结果覆盖；恢复配置后重新生成。
4. 在 Clash Fake-IP 模式下导入公开抖音视频，确认可越过 10% 下载阶段并完成语音识别。
5. 测试需登录、私有或已删除视频，确认仍给出明确失败信息，且不会把未知私网媒体地址放行。
6. 遇到 `Fresh cookies` 的 403 时确认软件执行有限会话刷新；连续失败后应停止并提示重新确认平台登录，而不是无限等待。

真实 DeepSeek 付费 API 与真实抖音账号/网络环境未在自动测试中调用，以上两项保留给安装后的人工验收。
