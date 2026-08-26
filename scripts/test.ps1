[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
Import-Module (Join-Path $PSScriptRoot 'lib\RuntimeStorage.psm1') -Force
$layout = Initialize-RuntimeStorage $projectRoot
Set-RuntimeEnvironment $layout

function Invoke-CheckedStep([string]$Name, [scriptblock]$Action) {
    Write-Host "Running $Name"
    & $Action
    if ($LASTEXITCODE -ne 0) {
        throw "$Name failed with exit code $LASTEXITCODE"
    }
}

Invoke-CheckedStep 'runtime storage tests' {
    & powershell -NoProfile -File (Join-Path $PSScriptRoot 'test-runtime.ps1')
}

Invoke-CheckedStep 'backend tests' {
    & powershell -NoProfile -File (Join-Path $PSScriptRoot 'test-backend.ps1')
}

Invoke-CheckedStep 'backend ruff' {
    & (Join-Path $projectRoot '.venv\Scripts\ruff.exe') check --no-cache backend
}

Push-Location (Join-Path $projectRoot 'frontend')
try {
    Invoke-CheckedStep 'frontend npm test' { & npm test }
    Invoke-CheckedStep 'frontend npm run build' { & npm run build }
}
finally {
    Pop-Location
}

Write-Host 'All project checks passed.' -ForegroundColor Green
