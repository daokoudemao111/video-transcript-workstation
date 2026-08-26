Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Get-NormalizedPath {
    param([Parameter(Mandatory)][string]$Path)

    return [IO.Path]::GetFullPath($Path).TrimEnd([IO.Path]::DirectorySeparatorChar, [IO.Path]::AltDirectorySeparatorChar)
}

function Get-RuntimeLayout {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$ProjectRoot,
        [string]$RuntimeRoot
    )

    $root = Get-NormalizedPath $ProjectRoot
    $drive = [IO.Path]::GetPathRoot($root).TrimEnd('\', '/')
    if (-not [string]::Equals($drive, 'E:', [StringComparison]::OrdinalIgnoreCase)) {
        throw "Project root must be on E: (actual: $root)"
    }

    $runtimeRoot = if ([string]::IsNullOrWhiteSpace($RuntimeRoot)) {
        [IO.Path]::GetFullPath((Join-Path $root '.runtime'))
    } else {
        Get-NormalizedPath $RuntimeRoot
    }
    $runtimeDriveRoot = [IO.Path]::GetPathRoot($runtimeRoot).TrimEnd('\', '/')
    if ([string]::Equals($runtimeRoot.TrimEnd('\', '/'), $runtimeDriveRoot, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Runtime root cannot be a drive root: $runtimeRoot"
    }
    if (Test-Path -LiteralPath $runtimeRoot -PathType Leaf) {
        throw "Runtime root must be a directory: $runtimeRoot"
    }
    foreach ($protected in @($env:WINDIR, $env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:ProgramData)) {
        if (-not [string]::IsNullOrWhiteSpace($protected) -and
            [string]::Equals((Get-NormalizedPath $protected), $runtimeRoot, [StringComparison]::OrdinalIgnoreCase)) {
            throw "Runtime root cannot be a Windows system directory: $runtimeRoot"
        }
    }
    return @{
        ProjectRoot      = $root
        RuntimeRoot      = $runtimeRoot
        CacheRoot        = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'cache'))
        Temp             = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'temp'))
        PipCache         = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'cache\pip'))
        UvCache          = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'cache\uv'))
        NpmCache         = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'cache\npm'))
        HuggingFaceCache = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'cache\huggingface'))
        TorchCache       = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'cache\torch'))
        CudaCache        = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'cache\cuda'))
        PythonBytecode   = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'cache\python-bytecode'))
        PythonInstall    = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'python'))
        UvTools          = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'uv-tools'))
        NpmPrefix        = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'npm-global'))
        WhisperModels    = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'models\whisper'))
        OllamaModels     = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'models\ollama'))
        Browsers         = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'browsers'))
        Ffmpeg           = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'ffmpeg'))
        Video            = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'media\video'))
        Audio            = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'media\audio'))
        Database         = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'database'))
        Exports          = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'exports'))
        Logs             = [IO.Path]::GetFullPath((Join-Path $runtimeRoot 'logs'))
    }
}

function Assert-PathInsideProject {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$RuntimeRoot,
        [Parameter(Mandatory)][string]$CandidatePath,
        [Parameter(Mandatory)][string]$Purpose
    )

    $root = Get-NormalizedPath $RuntimeRoot
    $candidate = Get-NormalizedPath $CandidatePath
    # 兼容 .NET Framework 4.8 / 4.6（无 GetRelativePath）的路径包含判断
    $rootTrim = $root.TrimEnd([IO.Path]::DirectorySeparatorChar, [IO.Path]::AltDirectorySeparatorChar)
    $candidateTrim = $candidate.TrimEnd([IO.Path]::DirectorySeparatorChar, [IO.Path]::AltDirectorySeparatorChar)
    $inside = [string]::Equals($rootTrim, $candidateTrim, [StringComparison]::OrdinalIgnoreCase) -or
        $candidateTrim.StartsWith($rootTrim + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)

    if (-not $inside) {
        throw "$Purpose is outside managed runtime root: $candidate"
    }
    return $candidate
}

function Initialize-RuntimeStorage {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$ProjectRoot,
        [string]$RuntimeRoot
    )

    $layout = Get-RuntimeLayout $ProjectRoot -RuntimeRoot $RuntimeRoot
    foreach ($entry in $layout.GetEnumerator()) {
        if ($entry.Key -eq 'ProjectRoot') {
            continue
        }
        Assert-PathInsideProject $layout.RuntimeRoot $entry.Value $entry.Key | Out-Null
        New-Item -ItemType Directory -Path $entry.Value -Force | Out-Null
    }
    $marker = Join-Path $layout.RuntimeRoot '.vtw-runtime.json'
    $expectedMarker = [ordered]@{
        application = 'video-transcript-workbench'
        schema_version = 1
    } | ConvertTo-Json -Compress
    if (Test-Path -LiteralPath $marker -PathType Leaf) {
        $currentMarker = Get-Content -LiteralPath $marker -Raw | ConvertFrom-Json
        if ($currentMarker.application -ne 'video-transcript-workbench' -or
            $currentMarker.schema_version -ne 1) {
            throw "Runtime marker belongs to another application: $marker"
        }
    }
    else {
        $temporaryMarker = Join-Path $layout.RuntimeRoot ".vtw-runtime-$([guid]::NewGuid().ToString('N')).tmp"
        [IO.File]::WriteAllText($temporaryMarker, $expectedMarker, [Text.UTF8Encoding]::new($false))
        Move-Item -LiteralPath $temporaryMarker -Destination $marker
    }
    return $layout
}

function Set-RuntimeEnvironment {
    [CmdletBinding()]
    param([Parameter(Mandatory)][hashtable]$Layout)

    $variables = @{
        TEMP                     = $Layout.Temp
        TMP                      = $Layout.Temp
        PIP_CACHE_DIR            = $Layout.PipCache
        UV_CACHE_DIR             = $Layout.UvCache
        npm_config_cache         = $Layout.NpmCache
        HF_HOME                  = $Layout.HuggingFaceCache
        TORCH_HOME               = $Layout.TorchCache
        OLLAMA_MODELS            = $Layout.OllamaModels
        PLAYWRIGHT_BROWSERS_PATH = $Layout.Browsers
        CUDA_CACHE_PATH          = $Layout.CudaCache
        XDG_CACHE_HOME           = $Layout.CacheRoot
        UV_PYTHON_INSTALL_DIR    = $Layout.PythonInstall
        UV_TOOL_DIR              = $Layout.UvTools
        NPM_CONFIG_PREFIX        = $Layout.NpmPrefix
        PYTHONPYCACHEPREFIX      = $Layout.PythonBytecode
    }
    foreach ($item in $variables.GetEnumerator()) {
        [Environment]::SetEnvironmentVariable($item.Key, $item.Value, 'Process')
    }
}

function Get-RuntimeEnvironmentMap {
    param([Parameter(Mandatory)][hashtable]$Layout)

    return [ordered]@{
        TEMP                     = $Layout.Temp
        TMP                      = $Layout.Temp
        PIP_CACHE_DIR            = $Layout.PipCache
        UV_CACHE_DIR             = $Layout.UvCache
        npm_config_cache         = $Layout.NpmCache
        HF_HOME                  = $Layout.HuggingFaceCache
        TORCH_HOME               = $Layout.TorchCache
        OLLAMA_MODELS            = $Layout.OllamaModels
        PLAYWRIGHT_BROWSERS_PATH = $Layout.Browsers
        CUDA_CACHE_PATH          = $Layout.CudaCache
        XDG_CACHE_HOME           = $Layout.CacheRoot
        UV_PYTHON_INSTALL_DIR    = $Layout.PythonInstall
        UV_TOOL_DIR              = $Layout.UvTools
        NPM_CONFIG_PREFIX        = $Layout.NpmPrefix
        PYTHONPYCACHEPREFIX      = $Layout.PythonBytecode
    }
}

function Invoke-RuntimePreflight {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][hashtable]$Layout,
        [switch]$SkipWriteProbe
    )

    $checks = [Collections.Generic.List[object]]::new()
    foreach ($entry in $Layout.GetEnumerator()) {
        if ($entry.Key -eq 'ProjectRoot') { continue }
        try {
            Assert-PathInsideProject $Layout.RuntimeRoot $entry.Value $entry.Key | Out-Null
            $checks.Add([pscustomobject]@{ name="path:$($entry.Key)"; ok=$true; message=$entry.Value })
        }
        catch {
            $checks.Add([pscustomobject]@{ name="path:$($entry.Key)"; ok=$false; message=$_.Exception.Message })
        }
    }

    foreach ($item in (Get-RuntimeEnvironmentMap $Layout).GetEnumerator()) {
        $actual = [Environment]::GetEnvironmentVariable($item.Key, 'Process')
        $matches = [string]::Equals($actual, $item.Value, [StringComparison]::OrdinalIgnoreCase)
        $checks.Add([pscustomobject]@{ name="environment:$($item.Key)"; ok=$matches; message=$actual })
    }

    if ($SkipWriteProbe) {
        $checks.Add([pscustomobject]@{ name='runtime-write-probe'; ok=$true; message='skipped' })
    }
    else {
        $probe = Join-Path $Layout.Temp ".preflight-$([guid]::NewGuid().ToString('N')).tmp"
        try {
            [IO.File]::WriteAllBytes($probe, [byte[]]::new(0))
            $checks.Add([pscustomobject]@{ name='runtime-write-probe'; ok=$true; message=$Layout.Temp })
        }
        catch {
            $checks.Add([pscustomobject]@{ name='runtime-write-probe'; ok=$false; message=$_.Exception.Message })
        }
        finally {
            if (Test-Path -LiteralPath $probe) { Remove-Item -LiteralPath $probe -Force }
        }
    }

    return [pscustomobject]@{
        ok          = -not ($checks.ok -contains $false)
        projectRoot = $Layout.ProjectRoot
        runtimeRoot = $Layout.RuntimeRoot
        checks      = @($checks)
    }
}

function Resolve-ExistingPython311 {
    [CmdletBinding()]
    param(
        [string]$PythonCommand = 'python',
        [string]$ProjectRoot
    )

    $python = Get-Command $PythonCommand -ErrorAction Stop
    $probe = @'
import json, platform, pathlib, sys
base = pathlib.Path(getattr(sys, "_base_executable", sys.executable)).resolve()
print(json.dumps({
    "implementation": platform.python_implementation(),
    "version": platform.python_version(),
    "architecture": platform.architecture()[0],
    "sourceExecutable": str(pathlib.Path(sys.executable).resolve()),
    "baseExecutable": str(base),
    "baseExists": base.is_file(),
}))
'@
    # 写入临时 .py 文件再执行：PowerShell 5.1 把含双引号+换行的多行字符串
    # 传给原生命令（-c）时会被截断损坏，导致 python 报 NameError
    $tempRoot = if (-not [string]::IsNullOrWhiteSpace($env:TEMP)) { $env:TEMP } else { [IO.Path]::GetTempPath() }
    $probeFile = Join-Path $tempRoot ".vtw-python-probe-$([guid]::NewGuid().ToString('N')).py"
    [IO.File]::WriteAllText($probeFile, $probe, [Text.UTF8Encoding]::new($false))
    try {
        $output = & $python.Source $probeFile
        if ($LASTEXITCODE -ne 0) { throw 'Unable to inspect existing Python interpreter' }
    }
    finally {
        Remove-Item -LiteralPath $probeFile -Force -ErrorAction SilentlyContinue
    }
    $data = $output | ConvertFrom-Json
    if ($data.implementation -ne 'CPython') { throw 'Existing interpreter must be CPython' }
    if (-not $data.version.StartsWith('3.11.')) { throw "Existing Python must be 3.11 (actual: $($data.version))" }
    if ($data.architecture -ne '64bit') { throw "Existing Python must be 64-bit (actual: $($data.architecture))" }
    if (-not $data.baseExists -or -not (Test-Path -LiteralPath $data.baseExecutable -PathType Leaf)) {
        throw "Existing Python base executable does not exist: $($data.baseExecutable)"
    }
    # .NET Framework 没有 string.Contains(string, StringComparison) 重载，用 IndexOf 兼容 5.1
    $isAnotherVenv = -not [string]::IsNullOrEmpty($data.baseExecutable) -and
        $data.baseExecutable.IndexOf('hermes-agent\venv', [StringComparison]::OrdinalIgnoreCase) -ge 0
    if ($isAnotherVenv) {
        throw 'Another project virtual environment cannot be used as the base interpreter'
    }

    $venvTarget = $null
    if (-not [string]::IsNullOrWhiteSpace($ProjectRoot)) {
        $root = Get-NormalizedPath $ProjectRoot
        $drive = [IO.Path]::GetPathRoot($root).TrimEnd('\', '/')
        if (-not [string]::Equals($drive, 'E:', [StringComparison]::OrdinalIgnoreCase)) {
            throw "Project root must be on E: (actual: $root)"
        }
        $venvTarget = [IO.Path]::GetFullPath((Join-Path $root '.venv'))
        if (-not [string]::Equals([IO.Path]::GetDirectoryName($venvTarget), $root, [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Virtual environment target must be the project .venv directory'
        }
    }
    return [pscustomobject]@{
        Implementation   = $data.implementation
        Version          = $data.version
        Architecture     = $data.architecture
        SourceExecutable = [IO.Path]::GetFullPath($data.sourceExecutable)
        BaseExecutable   = [IO.Path]::GetFullPath($data.baseExecutable)
        VenvTarget       = $venvTarget
    }
}

Export-ModuleMember -Function @(
    'Get-RuntimeLayout',
    'Assert-PathInsideProject',
    'Initialize-RuntimeStorage',
    'Set-RuntimeEnvironment',
    'Invoke-RuntimePreflight',
    'Resolve-ExistingPython311'
)
