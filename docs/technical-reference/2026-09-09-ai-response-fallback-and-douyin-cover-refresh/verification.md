# AI 响应兜底与抖音封面刷新验证记录

验证日期：2026-09-09  
分支：`codex/deepseek-api-compatibility`  
实现提交范围：`d2c28d1..e4df3c27f103ff276a0e82b0e6c2b8756b771e9e`（包含 Task 1 至最终审查修复）  
验证记录提交：`06e69e8` 之后更新

## 实现结果

- AI 的每个生成部分先使用 Responses 结构化输出；连续两次出现结构或内容无效后，仅对该部分调用一次 Chat Completions 兼容端点，并继续使用完整原始 ASR 和同一套严格校验。
- Responses 的 `failed`、`incomplete`、缺少最终文本、非 JSON、键不匹配、空白或占位内容均会得到安全分类，不记录密钥、原始文稿、推理或原始服务响应。
- 软件设置中的 LLM“测试连接”现在必须完成一次最小结构化生成；空内容、错误字段、额外字段、Markdown 围栏和重复 JSON 键即使 HTTP 为 200 也不会显示成功。
- 抖音收藏夹采集每轮都会重新检查已出现卡片，能够在图片懒加载完成后补齐封面；停止判定同时观察卡片数和封面数，并保持最大轮数与稳定轮数边界。
- 收藏卡片的链接、标题、作者和封面候选会先去除首尾空白，空白懒加载属性不会覆盖有效数据或被误判为封面加载完成。
- 子进程标准输出和错误输出改为固定大小读取；没有换行的持续输出也会及时刷新活动时间，避免超长单行占用无界中间内存或触发错误的无活动超时。

## 自动验证

- 最终审查修复聚焦测试：`70 passed in 5.50s`；审查者独立复核：`5 passed in 1.54s`。
- 最终后端全量：`494 passed in 66.00s`。
- Ruff：`All checks passed!`。
- 前端测试：8 个文件、79 项测试全部通过。
- 前端生产构建：首次因旧 `frontend/dist/assets` 的 Windows ACL 返回 `EPERM`；受控提权后重跑成功，Vite 转换 26 个模块并生成 3 个文件。
- 桌面测试：5 个文件、30 项测试全部通过。
- 桌面 TypeScript 检查：通过。
- PyInstaller 后端与 Electron NSIS x64 安装包构建：退出码 0。
- 桌面包内容/隐私自检：`scripts/test-desktop.ps1` 返回 `ok=True`。
- 最终整分支复审：Critical、Important、Minor 均为 0，代码审查结论为可测试。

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
- 大小：376,339,925 字节。
- SHA-256：`5EC0A4612872625B2C33707032A09D1067D6DDA3CA03D059560D02D26AF38E33`。
- 该哈希与本次 worktree 中刚构建并通过自检的通用安装器一致。
- 替换前确认目标正是本轮较早生成且哈希为 `D1B3DFD1...C7B0` 的旧 localfix8；若哈希不符命令会拒绝覆盖。没有覆盖其他安装包。

## 环境说明

- 首次前端构建失败属于已有输出目录的 Windows ACL，而不是源码或测试失败；使用受控提权对同一命令重跑后成功，没有删除项目或用户数据。
- PyInstaller 报告未安装 `tzdata`、`pysqlite2`、`MySQLdb`、`psycopg2` 等可选模块，这些与当前 SQLite 桌面运行路径无关，安装包构建和自检均成功。
- 本次自动测试没有再次发送真实 ASR 到在线 DeepSeek，也没有请求真实抖音收藏夹；最终在线效果由 localfix8 人工验收。

## 仓库状态

- 本地 `main` 在整个实施期间保持 `28d1cb9192f564496a6f273cfe5e49b788fa1bf7`。
- 未合并 `main`，未 push，未创建 GitHub Release，也未修改 GitHub 上的版本。
- localfix8 仅是本机测试安装包。
