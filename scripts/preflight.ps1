[CmdletBinding()]
param(
    [string]$ProjectRoot,
    [switch]$Json,
    [switch]$SkipWriteProbe
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($ProjectRoot)) {
    $ProjectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
}

Import-Module (Join-Path $PSScriptRoot 'lib\RuntimeStorage.psm1') -Force

try {
    $layout = Initialize-RuntimeStorage $ProjectRoot
    Set-RuntimeEnvironment $layout
    $result = Invoke-RuntimePreflight $layout -SkipWriteProbe:$SkipWriteProbe
}
catch {
    $normalizedRoot = try { [IO.Path]::GetFullPath($ProjectRoot) } catch { $ProjectRoot }
    $result = [pscustomobject]@{
        ok          = $false
        projectRoot = $normalizedRoot
        runtimeRoot = $null
        checks      = @([pscustomobject]@{
            name='runtime-initialization'; ok=$false; message=$_.Exception.Message
        })
    }
}

if ($Json) {
    $result | ConvertTo-Json -Depth 5 -Compress
}
else {
    Write-Host "Project: $($result.projectRoot)"
    Write-Host "Runtime: $($result.runtimeRoot)"
    foreach ($check in $result.checks) {
        $label = if ($check.ok) { 'PASS' } else { 'FAIL' }
        Write-Host "$label $($check.name) -- $($check.message)"
    }
}

if ($result.ok) { exit 0 }
exit 1
