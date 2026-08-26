. (Join-Path $PSScriptRoot 'TestHarness.ps1')

$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
Import-Module (Join-Path $repoRoot 'scripts\lib\RuntimeStorage.psm1') -Force

Invoke-TestCase 'existing python resolves to a real 64-bit CPython 3.11 base' {
    $info = Resolve-ExistingPython311 -PythonCommand 'python'
    Assert-True (Test-Path -LiteralPath $info.BaseExecutable -PathType Leaf) 'base executable must exist'
    Assert-True ($info.Version.StartsWith('3.11.')) 'Python version must be 3.11'
    Assert-Equal '64bit' $info.Architecture 'Python architecture'
    Assert-True ($info.SourceExecutable -ne $info.BaseExecutable) 'current python is expected to be a venv launcher'
}

Invoke-TestCase 'project venv target is exact and on E drive' {
    $info = Resolve-ExistingPython311 -PythonCommand 'python' -ProjectRoot $repoRoot
    Assert-Equal ([IO.Path]::GetFullPath((Join-Path $repoRoot '.venv'))) $info.VenvTarget 'venv target'
    Assert-Equal 'E:' ([IO.Path]::GetPathRoot($info.VenvTarget).TrimEnd('\')) 'venv target drive'
}

Invoke-TestCase 'other project venv is never selected as base executable' {
    $info = Resolve-ExistingPython311 -PythonCommand 'python' -ProjectRoot $repoRoot
    Assert-True (-not ($info.BaseExecutable.IndexOf('hermes-agent\venv', [StringComparison]::OrdinalIgnoreCase) -ge 0)) 'base cannot be another project venv'
    Assert-True ($info.SourceExecutable.IndexOf('hermes-agent\venv', [StringComparison]::OrdinalIgnoreCase) -ge 0) 'source observation records current venv'
}

Invoke-TestCase 'dry run reports zero downloads and C base E target' {
    $script = Join-Path $repoRoot 'scripts\create-venv.ps1'
    $json = & powershell -NoProfile -File $script -DryRun -Json
    Assert-Equal 0 $LASTEXITCODE 'dry-run exit code'
    $result = $json | ConvertFrom-Json
    Assert-True $result.ok 'dry-run result'
    Assert-Equal $false $result.downloadsStarted 'dry-run downloads flag'
    Assert-Equal 'C:' ([IO.Path]::GetPathRoot($result.baseExecutable).TrimEnd('\')) 'existing base drive'
    Assert-Equal 'E:' ([IO.Path]::GetPathRoot($result.venvTarget).TrimEnd('\')) 'venv target drive'
}

Complete-TestRun
