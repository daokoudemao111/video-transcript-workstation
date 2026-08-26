# 项目基础与 E 盘存储护栏实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在安装任何项目依赖前，建立可测试的 Windows 启动入口，强制所有项目大文件、缓存和临时数据写入项目 E 盘 `.runtime`，并对大型下载实施显式批准门控。

**Architecture:** 使用一个无第三方依赖的 PowerShell 模块作为路径与环境变量的唯一事实来源。预检脚本验证目录边界、实际环境变量和可执行工具解析；下载门控只生成并核验批准令牌，本批次不下载任何组件。所有行为先由独立 PowerShell 测试脚本覆盖，后续 Python/Vue 服务只消费这些已经验证的路径约束。

**Tech Stack:** PowerShell 7.6、Git、Windows 文件系统；本批次不安装 Python/npm 依赖。

## Global Constraints

- 目标系统为 Windows 本机，不使用 Docker、WSL 或云部署。
- 项目根目录是 `E:\company\xiangmu\bilibili，抖音视频抓取`；实现不得硬编码该完整路径，而应从脚本位置解析根目录。
- `.runtime`、Python虚拟环境、前端依赖、视频、音频、数据库、模型、浏览器、FFmpeg、缓存、临时文件和导出均须位于项目 E 盘目录。
- 必须设置 `TEMP`、`TMP`、`PIP_CACHE_DIR`、`UV_CACHE_DIR`、`npm_config_cache`、`HF_HOME`、`TORCH_HOME`、`OLLAMA_MODELS`、`PLAYWRIGHT_BROWSERS_PATH`、`CUDA_CACHE_PATH`、`XDG_CACHE_HOME`。
- 同时设置 `UV_PYTHON_INSTALL_DIR`、`UV_TOOL_DIR`、`NPM_CONFIG_PREFIX` 和 `PYTHONPYCACHEPREFIX`，避免隐性写入C盘。
- 安装大型组件或模型前必须显示来源、版本、预计下载大小、预计落盘大小和目标绝对路径，并等待确认。
- 本计划不下载 Python、CUDA依赖、Whisper/Ollama模型或Playwright浏览器。
- 所有新行为采用测试先行；不得把未经运行的检查标记为通过。

---

## File Map

- `.gitignore`：阻止运行数据、虚拟环境、前端依赖、密钥和本地设置进入Git。
- `.gitattributes`：固定脚本与文档换行策略，降低Windows协作噪声。
- `scripts/lib/RuntimeStorage.psm1`：解析运行目录、验证路径、设置进程环境和生成目录。
- `scripts/preflight.ps1`：执行只读/轻量目录预检并输出机器可读结果。
- `scripts/lib/DownloadApproval.psm1`：构造下载清单、计算确认摘要、核验显式批准。
- `scripts/install-component.ps1`：展示组件清单和批准要求；本批次只支持 `-DryRun`。
- `scripts/bootstrap.ps1`：统一入口；先设置环境、再预检，绝不在护栏前启动包管理器。
- `scripts/start.ps1`：未来应用启动入口的安全占位；本批次只运行护栏并说明应用尚未安装。
- `scripts/test-runtime.ps1`：零依赖测试入口。
- `tests/runtime/TestHarness.ps1`：最小断言与临时测试目录工具。
- `tests/runtime/RuntimeStorage.Tests.ps1`：路径和环境变量测试。
- `tests/runtime/Preflight.Tests.ps1`：预检成功及失败测试。
- `tests/runtime/DownloadApproval.Tests.ps1`：大型下载批准门控测试。
- `tests/runtime/Bootstrap.Tests.ps1`：启动顺序和无下载副作用测试。
- `README.md`：仅记录本批次已验证能力、运行命令和后续审批点。

---

### Task 1: Git忽略规则与零依赖测试框架

**Files:**
- Create: `.gitignore`
- Create: `.gitattributes`
- Create: `tests/runtime/TestHarness.ps1`
- Create: `scripts/test-runtime.ps1`
- Test: `tests/runtime/RepositoryPolicy.Tests.ps1`

**Interfaces:**
- Consumes: Git仓库根目录。
- Produces: `Invoke-TestCase -Name <string> -Script <scriptblock>`、`Assert-True`、`Assert-Equal`、`Assert-Throws`；后续任务的测试统一使用这些函数。

- [ ] **Step 1: 先写仓库策略失败测试**

`tests/runtime/RepositoryPolicy.Tests.ps1` 必须读取仓库根目录，并断言 `.gitignore` 至少包含以下精确规则：

```powershell
. (Join-Path $PSScriptRoot 'TestHarness.ps1')

$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))

Invoke-TestCase 'runtime and secrets are ignored' {
    $rules = Get-Content -LiteralPath (Join-Path $repoRoot '.gitignore')
    foreach ($required in @(
        '/.runtime/', '/.venv/', '/frontend/node_modules/',
        '/.env', '/.env.local', '*.key', '*.pem'
    )) {
        Assert-True ($required -cin $rules) "missing .gitignore rule: $required"
    }
}

Invoke-TestCase 'runtime artifacts are not tracked' {
    $tracked = @(& git -C $repoRoot ls-files '.runtime/**')
    Assert-Equal 0 $tracked.Count 'Git must not track .runtime artifacts'
}
```

- [ ] **Step 2: 运行测试并确认失败**

Run:

```powershell
pwsh -NoProfile -File tests/runtime/RepositoryPolicy.Tests.ps1
```

Expected: FAIL，原因是 `.gitignore` 或测试框架尚不存在；不得为了跳过失败而预先创建运行目录。

- [ ] **Step 3: 实现测试框架和仓库策略**

`tests/runtime/TestHarness.ps1` 实现：

```powershell
Set-StrictMode -Version Latest
$script:TestFailures = 0

function Assert-True([bool]$Condition, [string]$Message) {
    if (-not $Condition) { throw $Message }
}

function Assert-Equal($Expected, $Actual, [string]$Message) {
    if ($Expected -ne $Actual) {
        throw "$Message (expected=$Expected actual=$Actual)"
    }
}

function Assert-Throws([scriptblock]$Script, [string]$MessagePattern) {
    try { & $Script; throw 'Expected script to throw' }
    catch {
        if ($_.Exception.Message -eq 'Expected script to throw') { throw }
        if ($_.Exception.Message -notmatch $MessagePattern) {
            throw "Unexpected error: $($_.Exception.Message)"
        }
    }
}

function Invoke-TestCase([string]$Name, [scriptblock]$Script) {
    try { & $Script; Write-Host "PASS $Name" -ForegroundColor Green }
    catch {
        $script:TestFailures += 1
        Write-Host "FAIL $Name -- $($_.Exception.Message)" -ForegroundColor Red
    }
}

function Complete-TestRun {
    if ($script:TestFailures -gt 0) { exit 1 }
}
```

`.gitignore` 精确包含：

```gitignore
/.runtime/
/.venv/
/frontend/node_modules/
/frontend/dist/
/.env
/.env.local
*.key
*.pem
*.log
__pycache__/
*.py[cod]
.pytest_cache/
.coverage
htmlcov/
```

`.gitattributes` 精确包含：

```gitattributes
* text=auto
*.ps1 text eol=crlf
*.psm1 text eol=crlf
*.py text eol=lf
*.ts text eol=lf
*.vue text eol=lf
*.md text eol=lf
```

在每个 `*.Tests.ps1` 末尾调用 `Complete-TestRun`。`scripts/test-runtime.ps1` 依次执行 `tests/runtime/*.Tests.ps1`，收集所有退出码，任何一个非零则整体非零；使用 `& pwsh -NoProfile -File $test.FullName`，不得通过字符串执行命令。

- [ ] **Step 4: 运行并确认通过**

Run:

```powershell
pwsh -NoProfile -File scripts/test-runtime.ps1
git check-ignore .runtime/example.bin .venv/pyvenv.cfg frontend/node_modules/example
git diff --check
```

Expected: 所有仓库策略测试 PASS；三个示例路径均显示为已忽略；`git diff --check` 无输出。

- [ ] **Step 5: 提交**

```powershell
git add .gitignore .gitattributes scripts/test-runtime.ps1 tests/runtime
git commit -m "test: establish runtime safety test harness"
```

---

### Task 2: 运行路径解析与环境变量封锁

**Files:**
- Create: `scripts/lib/RuntimeStorage.psm1`
- Test: `tests/runtime/RuntimeStorage.Tests.ps1`

**Interfaces:**
- Consumes: `-ProjectRoot <string>`，必须是现有E盘项目目录。
- Produces: `Get-RuntimeLayout([string]) -> [hashtable]`、`Assert-PathInsideProject([string],[string],[string])`、`Initialize-RuntimeStorage([string],[switch]) -> [hashtable]`、`Set-RuntimeEnvironment([hashtable])`。

- [ ] **Step 1: 写路径边界和环境失败测试**

覆盖以下具体用例：

```powershell
. (Join-Path $PSScriptRoot 'TestHarness.ps1')
$module = Join-Path $PSScriptRoot '..\..\scripts\lib\RuntimeStorage.psm1'
Import-Module $module -Force
$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))

Invoke-TestCase 'layout keeps every managed path inside runtime' {
    $layout = Get-RuntimeLayout $repoRoot
    foreach ($entry in $layout.GetEnumerator()) {
        if ($entry.Key -ne 'ProjectRoot') {
            Assert-PathInsideProject $layout.RuntimeRoot $entry.Value $entry.Key
        }
    }
}

Invoke-TestCase 'sibling prefix is rejected' {
    $runtime = Join-Path $repoRoot '.runtime'
    $sibling = Join-Path $repoRoot '.runtime-escape\model.bin'
    Assert-Throws { Assert-PathInsideProject $runtime $sibling 'model' } 'outside managed runtime root'
}

Invoke-TestCase 'C drive target is rejected' {
    Assert-Throws {
        Assert-PathInsideProject (Join-Path $repoRoot '.runtime') 'C:\model-cache\large.bin' 'model'
    } 'outside managed runtime root'
}

Invoke-TestCase 'environment variables use exact layout paths' {
    $layout = Initialize-RuntimeStorage $repoRoot
    Set-RuntimeEnvironment $layout
    $expected = @{
        TEMP=$layout.Temp; TMP=$layout.Temp; PIP_CACHE_DIR=$layout.PipCache;
        UV_CACHE_DIR=$layout.UvCache; npm_config_cache=$layout.NpmCache;
        HF_HOME=$layout.HuggingFaceCache; TORCH_HOME=$layout.TorchCache;
        OLLAMA_MODELS=$layout.OllamaModels; PLAYWRIGHT_BROWSERS_PATH=$layout.Browsers;
        CUDA_CACHE_PATH=$layout.CudaCache; XDG_CACHE_HOME=$layout.CacheRoot;
        UV_PYTHON_INSTALL_DIR=$layout.PythonInstall; UV_TOOL_DIR=$layout.UvTools;
        NPM_CONFIG_PREFIX=$layout.NpmPrefix; PYTHONPYCACHEPREFIX=$layout.PythonBytecode
    }
    foreach ($item in $expected.GetEnumerator()) {
        Assert-Equal $item.Value ([Environment]::GetEnvironmentVariable($item.Key, 'Process')) $item.Key
    }
}
Complete-TestRun
```

另加用例验证路径比较大小写不敏感、`..` 被规范化后不能逃逸、目录创建具有幂等性，且项目根盘符不是 `E:` 时明确失败。

- [ ] **Step 2: 运行并确认模块缺失导致失败**

```powershell
pwsh -NoProfile -File tests/runtime/RuntimeStorage.Tests.ps1
```

Expected: FAIL，`RuntimeStorage.psm1` 不存在或目标函数未定义。

- [ ] **Step 3: 实现唯一运行路径映射**

`Get-RuntimeLayout` 返回以下键和值；每个值都通过 `[IO.Path]::GetFullPath()` 规范化：

```powershell
@{
    ProjectRoot      = $root
    RuntimeRoot      = "$root\.runtime"
    CacheRoot        = "$root\.runtime\cache"
    Temp             = "$root\.runtime\temp"
    PipCache         = "$root\.runtime\cache\pip"
    UvCache          = "$root\.runtime\cache\uv"
    NpmCache         = "$root\.runtime\cache\npm"
    HuggingFaceCache = "$root\.runtime\cache\huggingface"
    TorchCache       = "$root\.runtime\cache\torch"
    CudaCache        = "$root\.runtime\cache\cuda"
    PythonBytecode   = "$root\.runtime\cache\python-bytecode"
    PythonInstall    = "$root\.runtime\python"
    UvTools          = "$root\.runtime\uv-tools"
    NpmPrefix        = "$root\.runtime\npm-global"
    WhisperModels    = "$root\.runtime\models\whisper"
    OllamaModels     = "$root\.runtime\models\ollama"
    Browsers         = "$root\.runtime\browsers"
    Ffmpeg           = "$root\.runtime\ffmpeg"
    Video            = "$root\.runtime\media\video"
    Audio            = "$root\.runtime\media\audio"
    Database         = "$root\.runtime\database"
    Exports          = "$root\.runtime\exports"
    Logs             = "$root\.runtime\logs"
}
```

`Assert-PathInsideProject` 使用 `Path.GetRelativePath(root, candidate)`，拒绝相对结果等于 `..`、以 `..\` 开头或是绝对路径；比较使用 `OrdinalIgnoreCase`。先验证规范化项目根盘符严格为 `E:`，再创建目录。不得用简单 `StartsWith()` 判定父子关系。

`Set-RuntimeEnvironment` 只设置进程级环境变量，不永久修改用户或系统环境。所有映射取自传入layout，不允许二次拼接。

- [ ] **Step 4: 运行边界测试并检查实际目录**

```powershell
pwsh -NoProfile -File tests/runtime/RuntimeStorage.Tests.ps1
pwsh -NoProfile -Command "Import-Module ./scripts/lib/RuntimeStorage.psm1; `$p=Initialize-RuntimeStorage (Get-Location).Path; `$p.GetEnumerator() | Sort-Object Key | Format-Table"
git status --short --ignored
```

Expected: 测试全部 PASS；所有显示路径位于项目 `.runtime`；Git只以 `!! .runtime/` 显示运行目录，不列出其中工件。

- [ ] **Step 5: 提交**

```powershell
git add scripts/lib/RuntimeStorage.psm1 tests/runtime/RuntimeStorage.Tests.ps1
git commit -m "feat: enforce project-local runtime paths"
```

---

### Task 3: 可审计的启动预检

**Files:**
- Modify: `scripts/lib/RuntimeStorage.psm1`
- Create: `scripts/preflight.ps1`
- Test: `tests/runtime/Preflight.Tests.ps1`

**Interfaces:**
- Consumes: `preflight.ps1 [-ProjectRoot <path>] [-Json] [-SkipWriteProbe]`。
- Produces: `Invoke-RuntimePreflight([hashtable]$Layout, [switch]$SkipWriteProbe) -> [pscustomobject]`；脚本退出码0/1；对象字段 `ok`、`projectRoot`、`runtimeRoot`、`checks[]`，每个check包含 `name`、`ok`、`message`。

- [ ] **Step 1: 写预检失败测试**

测试通过独立进程运行脚本并解析JSON：

```powershell
$output = & pwsh -NoProfile -File $preflight -ProjectRoot $repoRoot -Json
Assert-Equal 0 $LASTEXITCODE 'safe project preflight exit code'
$result = $output | ConvertFrom-Json
Assert-True $result.ok 'safe project must pass preflight'
Assert-Equal 'E:' ([IO.Path]::GetPathRoot($result.runtimeRoot).TrimEnd('\')) 'runtime drive'
```

还必须覆盖：

- 使用临时构造的 `C:\...` 项目根时退出1，消息含 `Project root must be on E:`。
- 将进程 `npm_config_cache` 故意设为C盘后，预检先调用安全环境设置并报告最终值在 `.runtime`，证明启动入口会覆盖危险继承值。
- `-SkipWriteProbe` 不创建探针文件。
- 默认模式创建并删除零字节探针，运行后无残留。
- JSON模式 stdout 只能包含合法JSON，诊断不得污染机器输出。

- [ ] **Step 2: 运行并确认失败**

```powershell
pwsh -NoProfile -File tests/runtime/Preflight.Tests.ps1
```

Expected: FAIL，`scripts/preflight.ps1` 尚不存在。

- [ ] **Step 3: 实现预检顺序**

在 `RuntimeStorage.psm1` 中实现并导出 `Invoke-RuntimePreflight`，由脚本调用。脚本必须严格按以下顺序：

1. 从 `$PSScriptRoot\..` 或参数解析项目根。
2. 导入 `RuntimeStorage.psm1`。
3. `Initialize-RuntimeStorage`。
4. `Set-RuntimeEnvironment`，覆盖父进程中的危险默认值。
5. 验证每个受管路径位于运行根。
6. 验证进程环境变量与layout完全一致。
7. 默认在 `.runtime/temp` 创建随机探针后删除，验证写权限。
8. 输出人类表格或单个压缩JSON对象。
9. 任一检查失败退出1，否则退出0。

不得调用 `python`、`uv`、`pip`、`node`、`npm`、`ollama` 或 `playwright`，因为这些工具可能在护栏建立前访问默认缓存。

- [ ] **Step 4: 运行自动化与人工可读预检**

```powershell
pwsh -NoProfile -File tests/runtime/Preflight.Tests.ps1
pwsh -NoProfile -File scripts/preflight.ps1
pwsh -NoProfile -File scripts/preflight.ps1 -Json | ConvertFrom-Json | Format-List
```

Expected: 测试 PASS；人类输出所有检查为PASS；JSON可解析且 `ok=True`。

- [ ] **Step 5: 提交**

```powershell
git add scripts/preflight.ps1 tests/runtime/Preflight.Tests.ps1
git add scripts/lib/RuntimeStorage.psm1
git commit -m "feat: add runtime storage preflight"
```

---

### Task 4: 大型下载清单和显式批准门控

**Files:**
- Create: `scripts/lib/DownloadApproval.psm1`
- Create: `scripts/install-component.ps1`
- Test: `tests/runtime/DownloadApproval.Tests.ps1`

**Interfaces:**
- Consumes: 组件清单 `{ Name, Version, Source, DownloadBytes, InstalledBytes, TargetPath }`。
- Produces: `New-DownloadManifest`、`Get-ManifestApprovalCode`、`Assert-DownloadApproved`；安装入口参数 `-Component <python311|faster-whisper-cuda|whisper-large-v3|ollama|local-llm|playwright> -DryRun [-ApprovalCode]`。

- [ ] **Step 1: 写批准门控失败测试**

覆盖以下断言：

```powershell
$manifest = New-DownloadManifest -Name 'whisper-large-v3' -Version 'pinned-test' `
    -Source 'https://huggingface.co/example' -DownloadBytes 3221225472 `
    -InstalledBytes 3221225472 -TargetPath $layout.WhisperModels -RuntimeRoot $layout.RuntimeRoot
$code = Get-ManifestApprovalCode $manifest
Assert-True ($code -match '^[A-F0-9]{8}$') 'approval code format'
Assert-Throws { Assert-DownloadApproved $manifest '' } 'Explicit approval required'
Assert-Throws { Assert-DownloadApproved $manifest '00000000' } 'Approval code does not match'
Assert-Equal $true (Assert-DownloadApproved $manifest $code) 'matching approval code'
```

还需验证：目标落到 C 盘或 `.runtime-escape` 时清单创建失败；清单输出包含人类可读GiB、绝对目标和来源；任意字段变化都会改变批准码；API Key或Cookie字段不得被清单接受或打印。

- [ ] **Step 2: 运行并确认失败**

```powershell
pwsh -NoProfile -File tests/runtime/DownloadApproval.Tests.ps1
```

Expected: FAIL，批准模块和入口尚不存在。

- [ ] **Step 3: 实现确定性清单摘要**

`New-DownloadManifest` 先调用 `Assert-PathInsideProject`。规范字段按固定顺序序列化为UTF-8 JSON，`Get-ManifestApprovalCode` 对JSON计算SHA-256并返回前8位大写十六进制。批准只对当前完整清单有效；版本、大小、来源或目标变化后旧码必须失效。

`install-component.ps1` 本批次包含组件元数据注册表，但版本和大小必须标记为计划时估算，并在实际安装计划中重新核验。入口行为：

1. 运行环境初始化与预检。
2. 显示清单和批准码。
3. 没有 `-ApprovalCode` 时返回退出码2，表示等待批准。
4. 错误批准码返回退出码3。
5. 正确批准码但本批次实现仍仅允许 `-DryRun`；不带 `-DryRun` 返回退出码4并说明“安装实现属于对应后续计划”。
6. 任何路径都不得执行网络请求或包管理器。

- [ ] **Step 4: 验证无下载副作用**

```powershell
pwsh -NoProfile -File tests/runtime/DownloadApproval.Tests.ps1
pwsh -NoProfile -File scripts/install-component.ps1 -Component python311 -DryRun
git status --short --ignored
```

Expected: 测试PASS；命令显示大小、来源、E盘目标和批准码后以等待批准状态退出；`.runtime` 中没有安装包、模型或浏览器文件。

- [ ] **Step 5: 提交**

```powershell
git add scripts/lib/DownloadApproval.psm1 scripts/install-component.ps1 tests/runtime/DownloadApproval.Tests.ps1
git commit -m "feat: require approval for large downloads"
```

---

### Task 5: 安全启动入口与副作用顺序

**Files:**
- Create: `scripts/bootstrap.ps1`
- Create: `scripts/start.ps1`
- Test: `tests/runtime/Bootstrap.Tests.ps1`

**Interfaces:**
- Consumes: `bootstrap.ps1 [-Json]`、`start.ps1`。
- Produces: bootstrap只初始化环境并运行预检；start在后端尚未安装时返回明确状态，不尝试自动安装。

- [ ] **Step 1: 写启动顺序失败测试**

测试在一个新的PowerShell进程中执行bootstrap，并要求JSON包含：

```json
{
  "ok": true,
  "stage": "runtime-ready",
  "packageManagersInvoked": false,
  "downloadsStarted": false
}
```

另外在测试前给 `TEMP`、`UV_CACHE_DIR` 和 `npm_config_cache` 注入C盘值，bootstrap结果必须显示覆盖后的E盘值。记录 `.runtime` 文件快照，执行前后除目录和预检探针外不得出现新文件。`start.ps1` 必须以退出码10返回，并显示“应用依赖尚未安装；请执行获批的下一批计划”，不能调用npm或Python。

- [ ] **Step 2: 运行并确认失败**

```powershell
pwsh -NoProfile -File tests/runtime/Bootstrap.Tests.ps1
```

Expected: FAIL，启动脚本不存在。

- [ ] **Step 3: 实现bootstrap和start**

`bootstrap.ps1` 直接调用模块函数，而不是启动一个无法把环境变量传回父进程的预检子进程；其顺序固定为：解析项目根、初始化目录、设置进程环境、调用 Task 3 已导出的 `Invoke-RuntimePreflight`、输出结果。`preflight.ps1` 和bootstrap必须共同消费该函数，不复制检查逻辑。

`start.ps1` 同样先初始化环境并预检，然后检查 `.venv/Scripts/python.exe` 和 `frontend/node_modules`。本批次两者不存在时打印下一步说明并退出10；不得自行触发安装。

- [ ] **Step 4: 运行全部零依赖测试**

```powershell
pwsh -NoProfile -File scripts/test-runtime.ps1
pwsh -NoProfile -File scripts/bootstrap.ps1 -Json
pwsh -NoProfile -File scripts/start.ps1
git diff --check
```

Expected: 所有测试PASS；bootstrap JSON为 `runtime-ready`；start明确退出10；无下载或包管理器副作用；`git diff --check` 无输出。

- [ ] **Step 5: 提交**

```powershell
git add scripts/bootstrap.ps1 scripts/start.ps1 scripts/lib/RuntimeStorage.psm1 tests/runtime/Bootstrap.Tests.ps1
git commit -m "feat: add guarded project startup"
```

---

### Task 6: 本批次README与最终验证

**Files:**
- Create: `README.md`
- Test: `tests/runtime/Documentation.Tests.ps1`

**Interfaces:**
- Consumes: 已实现的脚本和实际检查输出。
- Produces: 用户可以在不安装依赖的情况下验证E盘护栏；文档明确区分“已完成”与“计划中”。

- [ ] **Step 1: 写文档失败测试**

测试README包含以下精确主题和命令：

- `当前已验证范围`
- `尚未安装或验证`
- `pwsh -NoProfile -File scripts/preflight.ps1`
- `pwsh -NoProfile -File scripts/test-runtime.ps1`
- `.runtime` 与全部强制环境变量名称
- “大型下载必须单独确认”
- 当前FFmpeg位于D盘且仅作为外部候选，尚未复制到项目
- CUDA驱动可见但本地ASR尚未实际验证

- [ ] **Step 2: 运行并确认失败**

```powershell
pwsh -NoProfile -File tests/runtime/Documentation.Tests.ps1
```

Expected: FAIL，README尚不存在或内容不完整。

- [ ] **Step 3: 编写诚实的阶段文档**

README只描述实际运行验证过的存储护栏，列出当前环境观察、预检/测试命令、目录含义、退出码2/3/4/10，以及下一阶段将请求的Python 3.11下载批准。不得写“应用已可处理视频”“CUDA ASR可用”或“Ollama已配置”。

- [ ] **Step 4: 执行完整验证并保存证据摘要**

```powershell
pwsh -NoProfile -File scripts/test-runtime.ps1
pwsh -NoProfile -File scripts/preflight.ps1
pwsh -NoProfile -File scripts/bootstrap.ps1 -Json
git check-ignore .runtime/probe.bin .venv/probe frontend/node_modules/probe
git diff --check
git status --short --branch
```

Expected: 所有测试PASS；预检PASS；bootstrap报告无下载；三个路径均被Git忽略；diff检查无输出；工作树仅包含本任务预期文档改动。

- [ ] **Step 5: 提交**

```powershell
git add README.md tests/runtime/Documentation.Tests.ps1
git commit -m "docs: document runtime storage safeguards"
```

---

## Batch Completion Gate

批次01只有满足以下全部条件才可声明完成：

- 零依赖测试入口实际返回0。
- C盘、兄弟前缀和 `..` 逃逸测试实际失败且错误明确。
- 所有强制环境变量在新进程中实际解析到 `.runtime`。
- `.runtime`、`.venv` 和 `node_modules` 均被Git忽略。
- 预检和bootstrap没有调用包管理器或网络。
- 大型下载没有发生；批准清单仅完成门控测试。
- README准确区分已验证与未验证能力。
- Git工作树干净。

达到该门槛后，下一批先重新探测可下载的 Python 3.11 版本和体积，向用户显示下载及落盘估算和 `.runtime/python` 目标，获得批准后才创建项目Python环境与Vue工程。
