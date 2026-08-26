[CmdletBinding()]
param(
    [switch]$SkipWriteProbe,
    [switch]$CheckOnly,
    [switch]$Json,
    [string]$ProjectRoot
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

Import-Module (Join-Path $PSScriptRoot 'lib\RuntimeStorage.psm1') -Force
$projectRoot = if ($ProjectRoot) {
    [IO.Path]::GetFullPath($ProjectRoot)
} else {
    [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
}
$layout = Initialize-RuntimeStorage $projectRoot
Set-RuntimeEnvironment $layout
$preflight = Invoke-RuntimePreflight $layout -SkipWriteProbe:$SkipWriteProbe
if (-not $preflight.ok) {
    if ($Json) {
        [pscustomobject]@{ ok = $false; error = '运行目录预检失败，应用未启动。' } |
            ConvertTo-Json -Depth 4 -Compress
    } else {
        Write-Error '运行目录预检失败，应用未启动。'
    }
    exit 1
}

$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
$nodeModules = Join-Path $projectRoot 'frontend\node_modules'
$frontendRoot = Join-Path $projectRoot 'frontend'
if (-not (Test-Path -LiteralPath $python -PathType Leaf) -or
    -not (Test-Path -LiteralPath $nodeModules -PathType Container)) {
    $message = '应用依赖尚未安装；未调用 Python、npm 或下载器。'
    if ($Json) {
        [pscustomobject]@{ ok = $false; error = $message } | ConvertTo-Json -Compress
    } else {
        Write-Output $message
    }
    exit 10
}

$npm = (Get-Command npm.cmd -ErrorAction Stop).Source
$browserExecutable = Get-ChildItem -LiteralPath $layout.Browsers -Filter 'chrome.exe' -File -Recurse `
    -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -match '[\\/]chromium-\d+[\\/]chrome-win(?:64)?[\\/]chrome\.exe$' } |
    Select-Object -First 1
$backendArguments = @(
    '-m','uvicorn','--app-dir','backend','app.web:app',
    '--host','127.0.0.1','--port','8000'
)
$frontendArguments = @('run','dev','--','--host','127.0.0.1')
$result = [ordered]@{
    ok = $true
    servicesStarted = $false
    backend = [ordered]@{
        executable = $python
        arguments = $backendArguments
        url = 'http://127.0.0.1:8000'
    }
    frontend = [ordered]@{
        executable = $npm
        arguments = $frontendArguments
        workingDirectory = $frontendRoot
        url = 'http://127.0.0.1:5173'
    }
    environment = [ordered]@{
        TEMP = $env:TEMP
        npm_config_cache = $env:npm_config_cache
    }
    browser = [ordered]@{
        installed = $null -ne $browserExecutable
        target = $layout.Browsers
        executable = if ($browserExecutable) { $browserExecutable.FullName } else { $null }
    }
}

if (-not $CheckOnly) {
    $backend = Start-Process -FilePath $python `
        -ArgumentList $backendArguments `
        -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru
    $frontend = Start-Process -FilePath $npm `
        -ArgumentList $frontendArguments `
        -WorkingDirectory $frontendRoot -WindowStyle Hidden -PassThru
    $result.servicesStarted = $true
    $result.backend.processId = $backend.Id
    $result.frontend.processId = $frontend.Id
}

if ($Json) {
    [pscustomobject]$result | ConvertTo-Json -Depth 4 -Compress
} elseif ($CheckOnly) {
    Write-Output '启动检查通过；后端和前端依赖均位于 E 盘项目目录。'
    if (-not $result.browser.installed) {
        Write-Output 'Playwright Chromium 尚未安装；普通链接处理可用，扫码登录暂不可用。'
    }
} else {
    Write-Output "应用已启动：$($result.frontend.url)"
}
