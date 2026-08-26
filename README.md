# 抖音/B站收藏视频转文字稿

这是一个面向个人本机使用的 Windows 应用项目，目标是将用户有权访问的抖音或 B 站视频转换为带时间轴、冲突标记和 AI 整理后方便快速提取重要信息的文字稿。

![视频文字稿工作台软件界面](docs/images/software-overview.png)

### AI 优化稿

![AI 优化后的内容总结、章节和整理正文](docs/images/ai-optimized-transcript.png)

## Windows 桌面安装包

已能构建 Windows 10/11 x64 安装包。基础安装包约 187 MiB，内含桌面程序、Python 后端、FFmpeg、FFprobe 和 yt-dlp，其他电脑不需要预装 Python、Node.js 或 FFmpeg。基础包不包含 Whisper、CUDA、Ollama 模型和 Playwright Chromium。

安装后首次启动会要求选择数据目录，并可分别设置语音识别和文稿优化使用本地模式或 OpenAI 兼容 API。API Key 由 Windows 安全存储加密；在线 ASR 必须勾选“同意上传完整音频”才可保存。本地大型组件仍会在显示版本、下载量、落盘量和目标路径并得到确认后才下载。

当前构建产物位于：

```text
.runtime\build\release\视频文字稿工作台-0.1.0-x64.exe
```

构建命令：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/build-desktop.ps1 -Installer
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/test-desktop.ps1
```

安装包没有购买代码签名证书，Windows 可能显示“未知发布者”。实际安装、旧数据复用和卸载保留数据的人工验收状态见 `docs/desktop-validation.md`。

当前仓库已经接通第一阶段的本机处理链路：链接导入、后台任务调度、平台信息与字幕读取、媒体缓存下载、FFmpeg 音频提取、完整音频 ASR、字幕与 ASR 融合，以及四类文字内容的查看和手工优化稿保存。平台扫码会话、收藏夹导入、任务分页和安全删除也已接入界面。当前电脑已经安装项目内 faster-whisper 和 CUDA 运行组件，并下载 Whisper large-v3 模型；本机 GPU ASR 已验证，但真实视频全流程、真实扫码和收藏夹读取仍待手动验收。自动 LLM 整理、导出和设置页尚未完成。

## 当前已验证范围

- 项目运行路径统一解析到项目内 `.runtime`。
- C盘目标、`.runtime-escape` 兄弟前缀和 `..` 路径逃逸会被拒绝。
- 启动入口会覆盖父进程中指向C盘的缓存与临时目录设置。
- 预检会创建并立即删除零字节探针，验证 `.runtime/temp` 的实际写权限。
- `.runtime`、`.venv`、`frontend/node_modules`、密钥和本地环境文件均被Git忽略。
- 后端项目依赖安装在 E 盘 `.venv`，前端依赖安装在 E 盘 `frontend/node_modules`。
- SQLite数据库位于 `.runtime/database/app.db`，启用了外键、WAL和busy timeout。
- `start.ps1` 启动前执行路径预检，依赖缺失时明确停止，不会自动安装。
- 统一测试覆盖运行目录、后端、数据库迁移、静态检查、前端测试和生产构建。
- 任务支持等待、处理、暂停、成功、失败和取消状态；失败任务可单独重试。
- 应用启动会把上次异常退出遗留的“处理中”任务恢复为“等待”并记录事件。
- 本地线程执行器在检查点响应暂停和取消；单任务异常不会阻塞其他任务。
- 后台任务管线已接通，固定按预检、元数据、平台字幕、媒体下载、音频提取、完整 ASR 和字幕融合的顺序运行。
- 缺少本地 ASR 时不会下载视频；任务会立即失败并显示可重试的中文原因。
- 开始、暂停、取消和重试接口已经由本地线程执行器调度；应用重启会恢复遗留的处理中任务。
- 完整媒体和音频缓存由校验标记决定是否复用，数据库只记录已完成且位于项目 `.runtime` 内的文件。
- 本地 ASR 使用进程级 GPU 互斥锁，ASR 与后续模型步骤不会并行占用显存；真实处理器和模型尚未安装。
- B站和抖音适配器可识别长链/短链，并把解析器结果转换为统一视频、字幕和媒体对象。
- 短链限制最多3次跳转，拒绝环回、本机、私网及DNS解析到私网的目标。
- 平台元数据、字幕和错误转换主要使用离线固定样本验证；两种抖音链接格式已真实验证导入，B站真实链接和完整媒体处理仍未验证。
- 已安装yt-dlp 2026.07.04；下载器使用项目内缓存、`.part`续传、校验后复用和协作取消，当前仅通过离线假执行器验证。
- 已实际使用 D 盘现有FFmpeg 8.0.1生成1秒合成媒体，并验证转换结果为16 kHz、单声道、PCM WAV。
- 离线 ASR 框架已验证：统一输入输出、完整 WAV 路径校验、分段时间轴和全文生成均有自动化测试。
- 本地 ASR 默认配置为`large-v3`、CUDA和`int8_float16`；低显存配置及GPU互斥、取消和错误转换已有测试。
- 本机 GPU ASR 已验证：RTX 4060 Laptop、CTranslate2 4.8.1 和 faster-whisper 1.2.1 成功加载项目内模型，并对 E 盘2秒合成音频完成一次真实 CUDA 推理。
- OpenAI兼容 ASR 通过本机模拟服务器验证，覆盖完整音频 multipart 请求、时间轴解析、重试和密钥脱敏；测试没有访问真实网络或上传真实音频。
- 服务器音频上传必须使用一次性许可，许可绑定任务、音频校验值、服务地址和模型；本地失败后的服务器回退默认关闭。
- ASR分段和全文可在单个数据库事务内替换，写入失败会保留旧结果；融合稿和优化稿不会被ASR重跑覆盖。
- 字幕-ASR 融合核心已验证：固定样本覆盖顺序对齐、字幕漂移、漏句补充、同源回声去重、数字和否定词差异以及双候选冲突标记。
- 融合稿、融合段和冲突可在单个数据库事务内替换，保存失败会完整保留旧结果；平台字幕和ASR原始分段不会被修改。
- 四类文字内容读取与手工优化稿已验证：平台字幕、完整 ASR、融合原始稿和优化稿可在右侧标签页切换。
- 融合稿中的冲突时间段会同时显示平台候选和 ASR 候选；优化稿可复制融合稿、编辑、保存或清空，不会修改三类原始内容。
- 任务处理中前端每两秒刷新一次，等待上一次请求结束后才发起下一次；切换任务前会确认未保存的优化稿修改。
- 文字稿详情会过滤模型信息中名称含 key、token、secret、authorization 或 cookie 的字段。
- B站和抖音账号区域只会打开平台官方登录页供用户手动扫码登录，不在应用中收集密码，也不绕过验证码。
- 浏览器会话分别保存在 `.runtime/browsers/bilibili` 和 `.runtime/browsers/douyin`，Cookie 不返回前端或写入日志。
- 收藏夹导入支持选择平台、收藏夹和视频，导入时继续按“平台 + 视频 ID”去重；真实账号读取仍待扫码验证。
- 任务列表由后台分页，每页 10 条，支持状态筛选、标题/作者搜索、封面和无封面占位。
- 只有已取消任务可以彻底删除；删除涵盖视频、字幕、ASR、稿件、冲突、导出和项目内媒体文件，数据库失败时恢复文件。
- 已完成任务进入独立详情页；平台字幕、ASR 结果、融合原始稿和优化稿均支持一键复制，优化稿复制当前未保存内容。

运行零依赖测试：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/test-runtime.ps1
```

运行全部项目检查：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/test.ps1
```

初始化或升级 E 盘数据库：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/init-database.ps1
```

检查依赖和启动路径但不启动服务：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/start.ps1 -CheckOnly -Json
```

启动本机后端和前端：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/start.ps1
```

前端地址为 `http://127.0.0.1:5173`，后端健康接口为 `http://127.0.0.1:8000/api/health`。

## 扫码登录与收藏夹导入

普通公开视频链接不需要 Playwright Chromium。扫码登录和收藏夹读取需要先安装项目专用浏览器；浏览器只安装到 `.runtime/browsers`。先查看固定版本、预计下载量、预计落盘量、目标位置和批准码：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/install-component.ps1 -Component playwright -DryRun
```

当前清单为 Playwright `1.62.0`、Chromium `151.0.7922.34`，预计下载约 250 MB、落盘约 650 MB。确认清单后，使用输出中的八位批准码执行安装：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/install-component.ps1 -Component playwright -ApprovalCode <八位批准码>
```

启动应用后，在左侧“平台账号”中选择 B站或抖音并点击“扫码登录”。应用会打开真实浏览器窗口，用户在平台官方页面手动扫码；遇到验证码时必须由用户自行完成。登录状态变为“已登录”后读取收藏夹，勾选视频并导入。登录失效时重新扫码，不会自动绕过安全验证。

任务列表固定每页 10 条。已取消任务的“删除”按钮是彻底删除且不可恢复；确认前请确保不再需要相应媒体和稿件。

运行实际写权限预检：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/preflight.ps1
```

查看机器可读结果：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/preflight.ps1 -Json
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/bootstrap.ps1 -Json
```

## E盘运行目录

启动脚本根据自身位置解析项目根目录，不硬编码当前中文路径。运行目录结构如下：

```text
.runtime/
├── cache/
│   ├── pip/
│   ├── uv/
│   ├── npm/
│   ├── huggingface/
│   ├── torch/
│   ├── cuda/
│   ├── yt-dlp/
│   └── python-bytecode/
├── temp/
├── python/
├── uv-tools/
├── npm-global/
├── models/
│   ├── whisper/
│   └── ollama/
├── browsers/
├── ffmpeg/
├── media/
│   ├── video/
│   └── audio/
├── database/
├── exports/
└── logs/
```

以下变量在进程级别被强制指向 `.runtime`，不会永久修改用户或系统环境：

- `TEMP`
- `TMP`
- `PIP_CACHE_DIR`
- `UV_CACHE_DIR`
- `npm_config_cache`
- `HF_HOME`
- `TORCH_HOME`
- `OLLAMA_MODELS`
- `PLAYWRIGHT_BROWSERS_PATH`
- `CUDA_CACHE_PATH`
- `XDG_CACHE_HOME`
- `UV_PYTHON_INSTALL_DIR`
- `UV_TOOL_DIR`
- `NPM_CONFIG_PREFIX`
- `PYTHONPYCACHEPREFIX`

## 大型下载批准

大型下载必须单独确认。入口会先显示下载清单：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/install-component.ps1 -Component python311 -DryRun
```

当前退出码约定：

- 退出码 2：已显示清单，等待显式批准。
- 退出码 3：批准码与当前清单不匹配。
- 退出码 4：批准正确，但该大型组件当前尚未开放自动安装。
- 退出码 10：应用依赖尚未安装，安全启动入口已停止。

批准码绑定组件、版本、来源、预计大小和目标路径。任何字段变化都会使旧批准码失效。清单禁止包含 API Key、Cookie、密码、令牌或带凭据的URL。

## Python与磁盘占用

- 基础解释器复用电脑已有的 C 盘64位Python 3.11.15，只读引用，不会再下载一份Python。
- 项目自己的 `.venv` 位于 E 盘；不会复用其他项目的虚拟环境。
- 已安装FastAPI、Uvicorn、SQLAlchemy、Alembic、Pydantic Settings、HTTPX及测试工具。
- 已安装yt-dlp；程序文件位于E盘项目虚拟环境，缓存位于`.runtime/cache/yt-dlp`。
- 已安装Vue、Vite、TypeScript和Vitest；`frontend/node_modules`实测约81 MB，npm缓存位于 `.runtime/cache/npm`。
- C 盘现有基础解释器和全局npm命令可能被调用，但项目新增包、缓存、数据库、构建产物和媒体不会写入C盘。

## FFmpeg配置

本机已验证以下 D 盘外部FFmpeg，无需复制或重新下载：

```text
D:\zhinengyuyin\ffmpeg-8.0.1-essentials_build\bin\ffmpeg.exe
D:\zhinengyuyin\ffmpeg-8.0.1-essentials_build\bin\ffprobe.exe
```

后端支持通过`VTW_FFMPEG_PATH`和`VTW_FFPROBE_PATH`配置现有工具。外部工具本身可以位于 D 盘；它生成的视频、音频、缓存和临时文件仍必须位于 E 盘项目`.runtime`。若以后由本项目下载FFmpeg，目标必须是`.runtime/ffmpeg`，且下载前仍需用户确认。

## 尚未完成或验证

- 已安装 faster-whisper 1.2.1、CTranslate2 4.8.1 和项目内 CUDA/cuDNN 运行组件。
- Whisper large-v3 模型已下载到 `.runtime/models/whisper/large-v3`，主体文件约2.88 GB。
- 真实视频全流程仍未验证；自动化完整管线测试使用本机假执行器、固定字幕和固定识别结果，GPU冒烟测试只证明模型和显卡运行环境可用。
- 真实视频内容融合尚未验证：当前使用人工构造样本和数据库集成测试，尚未取得真实模型输出与平台字幕进行质量验收。
- 任务 API 和前端按钮已经接入媒体处理管线；若以后本地 ASR 依赖缺失，预检会阻止下载并把任务标记为失败。
- NVIDIA驱动能够看到 RTX 4060 Laptop；项目使用 E 盘虚拟环境内的 CUDA/cuDNN 运行库，不依赖系统级 CUDA Toolkit。
- 尚未安装Ollama，也未下载7B/8B本地LLM文稿整理模型。
- 尚未安装 Playwright Chromium；扫码登录和收藏夹真实读取因此尚未验证，普通链接流程不受影响。
- 尚未调用任何真实服务器API，也未上传音频或文字；当前服务器ASR只使用本机模拟响应验证。
- 尚未对B站执行真实链接验收，也未对抖音或B站完成媒体下载、ASR、融合和文稿整理的全流程验证。

创建或检查 E 盘虚拟环境：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/create-venv.ps1 -DryRun -Json
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/create-venv.ps1 -Create -Json
```

该操作不下载或复制 Python。大型模型、浏览器、CUDA组件和其他大型依赖仍会在安装前报告预计下载量、E盘落盘量和缓存目标，并分别再次确认。

## 产品约束

应用只处理用户本人有权访问的内容，不绕过平台权限、验证码、登录或访问控制。默认本地运行；任何音频或文字上传服务器前都必须明确提示并获得确认。第一版不使用Docker、WSL、云部署或付费API。
