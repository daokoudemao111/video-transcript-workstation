# 0.1.1 发布验证

- 发布候选源码提交：`268e6921a240c61e33e85ef36c72d3dd1be46300`
- 运行时存储测试：通过
- 后端测试：通过，506 项
- Ruff：通过
- 前端测试：通过，79 项
- 前端构建：通过
- 桌面端测试：通过，30 项
- 桌面端类型检查：通过
- 安装包自检：通过
- 安装包：`视频文字稿工作台-0.1.1-x64.exe`
- GitHub 下载资产：`video-transcript-workstation-0.1.1-x64.exe`
- 文件大小：`376340320` 字节
- SHA256：`498353D73C128744EFDDB2E7C1007021C7067E3DD74BFBCFED3B5F792E6FE0CB`

## 构建诊断记录

首次在隔离工作树构建时，安装包自检发现 `resources/tools/ffmpeg.exe` 缺失。原因是 `packaging/tools/` 属于本机打包资源并被 `.gitignore` 排除，创建 Git 工作树时不会自动出现。发布工作树链接主项目已有的 `packaging/tools/` 后重新完整构建；第二次构建日志确认 `ffmpeg.exe`、`ffprobe.exe` 和 `yt-dlp.exe` 均进入安装目录，随后自检通过。本记录中的文件大小与 SHA256 只对应第二次完整构建。

GitHub 上传时自动剥除了中文资产名前缀，初始线上名称变成 `-0.1.1-x64.exe`。草稿发布阶段通过 GitHub API 将线上名称规范化为 `video-transcript-workstation-0.1.1-x64.exe`；资产 ID、大小和 SHA256 均未变化。

## GitHub 发布结果

- 标签：`v0.1.1`
- 标签提交：`a87d89b30d8241f2497317cbb96c92b763cbaf87`
- Release：`https://github.com/daokoudemao111/video-transcript-workstation/releases/tag/v0.1.1`
- 手动上传资产数量：1
- Release 状态：已正式发布，非草稿，非预发布
