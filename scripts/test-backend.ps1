[CmdletBinding()]
param([Parameter(ValueFromRemainingArguments)][string[]]$PytestArgs)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
Import-Module (Join-Path $PSScriptRoot 'lib\RuntimeStorage.psm1') -Force
$layout = Initialize-RuntimeStorage $projectRoot
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
[Environment]::SetEnvironmentVariable('PYTHONPYCACHEPREFIX', $null, 'Process')
$env:TEMP = $layout.Temp
$env:TMP = $layout.Temp

$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Project Python is missing: $python"
}

$pytestRunId = [guid]::NewGuid().ToString('N')
$pytestTemp = Join-Path $layout.Temp "pytest-$PID-$pytestRunId"
& $python -m pytest --basetemp $pytestTemp @PytestArgs
exit $LASTEXITCODE
