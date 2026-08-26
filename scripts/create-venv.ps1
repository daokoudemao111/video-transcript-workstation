[CmdletBinding(DefaultParameterSetName='DryRun')]
param(
    [Parameter(ParameterSetName='DryRun')][switch]$DryRun,
    [Parameter(ParameterSetName='Create')][switch]$Create,
    [switch]$Json
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'lib\RuntimeStorage.psm1') -Force

$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$layout = Initialize-RuntimeStorage $projectRoot
Set-RuntimeEnvironment $layout
$info = Resolve-ExistingPython311 -PythonCommand 'python' -ProjectRoot $projectRoot

$result = [ordered]@{
    ok = $true
    action = if ($Create) { 'create' } else { 'dry-run' }
    sourceExecutable = $info.SourceExecutable
    baseExecutable = $info.BaseExecutable
    version = $info.Version
    architecture = $info.Architecture
    venvTarget = $info.VenvTarget
    downloadsStarted = $false
}

if ($Create) {
    if (Test-Path -LiteralPath $info.VenvTarget) {
        throw "Virtual environment target already exists: $($info.VenvTarget)"
    }
    & $info.BaseExecutable -m venv $info.VenvTarget
    if ($LASTEXITCODE -ne 0) { throw 'Python venv creation failed' }
}

if ($Json) { $result | ConvertTo-Json -Compress }
else { $result.GetEnumerator() | Format-Table -AutoSize }
