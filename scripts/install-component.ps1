[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('python311','faster-whisper-cuda','whisper-large-v3','ollama','local-llm','playwright')]
    [string]$Component,
    [switch]$DryRun,
    [string]$ApprovalCode
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

Import-Module (Join-Path $PSScriptRoot 'lib\RuntimeStorage.psm1') -Force
Import-Module (Join-Path $PSScriptRoot 'lib\DownloadApproval.psm1') -Force

$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$layout = Initialize-RuntimeStorage $projectRoot
Set-RuntimeEnvironment $layout
$preflight = Invoke-RuntimePreflight $layout -SkipWriteProbe
if (-not $preflight.ok) { throw 'Runtime preflight failed before component approval' }

# Planning estimates only. Every later installation plan must re-check source and sizes.
$registry = @{
    python311 = @{ Version='3.11 (version to be verified)'; Source='https://www.python.org/'; Download=30MB; Installed=150MB; Target=$layout.PythonInstall }
    'faster-whisper-cuda' = @{ Version='to be pinned'; Source='https://pypi.org/'; Download=2GB; Installed=4GB; Target=$layout.UvCache }
    'whisper-large-v3' = @{ Version='large-v3'; Source='https://huggingface.co/'; Download=3GB; Installed=3GB; Target=$layout.WhisperModels }
    ollama = @{ Version='to be pinned'; Source='https://ollama.com/'; Download=1GB; Installed=2GB; Target=$layout.OllamaModels }
    'local-llm' = @{ Version='Qwen 7B/8B Q4 candidate'; Source='https://ollama.com/library/'; Download=5GB; Installed=6GB; Target=$layout.OllamaModels }
    playwright = @{ Version='Playwright 1.62.0 / Chromium 151.0.7922.34'; Source='https://playwright.dev/'; Download=250MB; Installed=650MB; Target=$layout.Browsers }
}
$item = $registry[$Component]
$manifest = New-DownloadManifest -Name $Component -Version $item.Version -Source $item.Source `
    -DownloadBytes $item.Download -InstalledBytes $item.Installed -TargetPath $item.Target -RuntimeRoot $layout.RuntimeRoot `
    -Metadata @{ Estimate='planning-only' }

Write-Output (Format-DownloadManifest $manifest)
if ([string]::IsNullOrWhiteSpace($ApprovalCode)) {
    Write-Output 'Explicit approval required. No network request was started.'
    exit 2
}
try { Assert-DownloadApproved $manifest $ApprovalCode | Out-Null }
catch { Write-Error $_.Exception.Message; exit 3 }

if ($DryRun) {
    Write-Output 'Approval matches this planning manifest. Dry run only; no network request was started.'
    exit 0
}

if ($Component -ne 'playwright') {
    Write-Error 'Installation belongs to the corresponding later plan; this component cannot be downloaded here.'
    exit 4
}

$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    Write-Error '项目 Python 环境不存在，未开始下载浏览器。'
    exit 10
}
Write-Output "开始安装 Playwright Chromium 到：$($layout.Browsers)"
& $python -m playwright install --no-shell chromium
if ($LASTEXITCODE -ne 0) {
    Write-Error "Playwright Chromium 安装失败，退出码：$LASTEXITCODE"
    exit $LASTEXITCODE
}
$browser = Get-ChildItem -LiteralPath $layout.Browsers -Filter 'chrome.exe' -File -Recurse `
    -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -match '[\\/]chromium-\d+[\\/]chrome-win(?:64)?[\\/]chrome\.exe$' } |
    Select-Object -First 1
if (-not $browser) {
    Write-Error '安装命令结束，但未在 E 盘浏览器目录找到 Chromium。'
    exit 1
}
Write-Output "Playwright Chromium 已安装：$($browser.FullName)"
exit 0
