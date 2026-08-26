. (Join-Path $PSScriptRoot 'TestHarness.ps1')

$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))

Invoke-TestCase 'runtime and secrets are ignored' {
    $rules = Get-Content -LiteralPath (Join-Path $repoRoot '.gitignore')
    foreach ($required in @(
        '/.runtime/', '/.venv/', '/frontend/node_modules/',
        '/.env', '/.env.local', '*.key', '*.pem'
    )) {
        Assert-True ($required -cin $rules) "missing .gitignore rule: $required"
    }
}

Invoke-TestCase 'runtime artifacts are not tracked' {
    $tracked = @(& git -c "safe.directory=$($repoRoot.Replace('\', '/'))" -C $repoRoot ls-files '.runtime/**')
    Assert-Equal 0 $LASTEXITCODE 'git ls-files exit code'
    Assert-Equal 0 $tracked.Count 'Git must not track .runtime artifacts'
}

Complete-TestRun
