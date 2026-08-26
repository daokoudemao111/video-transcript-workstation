# Windows 桌面版验证记录

验证日期：2026-08-21

## 已实际完成

- Electron 43.4.1 与 Electron Builder 26.15.3 安装在 E 盘项目目录。
- PyInstaller 6.22.2 安装在 E 盘项目虚拟环境。
- 已生成 Windows x64、可选择安装目录的 NSIS 安装包。
- 打包后的独立后端已在 `127.0.0.1` 启动，`/api/health` 返回 `ok`，主页返回 HTTP 200。
- 安装资源包含独立后端、前端、FFmpeg、FFprobe、yt-dlp 和组件清单。
- 资源扫描未发现数据库、Cookie、API Key、音视频、模型文件或 `.env`。
- 基础安装包不包含 Whisper、CUDA、Ollama 模型或 Playwright Chromium。

## 尚需人工完成

- 实际运行安装向导并安装到一个非项目目录。
- 在首次启动向导选择新的数据目录并检查桌面窗口。
- 使用真实 API Key 验证在线 ASR/LLM（会上传内容，未获得单独授权前不执行）。
- 选择现有 `.runtime` 后检查历史任务与平台登录状态。
- 卸载并确认用户选择的数据目录仍然保留。
- 本地 AI 与 Playwright 属于大型可选组件，仍需单独确认后下载安装。
