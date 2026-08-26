# 新电脑部署说明（由 scripts/migrate-project.ps1 自动生成）

源项目：bilibili，抖音视频抓取
迁移时间：2026-08-25 16:57

本目录是完整迁移包：源码、.git 历史、.runtime 必要数据（数据库/媒体/Whisper 模型/浏览器/FFmpeg 目录/导出）均已包含。
未包含：Whisper 模型的 HuggingFace 下载残留缓存（.cache，约 3.9GB，不影响模型使用）、.runtime\cache（缓存）、.runtime 内测试残留目录（e2e-*/pytest-*/task1-*/verify-*）、node_modules（默认）、.venv（默认）、.runtime\build 下的安装包。

## 新电脑操作步骤

1. 安装前置：Windows 自带的 PowerShell 5.1（无需安装 PowerShell 7）与 uv（https://docs.astral.sh/uv/ ），Windows 10/11 x64。
2. 把本目录放到新电脑的任意位置（中文路径也可以，脚本按自身位置解析）。
3. FFmpeg：本目录 .runtime\ffmpeg 是空目录。把旧电脑的 FFmpeg（如 D:\zhinengyuyin\ffmpeg-8.0.1-essentials_build）整体拷贝到新电脑，
   然后编辑 .env，把 VTW_FFMPEG_PATH / VTW_FFPROBE_PATH 改成新电脑的实际路径。
4. Python 虚拟环境：
   - 若迁移包中没有 .venv：先安装 64 位 Python 3.11，再运行 `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\create-venv.ps1 -Create -Json`。
   - 若带了 .venv 但新电脑 Python 安装位置不同：同样运行上面的命令重建（幂等）。
5. 初始化/升级数据库：`powershell -NoProfile -ExecutionPolicy Bypass -File scripts\init-database.ps1`
6. 环境预检：`powershell -NoProfile -ExecutionPolicy Bypass -File scripts\preflight.ps1 -Json`（应全部 OK）
7. 可选全量检查：`powershell -NoProfile -ExecutionPolicy Bypass -File scripts\test.ps1`
8. 启动：`powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start.ps1`
   前端 http://127.0.0.1:5173 ，后端健康检查 http://127.0.0.1:8000/api/health

## 已随迁移拷贝的大组件

- Whisper large-v3 模型：.runtime\models\whisper\large-v3（约 2.9GB，无需重新下载）
- Playwright Chromium：.runtime\browsers\chromium-*（扫码登录/收藏夹读取需要）
- 浏览器会话目录：.runtime\browsers\{bilibili,douyin}（换机器后平台可能要求重新扫码登录）
- 数据库与媒体缓存：.runtime\database、.runtime\media

## 如果收到的是分卷压缩包（微信/QQ 传输）

1. 把全部分卷（项目迁移包.7z.001、.002 ...）下载到同一个文件夹，按文件名顺序放好，一个都不能少。
2. 安装 7-Zip（免费）：https://www.7-zip.org/ ，然后执行 `7z x 项目迁移包.7z.001`（会自动续接后面的卷）。
3. 解压得到本项目目录，继续按本文档步骤操作。发送清单见 `发送清单.txt`。

## 若大组件缺失需要重建

`powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-component.ps1 -Component playwright -DryRun` 可查看清单；
当前只有 playwright 开放自动安装，faster-whisper/CUDA/Whisper 模型等组件的自动安装尚未开放，
这也是推荐整盘迁移、而不是在新电脑重建的原因。

## 旧电脑上未随本迁移包携带的东西（如需请单独拷贝）

- 安装包：旧电脑 .runtime\build\release\视频文字稿工作台-0.1.0-x64.exe（约 187MB）
- .runtime\cache：pip/uv/npm/yt-dlp/HuggingFace 等缓存，可再生
- 测试残留目录：.runtime 下的 e2e-*、pytest-*、task1-*、verify-*、temp、build、python、uv-tools、npm-global

## 建议：配置 git 远程仓库（可选但推荐）

```powershell
git remote add origin <你的私有仓库地址>
git push -u origin <当前分支名>
```

## 把项目交给新电脑的 AI 继续开发

环境部署完成后，可以把本目录直接交给 AI 编码助手继续开发。把下面这段作为初始指令发给 AI：

```text
这是从旧电脑迁移过来的《抖音/B站收藏视频转文字稿》项目（详见 README.md）。
请先了解当前进度，再继续开发：
1. 运行 git log --oneline -10 和 git status，确认当前分支和未提交改动
   （迁移时可能有未提交的工作，属于正常状态，不要丢弃）。
2. 环境已按 MIGRATE-NEW-MACHINE.md 部署：Python 3.11 + uv，
   FFmpeg 路径在 .env（VTW_FFMPEG_PATH / VTW_FFPROBE_PATH），
   Whisper large-v3 模型和 Playwright Chromium 已在本目录 .runtime 下，无需重新下载。
3. 先运行 powershell -NoProfile -ExecutionPolicy Bypass -File scripts\preflight.ps1 -Json 确认环境就绪，
   再运行 powershell -NoProfile -ExecutionPolicy Bypass -File scripts\test.ps1 确认基线测试通过。
4. 之后按 git 分支上的未完成计划继续（例如火山引擎 ASR 优化）。
```

注意：如果新电脑显卡与旧电脑不同（旧电脑为 RTX 4060 Laptop，GPU ASR 已在本机验证），
本地 GPU ASR 需要在新电脑重新安装 faster-whisper / CTranslate2 / CUDA 组件
（见 scripts\install-component.ps1 与 README 的"尚未完成"章节），AI 接手后可能需要先处理这一点。