# DeepSeek API 兼容与安全错误诊断设计

日期：2026-09-01

## 背景

GitHub v0.1.0 桌面版在测试 DeepSeek 文稿优化连接时，统一显示“文稿优化模型不存在或配置无效”。本机已经确认：

- 安装包与 GitHub Release 的大小和 SHA-256 一致；
- `https://api.deepseek.com`、`deepseek-v4-flash` 符合当前官方配置；
- DeepSeek 的 `/responses`、`/v1/responses`、`/chat/completions` 和 `/v1/chat/completions` 均可访问；
- 当前实现只在 Responses 返回 404 或 405 时回退 Chat Completions；
- 当前实现把 400 和 404 丢失上游细节后统一翻译为同一句错误。

因此，当前故障不能通过重复安装解决，需要修复兼容回退和安全错误诊断。

## 目标

1. Responses API 遇到兼容性 400、404 或 405 时，自动尝试 Chat Completions。
2. 连接测试与正式文稿优化使用一致的回退判定和错误分类。
3. 两种协议都失败时，向用户提供足以排障的安全错误信息。
4. API Key、Authorization 请求头和可能包含凭据的原始响应不得进入界面、日志或异常。
5. 完整验证后生成新的本机 Windows 安装包；允许创建仅存在于本机的 Git 提交用于审计和回滚，但不推送 GitHub，也不覆盖用户下载的原始 Release 安装包。

## 非目标

- 不增加 DeepSeek 专属设置项。
- 不在设置页增加 Responses/Chat Completions 手工选择。
- 不改变 ASR、任务管线、数据库结构或其他供应商配置。
- 不自动发布 GitHub Release。

## 方案选择

采用通用 OpenAI 兼容回退方案：

1. 首先请求 `<base_url>/responses`。
2. 当状态码为 400、404 或 405 时，请求 `<base_url>/chat/completions`。
3. 任一路径成功后沿用现有响应解析和严格 JSON 校验。
4. 若最终请求失败，按状态码生成中文分类，并追加经过脱敏和长度限制的上游错误摘要。

未采用 DeepSeek 域名特判，因为这会让连接行为依赖厂商名称，无法帮助其他 OpenAI 兼容服务。未采用界面协议选择，因为它增加用户配置成本，且自动协商足以覆盖当前需求。

## 组件边界

### 后端协议客户端

`backend/app/optimization/client.py` 负责正式优化请求。它应拥有统一的“是否回退”规则和安全错误摘要函数。

### 桌面连接测试

`backend/app/main.py` 中的 `/api/desktop/llm/test-connection` 必须复用相同规则。连接测试仍只发送最小文本，不发送用户文稿。

### Electron IPC

Electron 继续复用 Windows 安全存储中的 API Key，并只传递后端返回的安全错误。现有 IPC 不需要暴露密钥或原始响应。

## 安全错误摘要

只接受 JSON 响应中的有限字段，例如：

- `error.type`
- `error.code`
- `error.message`
- 顶层 `code`、`message`（兼容部分中转服务）

处理要求：

- 摘要长度设置上限；
- 删除或替换当前 API Key；
- 删除 Bearer Token、Authorization、Cookie 等凭据形态；
- 非 JSON、HTML 或超长响应只显示 HTTP 状态，不回显正文；
- 不写入请求头、请求体或完整响应体。

## 测试策略

严格按测试驱动顺序实施：

1. 增加失败测试：Responses 返回 400、Chat Completions 成功，期望完成回退。
2. 增加失败测试：两个协议均失败，期望显示状态和安全上游原因。
3. 增加失败测试：上游错误包含 API Key/Bearer Token，期望输出中不存在凭据。
4. 对正式优化客户端和桌面连接测试分别覆盖上述行为。
5. 实现最小生产代码使测试转绿。
6. 运行后端聚焦测试、完整项目检查、桌面测试和安装包验证。

## 构建与交付

新安装包输出到：

```text
.runtime/build/release/视频文字稿工作台-0.1.0-x64.exe
```

构建后记录文件大小、时间和 SHA-256，并运行打包验证。保留以下文件不变：

```text
E:/谷歌下载/video-transcript-workstation-0.1.0-x64.exe
```

本次只形成本地修复版本，不推送 GitHub。为避免与官方 v0.1.0 混淆，安装包文件名或内部补丁版本应在实现计划中选择一种最小改动方式明确区分。

## 成功标准

- DeepSeek Responses 返回兼容性 400 时能够自动回退 Chat Completions；
- 连接失败时用户能看到脱敏后的可操作原因；
- API Key 不出现在测试输出、异常或日志中；
- 完整自动化测试通过；
- 新本机安装包构建与验证通过；
- GitHub 远端不发生任何写入。
