[CmdletBinding()]
param(
    [Parameter(Mandatory, Position = 0)]
    [ValidateNotNullOrEmpty()]
    [string]$Destination,

    # 连同 .venv 一起拷贝（约 2.4GB）。默认不带：新机器上可用 scripts\create-venv.ps1 重建。
    [switch]$IncludeVenv,

    # 连同 frontend\desktop 的 node_modules 一起拷贝（默认只拷源码，新机器 npm install 重建）。
    [switch]$IncludeNodeModules,

    # 连同 .runtime\cache（pip/uv/npm/yt-dlp 等缓存）一起拷贝。默认不带，缓存可再生。
    [switch]$IncludeCache,

    # 不拷贝 .git 提交历史。默认会拷贝，保留完整 git 历史。
    [switch]$SkipGit,

    # 微信/QQ 传输用：把打包结果压成多卷 7z，每卷上限 SplitMB 兆字节。
    # 微信单个文件约 1GB、QQ 约 2GB，建议微信用 900、QQ 用 1500。
    [ValidateRange(100, 4096)]
    [int]$SplitMB = 0,

    # 不需要装 7-Zip 的分卷方式：大文件（超过 SplitRawMB 的）切成纯字节分片，
    # 其余文件压成一个 zip（用 Windows 自带功能，无需第三方软件）。
    # 新电脑把全部文件放同一文件夹，双击 _发送分卷 里的 合并.bat 即可还原。
    # 三选一：-SplitMB / -SplitRawMB / -SingleZip 不要同时用。
    [ValidateRange(200, 3800)]
    [int]$SplitRawMB = 0,

    # 单个 zip（适合 QQ 新版"闪传"，单文件最大 10GB）：
    # 整个包压成一个 项目迁移包.zip，不需要 7-Zip，新电脑右键"全部解压缩"即可。
    [switch]$SingleZip
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$destRoot    = [IO.Path]::GetFullPath($Destination)

function Assert-RobocopyOk([string]$what) {
    $code = $LASTEXITCODE
    if ($code -ge 8) {
        throw "robocopy 失败（退出码 $code）：$what"
    }
    Write-Host "  [OK] $what" -ForegroundColor Green
}

function Get-DirSizeBytes([string]$path) {
    $sum = (Get-ChildItem -LiteralPath $path -Recurse -File -Force -ErrorAction SilentlyContinue |
        Measure-Object -Property Length -Sum).Sum
    if ($null -eq $sum) { return 0 }
    return [long]$sum
}

function Format-Gb([long]$bytes) {
    return ('{0:N2} GB' -f ($bytes / 1GB))
}

Write-Host '===== 项目迁移打包 =====' -ForegroundColor Cyan
Write-Host "项目根目录 : $projectRoot"
Write-Host "目标根目录 : $destRoot"

# ---- 1. 校验目标目录 ----
if ($destRoot.TrimEnd('\') -eq $projectRoot.TrimEnd('\')) {
    throw '目标目录不能与项目根目录相同。'
}
$insideRoot = $destRoot.StartsWith($projectRoot.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)
if ($insideRoot -and $env:VTW_MIGRATE_ALLOW_INSIDE_ROOT -ne '1') {
    throw '目标目录不能位于项目目录内部。如需分阶段迁移请先拷贝到外部路径。'
}
if ($insideRoot) {
    Write-Warning '检测到目标位于项目目录内部（测试模式开关已开启），将跳过对目标目录自身的拷贝以避免递归。'
}

if (Test-Path -LiteralPath $destRoot) {
    $existing = @(Get-ChildItem -LiteralPath $destRoot -Force -ErrorAction SilentlyContinue)
    if ($existing.Count -gt 0) {
        throw "目标目录已存在且非空：$destRoot （请使用空目录或新路径）"
    }
}
else {
    New-Item -ItemType Directory -Path $destRoot -Force | Out-Null
    Write-Host "已创建目标目录：$destRoot"
}

$baseArgs = @('/E', '/MT:16', '/R:1', '/W:1', '/NFL', '/NDL', '/NP')

# ---- 2. 源代码 + 根目录文件（排除可再生/重型目录） ----
# 注意：robocopy /XD 的相对路径（含反斜杠）在某些版本上不生效，
# 因此这里统一使用绝对路径排除，保证行为一致。
function Add-Exclude([string]$relative) {
    return (Join-Path $projectRoot $relative)
}
$excludeDirs = [System.Collections.Generic.List[string]]::new()
@('.git', '.venv', '.runtime', '.worktrees', '.superpowers', '.ruff_cache', '__pycache__') |
    ForEach-Object { $excludeDirs.Add((Add-Exclude $_)) }
if (-not $IncludeNodeModules) {
    @('frontend\node_modules', 'frontend\dist', 'desktop\node_modules', 'desktop\dist') |
        ForEach-Object { $excludeDirs.Add((Add-Exclude $_)) }
}
@('desktop\release', 'desktop\build', 'packaging\build', 'packaging\tools', 'packaging\backend-dist') |
    ForEach-Object { $excludeDirs.Add((Add-Exclude $_)) }
# 防止目标目录位于源目录内部时发生递归拷贝
$excludeDirs.Add($destRoot)

Write-Host '---- 拷贝源代码与根目录文件 ----'
& robocopy $projectRoot $destRoot @baseArgs /XD @($excludeDirs) /XF *.pyc *.log
Assert-RobocopyOk '源代码与根目录文件'

# ---- 3. git 提交历史 ----
$gitDir = Join-Path $projectRoot '.git'
if (-not $SkipGit -and (Test-Path -LiteralPath $gitDir)) {
    Write-Host '---- 拷贝 .git 提交历史 ----'
    & robocopy $gitDir (Join-Path $destRoot '.git') @baseArgs
    Assert-RobocopyOk '.git 提交历史'
}
else {
    Write-Host '---- 跳过 .git（已用 -SkipGit 或不存在）----' -ForegroundColor Yellow
}

# ---- 4. .runtime 中的必要数据（数据库/媒体/模型/浏览器/FFmpeg 目录/导出） ----
Write-Host '---- 拷贝 .runtime 必要数据 ----'
$runtimeKeep = @('database', 'media', 'models', 'browsers', 'ffmpeg', 'exports')
foreach ($name in $runtimeKeep) {
    $src = Join-Path $projectRoot ".runtime\$name"
    if (Test-Path -LiteralPath $src) {
        $extraArgs = @()
        if ($name -eq 'models') {
            # 排除 HuggingFace 下载残留缓存（*.incomplete 未完成文件），约 3.9GB，不影响模型加载
            $hfCache = Join-Path $src 'whisper\large-v3\.cache'
            if (Test-Path -LiteralPath $hfCache) {
                $extraArgs = @('/XD', $hfCache)
            }
        }
        & robocopy $src (Join-Path $destRoot ".runtime\$name") @baseArgs @extraArgs
        Assert-RobocopyOk ".runtime\$name"
    }
    else {
        Write-Host "  [跳过] .runtime\$name 不存在" -ForegroundColor Yellow
    }
}
if ($IncludeCache -and (Test-Path -LiteralPath (Join-Path $projectRoot '.runtime\cache'))) {
    & robocopy (Join-Path $projectRoot '.runtime\cache') (Join-Path $destRoot '.runtime\cache') @baseArgs
    Assert-RobocopyOk '.runtime\cache（缓存）'
}
else {
    Write-Host "  [跳过] .runtime\cache 与其余 .runtime 内容（缓存/测试残留/构建产物可再生）" -ForegroundColor Yellow
}

# ---- 5. 可选：.venv 与 node_modules ----
if ($IncludeVenv -and (Test-Path -LiteralPath (Join-Path $projectRoot '.venv'))) {
    Write-Host '---- 拷贝 .venv（-IncludeVenv）----'
    & robocopy (Join-Path $projectRoot '.venv') (Join-Path $destRoot '.venv') @baseArgs
    Assert-RobocopyOk '.venv'
}
else {
    Write-Host '---- 跳过 .venv（新机器用 scripts\create-venv.ps1 -Create 重建）----' -ForegroundColor Yellow
}
if ($IncludeNodeModules) {
    foreach ($pair in @(@('frontend', 'frontend\node_modules'), @('desktop', 'desktop\node_modules'))) {
        $src = Join-Path $projectRoot $pair[1]
        if (Test-Path -LiteralPath $src) {
            & robocopy $src (Join-Path $destRoot $pair[1]) @baseArgs
            Assert-RobocopyOk $pair[1]
        }
    }
}

# ---- 6. 生成新电脑部署说明 ----
$docPath = Join-Path $destRoot 'MIGRATE-NEW-MACHINE.md'
$sourceName = Split-Path $projectRoot -Leaf
$doc = @'
# 新电脑部署说明（由 scripts/migrate-project.ps1 自动生成）

源项目：__SOURCE_NAME__
迁移时间：__MIGRATE_TIME__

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
'@
$doc = $doc.Replace('__SOURCE_NAME__', $sourceName)
$doc = $doc.Replace('__MIGRATE_TIME__', (Get-Date).ToString('yyyy-MM-dd HH:mm'))
[System.IO.File]::WriteAllText($docPath, $doc, [System.Text.UTF8Encoding]::new($false))
Write-Host "  [OK] 已生成部署说明：$docPath"

# ---- 7. （可选）微信/QQ 传输用分卷压缩包 ----
# 三种传输模式三选一，不能混用
$modeCount = 0
if ($SplitMB -gt 0) { $modeCount++ }
if ($SplitRawMB -gt 0) { $modeCount++ }
if ($SingleZip) { $modeCount++ }
if ($modeCount -gt 1) {
    throw '请勿同时使用 -SplitMB / -SplitRawMB / -SingleZip，只能三选一。'
}
if ($SplitMB -gt 0) {
    Write-Host "---- 生成分卷压缩包（每卷 ≤ $SplitMB MB）----"
    $sevenZip = $null
    $cmd = Get-Command 7z.exe -ErrorAction SilentlyContinue
    if ($cmd) { $sevenZip = $cmd.Source }
    if (-not $sevenZip) {
        foreach ($p in @('C:\Program Files\7-Zip\7z.exe',
                         'C:\Program Files (x86)\7-Zip\7z.exe',
                         (Join-Path $env:LOCALAPPDATA 'Programs\7-Zip\7z.exe'))) {
            if (Test-Path -LiteralPath $p) { $sevenZip = $p; break }
        }
    }

    $splitDir = Join-Path $destRoot '_发送分卷'
    New-Item -ItemType Directory -Path $splitDir -Force | Out-Null

    if (-not $sevenZip) {
        Write-Warning '未找到 7-Zip。分卷压缩需要先安装 7-Zip（免费）：https://www.7-zip.org/'
        Write-Warning '安装后重新运行本命令（加 -SplitMB），或手动执行下面任意一条：'
        Write-Warning "  7z a -v${SplitMB}m -mx=3 -y -sah -x!_发送分卷 `"$splitDir\项目迁移包.7z`" `"$destRoot\*`""
        Write-Warning '  若用 WinRAR：rar a -v900m -m1 -ep1 "目标目录\..\项目迁移包.rar" "目标目录\*"'
        Write-Warning '（注意：压缩包不要生成在被压缩的目录里面，否则会把自己包进去。）'
    }
    else {
        Write-Host "使用 7-Zip：$sevenZip"
        # -sah 确保包含 .git/.env 等隐藏文件
        & $sevenZip a -t7z ("-v${SplitMB}m") -mx=3 -y -sah ("-x!_发送分卷") (Join-Path $splitDir '项目迁移包.7z') (Join-Path $destRoot '*') 2>&1 | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Warning "7-Zip 分卷失败（退出码 $LASTEXITCODE）。目标目录本身仍然完整，可改用移动硬盘拷贝。"
        }
        else {
            $parts = @(Get-ChildItem -LiteralPath $splitDir -Filter '项目迁移包.7z.*' -File | Sort-Object Name)
            $manifest = Join-Path $splitDir '发送清单.txt'
            $lines = New-Object System.Collections.Generic.List[string]
            $lines.Add('微信/QQ 传输分卷清单（按顺序全部发送，漏一个都无法解压）')
            $lines.Add('')
            for ($i = 0; $i -lt $parts.Count; $i++) {
                $lines.Add(('第 {0}/{1} 卷：{2}  ({3} MB)' -f ($i + 1), $parts.Count, $parts[$i].Name, [math]::Round($parts[$i].Length / 1MB)))
            }
            $lines.Add('')
            $lines.Add('新电脑解压：把全部卷下载到同一个文件夹，然后执行：')
            $lines.Add('  7z x 项目迁移包.7z.001')
            $lines.Add('解压后按 MIGRATE-NEW-MACHINE.md 继续。')
            [System.IO.File]::WriteAllLines($manifest, $lines, [System.Text.UTF8Encoding]::new($false))
            Write-Host "  [OK] 共 $($parts.Count) 个分卷，位于：$splitDir" -ForegroundColor Green
            Write-Host "  [OK] 发送清单：$manifest" -ForegroundColor Green
        }
    }
}

# ---- 7b. （可选）免 7-Zip 分卷：大文件切分片 + 其余打包 zip ----
if ($SplitRawMB -gt 0 -and $SplitMB -eq 0) {
    Write-Host "---- 免安装分卷（大文件分片 ≤ $SplitRawMB MB，其余打 zip）----"
    $splitDir = Join-Path $destRoot '_发送分卷'
    New-Item -ItemType Directory -Path $splitDir -Force | Out-Null
    $limit = [long]$SplitRawMB * 1MB
    $baseLen = $destRoot.TrimEnd('\').Length

    # 1) 收集所有文件，大文件单独切分片，其余进 zip
    Add-Type -AssemblyName System.IO.Compression | Out-Null
    Add-Type -AssemblyName System.IO.Compression.FileSystem | Out-Null
    $zipPath = Join-Path $splitDir '部分1-其余文件.zip'
    $zip = [System.IO.Compression.ZipFile]::Open($zipPath, [System.IO.Compression.ZipArchiveMode]::Create)
    $bigFiles = New-Object System.Collections.Generic.List[object]
    try {
        Get-ChildItem -LiteralPath $destRoot -Recurse -File -Force -ErrorAction SilentlyContinue |
            Where-Object { -not $_.FullName.StartsWith($splitDir + '\', [StringComparison]::OrdinalIgnoreCase) } |
            ForEach-Object {
            if ($_.Length -ge $limit) {
                $bigFiles.Add($_)
            }
            else {
                $rel = $_.FullName.Substring($baseLen).TrimStart('\').Replace('\', '/')
                [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
                    $zip, $_.FullName, $rel, [System.IO.Compression.CompressionLevel]::Optimal) | Out-Null
            }
        }
    }
    finally {
        $zip.Dispose()
    }
    Write-Host "  [OK] 其余文件已打包：$zipPath"

    # 2) 切分大文件（纯字节切割，不压缩，保证还原后与原文件完全一致）
    $chunkInfo = New-Object System.Collections.Generic.List[object]
    foreach ($bf in $bigFiles) {
        $rel = $bf.FullName.Substring($baseLen).TrimStart('\')
        $chunkBase = Join-Path $splitDir ($rel.Replace('\', '_').Replace(' ', '_'))
        $fs = [System.IO.File]::OpenRead($bf.FullName)
        $buf = New-Object byte[] (4MB)
        $idx = 1
        try {
            while ($fs.Position -lt $fs.Length) {
                $out = [System.IO.File]::Create(('{0}.part{1:D3}' -f $chunkBase, $idx))
                try {
                    $remaining = $limit
                    while ($remaining -gt 0 -and $fs.Position -lt $fs.Length) {
                        $toRead = [int][Math]::Min($buf.Length, $remaining)
                        $read = $fs.Read($buf, 0, $toRead)
                        if ($read -eq 0) { break }
                        $out.Write($buf, 0, $read)
                        $remaining -= $read
                    }
                }
                finally {
                    $out.Close()
                }
                $idx++
            }
        }
        finally {
            $fs.Close()
        }
        $chunkInfo.Add(@{ Rel = $rel; Base = $chunkBase; Count = $idx - 1; Size = $bf.Length })
        Write-Host "  [OK] $rel -> $($idx - 1) 个分片" -ForegroundColor Green
    }

    # 3) 生成合并脚本。
    #    合并.bat 只做一件事（纯 ASCII，避免 cmd 代码页问题）：
    #    调用 merge.ps1（UTF-8 带 BOM，PowerShell 原生处理中文路径）完成解压与合并。
    $ps1 = New-Object System.Collections.Generic.List[string]
    $ps1.Add('$ErrorActionPreference = "Stop"')
    $ps1.Add('Set-Location -LiteralPath $PSScriptRoot')
    $ps1.Add('Write-Host "==== 迁移包合并工具（新电脑上双击 合并.bat 运行）===="')
    $ps1.Add('try {')
    $ps1.Add('  Write-Host "[1/2] 正在解压其余文件..."')
    $ps1.Add("  Expand-Archive -LiteralPath '部分1-其余文件.zip' -DestinationPath '.' -Force")
    $ps1.Add('  Write-Host "[2/2] 正在合并大文件分片..."')
    foreach ($ci in $chunkInfo) {
        $targetRel = $ci.Rel
        $chunkLeaf = Split-Path $ci.Base -Leaf
        $ps1.Add("  `$out = [System.IO.File]::Create('$targetRel')")
        $ps1.Add('  try {')
        for ($i = 1; $i -le $ci.Count; $i++) {
            $chunkName = '{0}.part{1:D3}' -f $chunkLeaf, $i
            $ps1.Add("    `$in = [System.IO.File]::OpenRead('$chunkName'); try { `$in.CopyTo(`$out) } finally { `$in.Close() }")
        }
        $ps1.Add('  } finally { $out.Close() }')
        $ps1.Add("  `$size = (Get-Item -LiteralPath '$targetRel').Length")
        $ps1.Add("  if (`$size -ne $($ci.Size)) { throw '合并后大小不一致，请检查分片是否完整' }")
        $ps1.Add("  Write-Host ('  已还原 {0}  ({1} MB)' -f '$targetRel', [math]::Round($($ci.Size) / 1MB))")
    }
    $ps1.Add('  Write-Host "完成！所有文件已还原，按 MIGRATE-NEW-MACHINE.md 继续。"')
    $ps1.Add('} catch {')
    $ps1.Add('  Write-Host ("合并失败: " + $_.Exception.Message) -ForegroundColor Red')
    $ps1.Add('  Write-Host "请确认 zip 和所有分片都在本文件夹且没有改名。"')
    $ps1.Add('  exit 1')
    $ps1.Add('}')
    $ps1Path = Join-Path $splitDir 'merge.ps1'
    [System.IO.File]::WriteAllText($ps1Path, ($ps1 -join "`r`n"), [System.Text.UTF8Encoding]::new($true))

    $bat = @(
        '@echo off',
        'cd /d "%~dp0"',
        'echo Merging migration package...',
        'powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0merge.ps1"',
        'pause'
    )
    $batPath = Join-Path $splitDir '合并.bat'
    [System.IO.File]::WriteAllText($batPath, ($bat -join "`r`n"), [System.Text.Encoding]::ASCII)

    # 4) 发送清单
    $manifest = Join-Path $splitDir '发送清单.txt'
    $lines = New-Object System.Collections.Generic.List[string]
    $lines.Add('QQ/微信 传输清单（下面的文件全部发送，漏一个都无法还原）')
    $lines.Add('')
    $lines.Add('  合并.bat')
    $lines.Add('  merge.ps1')
    $lines.Add('  部分1-其余文件.zip')
    foreach ($ci in $chunkInfo) {
        for ($i = 1; $i -le $ci.Count; $i++) {
            $f = '{0}.part{1:D3}' -f (Split-Path $ci.Base -Leaf), $i
            $len = (Get-Item -LiteralPath ('{0}.part{1:D3}' -f $ci.Base, $i)).Length
            $lines.Add(('  {0}  ({1} MB)' -f $f, [math]::Round($len / 1MB)))
        }
    }
    $lines.Add('')
    $lines.Add('新电脑：把以上全部文件下载到同一个文件夹，双击 合并.bat 自动还原。')
    [System.IO.File]::WriteAllLines($manifest, $lines, [System.Text.UTF8Encoding]::new($false))

    # 5) 在部署说明里追加免安装分卷的说明
    $note = @'

## 本包采用免安装分卷（无 7-Zip）

把 _发送分卷 里的全部文件（合并.bat、merge.ps1、zip、分片）下载到新电脑同一个文件夹，
双击 合并.bat 自动还原出本项目目录。
'@
    [System.IO.File]::AppendAllText($docPath, $note, [System.Text.UTF8Encoding]::new($false))

    Write-Host "  [OK] 合并脚本：$batPath" -ForegroundColor Green
    Write-Host "  [OK] 发送清单：$manifest" -ForegroundColor Green
}

# ---- 7c. （可选）单个 zip（QQ 新版"闪传"单文件最大 10GB，无需拆分） ----
if ($SingleZip -and $modeCount -eq 1) {
    Write-Host '---- 生成单个 zip（QQ 闪传，无需拆分）----'
    Add-Type -AssemblyName System.IO.Compression | Out-Null
    Add-Type -AssemblyName System.IO.Compression.FileSystem | Out-Null
    $zipPath = Join-Path $destRoot '项目迁移包.zip'
    $zip = [System.IO.Compression.ZipFile]::Open($zipPath, [System.IO.Compression.ZipArchiveMode]::Create)
    $baseLen = $destRoot.TrimEnd('\').Length
    try {
        Get-ChildItem -LiteralPath $destRoot -Recurse -File -Force -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -ne $zipPath } |
            ForEach-Object {
                $rel = $_.FullName.Substring($baseLen).TrimStart('\').Replace('\', '/')
                [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
                    $zip, $_.FullName, $rel, [System.IO.Compression.CompressionLevel]::Optimal) | Out-Null
            }
    }
    finally {
        $zip.Dispose()
    }

    $note = @'

## 本包为单个 zip（QQ 新版"闪传"单文件最大 10GB，无需拆分）

把 项目迁移包.zip 通过 QQ 闪传发送。新电脑右键"全部解压缩"即可还原出本项目目录，
不需要 7-Zip。解压后按本说明操作。
'@
    [System.IO.File]::AppendAllText($docPath, $note, [System.Text.UTF8Encoding]::new($false))
    $zipSize = (Get-Item -LiteralPath $zipPath).Length
    Write-Host "  [OK] 已生成单文件压缩包：$zipPath" -ForegroundColor Green
    Write-Host ("  [OK] 大小：{0} MB（QQ 闪传上限 10GB，单个文件即可发送）" -f [math]::Round($zipSize / 1MB))
}

# ---- 8. 汇总 ----
$total = 0L
foreach ($item in @($destRoot)) {
    $total += Get-DirSizeBytes $item
}
Write-Host ''
Write-Host '===== 迁移完成 =====' -ForegroundColor Cyan
Write-Host "目标目录      : $destRoot"
Write-Host "拷贝总量      : $(Format-Gb $total)"
Write-Host "部署说明      : MIGRATE-NEW-MACHINE.md"
if ($SplitMB -gt 0) {
    Write-Host "分卷位置      : $destRoot\_发送分卷（按 发送清单.txt 的顺序发送）"
    Write-Host '传输方式提醒：微信需经手机中转（同一微信号手机端转发）；QQ 可直接发给另一个 QQ 号（离线文件），更省事。'
}
elseif ($SplitRawMB -gt 0) {
    Write-Host "分卷位置      : $destRoot\_发送分卷（zip + 分片全部发送，新电脑双击 合并.bat 还原）"
    Write-Host '传输方式提醒：微信需经手机中转（同一微信号手机端转发）；QQ 可直接发给另一个 QQ 号（离线文件），更省事。'
}
elseif ($SingleZip) {
    Write-Host "单文件位置    : $destRoot\项目迁移包.zip（QQ 新版闪传直接发送这一个文件）"
    Write-Host '传输方式提醒：QQ 新版（Windows 9.9.19 / Mac 6.9.73 起）闪传单文件最大 10GB；微信仍建议手机中转。'
}
Write-Host '下一步：把整个目标目录拷贝到新电脑，按 MIGRATE-NEW-MACHINE.md 的步骤操作。'
