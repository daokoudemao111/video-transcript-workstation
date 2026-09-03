# 实现计划

执行方式：当前会话内按步骤实施，遵循 executing-plans 和 test-driven-development。

目标：主界面可靠反映后台状态；抖音下载减少重复解析并有限恢复。
技术栈：Vue/Vitest、Python/pytest、Electron、yt-dlp。

## 1. 前端刷新

- [x] 修改 frontend/src/composables/useTaskPolling.test.ts：刷新拒绝后恢复、刷新未完成期间 start 不丢计时器、可配置空闲刷新。
- [x] 在 frontend/src/App.test.ts 增加重试后 first response 为 waiting 的真实组件测试。
- [x] 运行 npm --prefix frontend test，确认新测试失败。
- [x] useTaskPolling 增加 idleIntervalMs 参数；显式 enabled/running/generation，刷新失败也继续调度。
- [x] App.vue 在 waiting/processing 时使用 2 秒间隔，其余 10 秒；操作后无条件 poller.start；刷新错误单独显示状态。
- [x] 重跑前端测试、构建。评审后补 cached 收藏夹访问和静默文字稿刷新测试，最终 77 项通过。

## 2. 解析复用与下载恢复

- [x] 后端测试先覆盖快照、加载 info JSON、不包含外部路径字段、Fresh cookies 403 分类、恢复次数与取消。
- [x] runtime.py 的 YtDlpMetadataResolver 保存线程局部短期快照；download_snapshot(url, refresh=False, cancel_requested=None) 返回 payload/cookies。
- [x] 新建 app/platforms/download_info.py，白名单格式字段构建临时 JSON，不存储任意下载路径。
- [x] downloader.py 为 Douyin 使用快照，重试时刷新快照，失败分类共享 runtime.py 分类器；为有限恢复写结构化脱敏日志。
- [x] assembly.py 将同一个 resolver 传给下载器；DouyinRecoveringResolver 包装解析入口，不在下载重试中嵌套。
- [x] 运行 media/platforms/pipeline 测试及后端全量回归。

## 3. 登录有效性

- [x] session 测试覆盖缓存 Cookie 不被当作在线验证，以及网络失败保留 Cookie。
- [x] PlaywrightBrowserSessionBackend 提供在线验证：重新加载平台页面，通过可见账号/登录/验证标志判断；无法确认保留缓存。未使用未公开账号 API。
- [x] PlatformSessionManager.check 打开后台上下文并在线检查、更新 Cookie，关闭本次临时打开的上下文。
- [x] 运行 session 测试、平台 API 测试，记录行为差异。

## 4. 完整验证

- [x] scripts/test.ps1、桌面测试/typecheck、真实只读解析和有限下载诊断。
- [x] scripts/build-desktop.ps1、electron-builder、本地安装包检查、哈希。
- [x] 写 verification.md：准确记录通过范围、尚未完成的人工验收；不合并 main、不发布 GitHub。
- [x] 将本轮修改和技术文档统一提交到当前本地分支（代替按阶段分别提交）；提交号通过本目录 Git 历史查询。

## 执行记录（2026-09-03）

- 前端重试 waiting→processing→succeeded、轮询拒绝恢复、并发 start 和空闲刷新测试已经历失败/通过周期。前端全量 75 项通过。
- 快照/下载恢复测试先失败再实现；另补首次解析恢复，避免只处理下载阶段的 403。
- 60 秒失效、线程隔离、返回值复制、敏感头过滤、验证码终止、在线检查四种结果已有测试。
- 桌面 30 项测试及 TypeScript 类型检查通过。
- 真实诊断调用已安装 yt-dlp/FFmpeg，仅读取现有 Cookie，在独立目录下载用户已完成的视频：解析调用 2 次（自动恢复后成功），媒体下载 1 次，使用 --load-info-json，得到 17,769,002 字节媒体，耗时 13.4 秒。未调用语音识别或 AI。
- 运行时测试首次受沙箱权限影响；放行后的完整 scripts/test.ps1 已通过，最终结果见 verification.md。
- 不修改用户任务数据库、不安装覆盖运行中的应用；构建后提供独立 localfix5 安装包供人工测试。
