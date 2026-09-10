# 抖音 CDN 与收藏夹深页修复验证记录

验证日期：2026-09-10  
分支：`codex/deepseek-api-compatibility`  
设计提交：`573d67e`  
计划提交：`22c7ba6`  
实现提交：`97f7ba0`、`6737ea7`、`ca10b12`

## 实现结果

- 抖音媒体下载专用 Fake-IP 可信根域名包含 `douyinvod.com`、`365yg.com`、`amemv.com`。
- 可信规则仍要求精确根域名或点分隔子域名，且只为 Clash `198.18.0.0/15` Fake-IP 提供例外；相似域名和其他私网地址仍被拒绝。
- 收藏夹采集开始时显式回到顶部，以条目数、封面数、页面高度、滚动位置、末项和到底状态构成进度签名。
- 收藏夹只有在目标页及封面完整、页面在底部连续 8 轮稳定，或达到 `min(max(30, page * 10), 60)` 硬上限时停止；任何页最多执行 60 轮。

## TDD 证据

- CDN 新测试在生产代码修改前运行：`3 failed, 11 passed, 10 deselected`；失败项正是 `365yg.com` 与两个 `amemv.com` 主机。
- CDN 最小实现后：媒体下载与平台安全测试 `40 passed`，Ruff 通过。
- 收藏夹新测试在生产代码修改前运行：`2 failed, 5 deselected`；分别证明旧脚本没有顶部复位、3 轮即提前退出。
- 收藏夹实现及真实浏览器语义夹具修正后：`7 passed`，Ruff 通过。

## 自动验证

- 两个修改区域聚焦测试：`31 passed in 1.50s`。
- 审查修复后的后端全量测试：最终使用仓库隔离临时目录脚本运行，`506 passed in 67.34s`。
- 后端 Ruff：`All checks passed!`。
- 前端测试：8 个文件、79 项测试全部通过。
- 前端生产构建：Vite 转换 26 个模块并成功生成生产文件。
- 桌面测试：5 个文件、30 项测试全部通过。
- 桌面 TypeScript `tsc --noEmit`：通过。
- PyInstaller 后端与 Electron NSIS x64 安装包构建：退出码 0。
- 桌面包内容/隐私自检：`scripts/test-desktop.ps1` 返回 `ok=True`。

主要命令：

```powershell
& '.\.venv\Scripts\python.exe' -m pytest backend\tests\media\test_douyin_download.py backend\tests\platforms\test_collections.py -q
& '.\.venv\Scripts\python.exe' -m pytest backend\tests -q
& '.\.venv\Scripts\ruff.exe' check --no-cache backend
& npm.cmd --prefix frontend test -- --run
& npm.cmd --prefix frontend run build
& npm.cmd --prefix desktop test -- --run
& npm.cmd --prefix desktop run typecheck
& '.\scripts\build-desktop.ps1' -Installer
& '.\scripts\test-desktop.ps1' -ReleaseRoot '.runtime\build\release'
```

## 安装包

- 文件：`E:\company\xiangmu\bilibili，抖音视频抓取\.runtime\build\release\视频文字稿工作台-0.1.0-localfix9-x64.exe`
- 大小：376,340,539 字节。
- SHA-256：`82217215122327405256B5090ECD46B10FEB40FE23B69923003DA8FB770EBBEF`。

## 独立代码审查

- 初审结论：Critical 0；Important 2；Minor 1。
- Important 1（媒体重定向）：确认现有安全边界是交给 yt-dlp 的初始媒体 URL，三个字节跳动 CDN 是明确受信任媒体源。预先 HEAD 无法约束 yt-dlp 随后的真实连接并会产生竞态，因此没有加入虚假的逐跳安全保证；设计文档已纠正原先的过度承诺。
- Important 2（深页轮数未全局封顶）：已增加签名持续变化的硬上限失败测试，并把最大轮数改为 `min(max(30, page * 10), 60)`。
- Minor（原测试未命中硬上限）：由新增测试覆盖；该测试在修复前失败，修复后收藏夹完整测试为 `8 passed`。

## 环境说明

- 前端测试通过后，首次 Vite 构建因旧 `frontend/dist/assets` 的 Windows ACL 返回 `EPERM`；对同一构建命令受控提权重跑后成功。这是已知宿主 ACL 问题，不是源码测试失败。
- 最终统一脚本中的运行时引导检查在首项通过后长时间无输出，被有界中断。随后直接 pytest 因系统目录 `C:\Users\18036\AppData\Local\Temp\pytest-of-18036` 的 ACL 产生 298 个夹具建立错误；改用仓库自带 `scripts/test-backend.ps1` 的工作区隔离 `--basetemp` 后，506 项全量测试全部通过。
- 最终前端组合检查曾出现一次测试环境结束后的异步未处理错误；单独立即重跑相同 79 项测试后无警告、无未处理错误并全部通过，随后生产构建、桌面 30 项测试及 typecheck 均通过。
- PyInstaller 的 `tzdata`、`pysqlite2`、`MySQLdb`、`psycopg2` 为当前 SQLite 桌面运行路径未使用的可选模块，构建和包自检均成功。
- 自动测试没有访问真实抖音收藏夹、下载真实视频或发送任何 Cookie、签名媒体 URL 及其他登录秘密。

## 人工验收

- [ ] 原失败抖音视频能越过 10% 并完成语音识别。
- [ ] 抖音收藏夹第四页及后续页的可用条目正常显示封面。
- [ ] 未登录、无权限或失效视频仍显示明确错误。
- [ ] 用户确认通过后再决定是否合并 `main`。

## 仓库状态

- 本地 `main` 保持 `28d1cb9192f564496a6f273cfe5e49b788fa1bf7`。
- 未合并 `main`，未 push，未创建 GitHub Release，也未修改 GitHub 上的版本。
- `localfix9` 仅用于本机测试。
