# 媒体下载、缓存与FFmpeg实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 将统一视频描述安全下载到E盘缓存，并用现有FFmpeg生成16 kHz单声道标准音频，支持续传、取消、复用和明确错误。

**Architecture:** `MediaCache` 只负责稳定安全路径和完成标记；`ProcessRunner` 用参数数组执行外部程序并支持协作取消；`YtDlpDownloader` 调用项目 `.venv` 中的yt-dlp；`FfmpegProcessor` 只消费本地媒体文件。平台、ASR和文本模块不被媒体层导入。

**Tech Stack:** Python 3.11、yt-dlp 2026.07.04、外部FFmpeg/FFprobe 8.0.1、pytest。

## Global Constraints

- 视频、音频、临时文件与完成标记必须位于项目 `.runtime`。
- 外部程序必须使用参数数组，不拼接Shell命令。
- yt-dlp使用 `.part` 续传；只有校验后的文件才能标记完成。
- 取消先温和终止，超时后结束进程；单任务错误必须包含阶段、退出码和裁剪后的脱敏stderr。
- 本批不下载真实视频、不访问平台、不安装新的FFmpeg。

### Task 1: 媒体缓存与安全路径
- 测试平台/视频ID稳定缓存键、路径逃逸拒绝、完整文件复用和不完整文件不复用。
- 实现 `backend/app/media/cache.py` 与测试，提交 `feat: add safe media cache`。

### Task 2: 外部进程执行与错误
- 测试参数数组、中文路径、stderr裁剪脱敏、取消和退出码映射。
- 实现 `backend/app/media/process.py` 与测试，提交 `feat: add controlled process runner`。

### Task 3: yt-dlp下载与续传
- 用假进程执行器验证输出模板、`.part`续传、缓存命中、取消和明确错误；不联网。
- 实现 `backend/app/media/downloader.py` 与测试，提交 `feat: add yt-dlp media downloader`。

### Task 4: FFmpeg标准音频与实际验证
- 用假执行器测试参数；用D盘现有FFmpeg生成合成媒体并实际转换，FFprobe确认16 kHz单声道。
- 实现 `backend/app/media/ffmpeg.py`、配置检查、README和完整回归，提交 `test: verify ffmpeg media processing`。
