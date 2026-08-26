. (Join-Path $PSScriptRoot 'TestHarness.ps1')

$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$runtimeRoot = Join-Path $repoRoot '.runtime'
$testScript = Join-Path $repoRoot 'scripts\test.ps1'
$backendTestScript = Join-Path $repoRoot 'scripts\test-backend.ps1'

function Assert-ProjectPath([string]$Path, [string]$Message) {
    $resolved = [IO.Path]::GetFullPath($Path)
    Assert-True ($resolved.StartsWith("$repoRoot\", [StringComparison]::OrdinalIgnoreCase)) $Message
    Assert-Equal 'E:' ([IO.Path]::GetPathRoot($resolved).TrimEnd('\')) "$Message drive"
}

Invoke-TestCase 'installed project artifacts stay under E drive repository' {
    foreach ($item in @(
        (Join-Path $repoRoot '.venv'),
        (Join-Path $repoRoot 'frontend\node_modules'),
        (Join-Path $runtimeRoot 'cache\uv'),
        (Join-Path $runtimeRoot 'cache\npm'),
        (Join-Path $runtimeRoot 'database\app.db')
    )) {
        Assert-True (Test-Path -LiteralPath $item) "artifact must exist: $item"
        Assert-ProjectPath $item "artifact must remain in project: $item"
    }

    Assert-ProjectPath (Join-Path $repoRoot 'frontend\dist') 'frontend build target must remain in project'
}

Invoke-TestCase 'unified test entry covers runtime backend lint frontend and build' {
    Assert-True (Test-Path -LiteralPath $testScript -PathType Leaf) 'scripts/test.ps1 must exist'
    $content = Get-Content -Raw -LiteralPath $testScript
    foreach ($required in @('test-runtime.ps1','test-backend.ps1','ruff','npm test','npm run build')) {
        Assert-True ($content -match [regex]::Escape($required)) "test entry must include $required"
    }
}

Invoke-TestCase 'backend tests use a unique basetemp under runtime temp' {
    $content = Get-Content -Raw -LiteralPath $backendTestScript
    Assert-True ($content -match [regex]::Escape('Join-Path $layout.Temp')) 'pytest basetemp must stay under runtime temp'
    Assert-True ($content -match '\[guid\]::NewGuid\(\)') 'pytest basetemp must include a new guid per run'
    Assert-True (-not $content.Contains("`$pytestTemp = Join-Path `$layout.Temp 'pytest'")) 'pytest basetemp must not use the shared legacy directory'
}

Complete-TestRun
