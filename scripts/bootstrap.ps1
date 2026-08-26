[CmdletBinding()]
param(
    [switch]$Json,
    [switch]$SkipWriteProbe
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

Import-Module (Join-Path $PSScriptRoot 'lib\RuntimeStorage.psm1') -Force
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))

try {
    $layout = Initialize-RuntimeStorage $projectRoot
    Set-RuntimeEnvironment $layout
    $preflight = Invoke-RuntimePreflight $layout -SkipWriteProbe:$SkipWriteProbe
    $environment = [ordered]@{
        TEMP = [Environment]::GetEnvironmentVariable('TEMP', 'Process')
        UV_CACHE_DIR = [Environment]::GetEnvironmentVariable('UV_CACHE_DIR', 'Process')
        npm_config_cache = [Environment]::GetEnvironmentVariable('npm_config_cache', 'Process')
    }
    $result = [pscustomobject]@{
        ok = $preflight.ok
        stage = if ($preflight.ok) { 'runtime-ready' } else { 'runtime-failed' }
        projectRoot = $layout.ProjectRoot
        runtimeRoot = $layout.RuntimeRoot
        packageManagersInvoked = $false
        downloadsStarted = $false
        environment = $environment
        checks = $preflight.checks
    }
}
catch {
    $result = [pscustomobject]@{
        ok=$false; stage='runtime-failed'; projectRoot=$projectRoot; runtimeRoot=$null
        packageManagersInvoked=$false; downloadsStarted=$false; environment=[ordered]@{}
        checks=@([pscustomobject]@{ name='bootstrap'; ok=$false; message=$_.Exception.Message })
    }
}

if ($Json) {
    $result | ConvertTo-Json -Depth 6 -Compress
}
else {
    Write-Host "Stage: $($result.stage)"
    Write-Host "Project: $($result.projectRoot)"
    Write-Host "Runtime: $($result.runtimeRoot)"
}

if ($result.ok) { exit 0 }
exit 1
