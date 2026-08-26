[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$testRoot = Join-Path $repoRoot 'tests\runtime'
$failed = @()

foreach ($test in Get-ChildItem -LiteralPath $testRoot -Filter '*.Tests.ps1' | Sort-Object Name) {
    Write-Host "Running $($test.Name)"
    & powershell -NoProfile -File $test.FullName
    if ($LASTEXITCODE -ne 0) {
        $failed += $test.Name
    }
}

if ($failed.Count -gt 0) {
    Write-Error "Runtime test files failed: $($failed -join ', ')"
    exit 1
}

Write-Host 'All runtime test files passed.' -ForegroundColor Green
