# AI 响应兜底与抖音封面刷新验证记录

验证日期：2026-09-09  
分支：`codex/deepseek-api-compatibility`  
实现提交范围：`bec52e05c392e1aa678dffeece08fa116e516979..38edb8cb5fa11970d410903d45e2368930774f0e`  
验证记录提交：`7d58e97`

## 实现结果

- AI 的每个生成部分先使用 Responses 结构化输出；连续两次出现结构或内容无效后，仅对该部分调用一次 Chat Completions 兼容端点，并继续使用完整原始 ASR 和同一套严格校验。
- Responses 的 `failed`、`incomplete`、缺少最终文本、非 JSON、键不匹配、空白或占位内容均会得到安全分类，不记录密钥、原始文稿、推理或原始服务响应。
- 软件设置中的 LLM“测试连接”现在必须完成一次最小结构化生成；空内容、错误字段、额外字段、Markdown 围栏和重复 JSON 键即使 HTTP 为 200 也不会显示成功。
- 抖音收藏夹采集每轮都会重新检查已出现卡片，能够在图片懒加载完成后补齐封面；停止判定同时观察卡片数和封面数，并保持最大轮数与稳定轮数边界。

## 自动验证

- 聚焦后端：`74 passed in 4.37s`。
- 后端全量：`492 passed in 58.62s`。
- Ruff：`All checks passed!`。
- 前端测试：8 个文件、79 项测试全部通过。
- 前端生产构建：首次因旧 `frontend/dist/assets` 的 Windows ACL 返回 `EPERM`；受控提权后重跑成功，Vite 转换 26 个模块并生成 3 个文件。
- 桌面测试：5 个文件、30 项测试全部通过。
- 桌面 TypeScript 检查：通过。
- PyInstaller 后端与 Electron NSIS x64 安装包构建：退出码 0。
- 桌面包内容/隐私自检：`scripts/test-desktop.ps1` 返回 `ok=True`。

主要命令：

```powershell
& '.\.venv\Scripts\python.exe' -m pytest backend\tests\optimization\test_client.py backend\tests\test_health.py backend\tests\platforms\test_collections.py -q
& '.\.venv\Scripts\python.exe' -m pytest backend\tests -q
& '.\.venv\Scripts\ruff.exe' check --no-cache backend
npm --prefix frontend test -- --run
npm --prefix frontend run build
npm --prefix desktop test -- --run
npm --prefix desktop run typecheck
& '.\scripts\build-desktop.ps1' -Installer
& '.\scripts\test-desktop.ps1' -ReleaseRoot '.runtime\build\release'
```

## 安装包

- 文件：`E:\company\xiangmu\bilibili，抖音视频抓取\.runtime\build\release\视频文字稿工作台-0.1.0-localfix8-x64.exe`
- 大小：376,337,908 字节。
- SHA-256：`D1B3DFD1B0980A256C5BF87F077983EFE80E10D76588DDCD2C098ED5AF79C7B0`。
- 该哈希与本次 worktree 中刚构建并通过自检的通用安装器一致。
- 复制前已确认目标不存在，未覆盖任何既有 localfix 安装包。

## 环境说明

- 首次前端构建失败属于已有输出目录的 Windows ACL，而不是源码或测试失败；使用受控提权对同一命令重跑后成功，没有删除项目或用户数据。
- PyInstaller 报告未安装 `tzdata`、`pysqlite2`、`MySQLdb`、`psycopg2` 等可选模块，这些与当前 SQLite 桌面运行路径无关，安装包构建和自检均成功。
- 本次自动测试没有再次发送真实 ASR 到在线 DeepSeek，也没有请求真实抖音收藏夹；最终在线效果由 localfix8 人工验收。

## 仓库状态

- 本地 `main` 在整个实施期间保持 `28d1cb9192f564496a6f273cfe5e49b788fa1bf7`。
- 未合并 `main`，未 push，未创建 GitHub Release，也未修改 GitHub 上的版本。
- localfix8 仅是本机测试安装包。
