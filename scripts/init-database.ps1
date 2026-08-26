[CmdletBinding()]
param([string]$ProjectRoot)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($ProjectRoot)) {
    $ProjectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
}

Import-Module (Join-Path $PSScriptRoot 'lib\RuntimeStorage.psm1') -Force
$root = [IO.Path]::GetFullPath($ProjectRoot)
$layout = Initialize-RuntimeStorage $root
Set-RuntimeEnvironment $layout
$env:PYTHONPATH = Join-Path $root 'backend'
$alembic = Join-Path $root '.venv\Scripts\alembic.exe'
if (-not (Test-Path -LiteralPath $alembic -PathType Leaf)) {
    throw "Project Alembic executable is missing: $alembic"
}
Push-Location $root
try {
    & $alembic upgrade head
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
finally {
    Pop-Location
}
Write-Output "Database initialized at $($layout.Database)"
