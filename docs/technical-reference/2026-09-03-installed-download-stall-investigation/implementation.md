# 标准输入隔离修复

## 根因与证据

桌面壳层为后端创建 stdin 管道。后端 `exit_when_parent_pipe_closes` 在后台线程阻塞读取管道，用于检测桌面主进程退出。
`ProcessRunner` 启动 yt-dlp 时未设置 stdin，继承了这个正在被读取的 Windows 管道。真实下载进程只加载基础 Python DLL、几乎没有 CPU 活动、没有网络连接。

最小对照复现：父进程启动 stdin 读取线程且保持管道开启；调用相同的 `yt-dlp --version`。

- 继承 stdin：8 秒后 ProcessTimeoutError，连版本查询也无法完成。
- 同样环境设置 `stdin=subprocess.DEVNULL`：立即返回 2026.07.04，退出码 0。

因此故障发生在外部工具启动阶段，不是 DeepSeek、ASR、视频权限或下载带宽不足。localfix3 的超时重试生效，但每次重试重复继承同一输入管道。

## 最小实现

`backend/app/media/process.py` 的 `subprocess.Popen` 显式设置 `stdin=subprocess.DEVNULL`。
外部媒体工具是非交互命令，不需要用户输入。父后端的 stdin 监测不变；stdout、stderr 收集、进程组、取消、超时和重试机制不变。
不扩展为交互式子进程输入 API，不改下载参数、不改任务状态机、不改 ASR 配置。

## 回归测试

`test_runner_does_not_inherit_desktop_watchdog_stdin` 创建真实父子进程：父进程后台读取 stdin 且测试保持输入管道开启，孙进程经 ProcessRunner 启动并读取 stdin。
预期孙进程立即读到 EOF 而不是继承上层管道。
注意不能在孙进程运行期间使用 communicate 关闭父进程 stdin，否则测试会掩盖本次缺陷。

- 修改生产代码前：测试明确 FAILED，结果为 ProcessTimeoutError。
- 修改后：进程、下载器、流水线 37 项通过，Ruff 通过。

## 验收边界

打包后同样 stdin 监测场景的完整下载已验证通过，随后生成 localfix4。
最终完成条件依然是安装版目标任务生成实际文字稿；单元测试与独立下载成功不能替代这项验收。
继续保留测试分支，不合并 main，不发布 GitHub。

## 打包模式真实下载验证

2026-09-03 将实际修改后的 ProcessRunner 打入独立 one-file 诊断程序；以 CREATE_NO_WINDOW 隐藏启动，stdin 使用 PIPE，程序后台线程持续读取 stdin。测试端保持写端开启，同时并行收集 stdout/stderr。

- yt-dlp 版本查询：2026.07.04，退出码 0。
- 目标 BV1p3RKYwE11 的完整视频与音频下载、合并：退出码 0。
- 诊断进程：退出码 0。
- ffprobe：h264 视频流、aac 音频流，1465.151667 秒，83891718 字节。
- 第一次诊断启动器先 wait 再读大量 stdout，导致其自身输出管道阻塞；改成持续排空输出后，重新下载到新文件并确认成功退出。此为诊断脚本问题，不是生产 ProcessRunner（其始终有输出读取线程）。
- 临时 Cookie 副本已删除，未修改原始 Cookie，未调用 ASR 或 AI；下载文件均留在忽略的项目 runtime 诊断目录。

## 全量回归

- scripts/test.ps1：运行时检查通过、418 个后端测试通过、Ruff 通过、71 个前端测试通过、前端生产构建通过。
- 桌面端 30 个测试通过，TypeScript 类型检查通过。
- scripts/build-desktop.ps1：通过。
- 新后端 SHA256：AE208504A8CB6E25B742A637A888404C77432618A20C7682470F7E3A01FDCC87。

## 安装包交付

- Electron Builder：成功退出。
- scripts/test-desktop.ps1：资源完整性及隐私扫描通过（不代表 ASR 端到端验收）。
- 路径：`E:\company\xiangmu\bilibili，抖音视频抓取\.runtime\build\release\视频文字稿工作台-0.1.0-localfix4-x64.exe`。
- 大小：376402200 字节。
- SHA256：8417F210E555DDFD8ADF2B77AA84A2586BAD05BF76AC8406BBEAFE9FB4989CF4。
- 人工验收仍待进行：安装新包，重试现有失败任务，确认实际进入 ASR 并生成文字稿后才能认定完整链路通过。
