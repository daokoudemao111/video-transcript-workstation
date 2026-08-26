[CmdletBinding()]
param([string]$OutputRoot = '', [switch]$Installer)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
if (-not $OutputRoot) { $OutputRoot = Join-Path $projectRoot '.runtime\build' }
$OutputRoot = [IO.Path]::GetFullPath($OutputRoot)
New-Item -ItemType Directory -Force -Path $OutputRoot | Out-Null
$env:PYINSTALLER_CONFIG_DIR = Join-Path $projectRoot '.runtime\cache\pyinstaller'
Push-Location (Join-Path $projectRoot 'frontend'); npm run build; if ($LASTEXITCODE) { throw 'Frontend build failed' }; Pop-Location
Push-Location (Join-Path $projectRoot 'desktop'); npm run build; if ($LASTEXITCODE) { throw 'Electron main process build failed' }; Pop-Location
$spec = Join-Path $projectRoot 'packaging\backend.spec'
$dist = Join-Path $projectRoot 'packaging\backend-dist'
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue (Join-Path $projectRoot 'packaging\build'), $dist
& (Join-Path $projectRoot '.venv\Scripts\pyinstaller.exe') --noconfirm --clean --distpath $dist --workpath (Join-Path $projectRoot 'packaging\build') $spec
if ($LASTEXITCODE) { throw 'Backend packaging failed' }
if ($Installer) {
    $env:ELECTRON_BUILDER_CACHE = Join-Path $projectRoot '.runtime\cache\electron-builder'
    $env:ELECTRON_CACHE = Join-Path $projectRoot '.runtime\cache\electron'
    $env:electron_config_cache = $env:ELECTRON_CACHE
    Push-Location (Join-Path $projectRoot 'desktop')
    npm run dist
    if ($LASTEXITCODE) { throw 'Windows installer build failed' }
    Pop-Location
}
Write-Output "Build output: $OutputRoot"
