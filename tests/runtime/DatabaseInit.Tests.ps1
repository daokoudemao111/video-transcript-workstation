. (Join-Path $PSScriptRoot 'TestHarness.ps1')

$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$initScript = Join-Path $repoRoot 'scripts\init-database.ps1'

Invoke-TestCase 'database init script is present and E-drive guarded' {
    Assert-True (Test-Path -LiteralPath $initScript -PathType Leaf) 'init-database.ps1 is missing'
    $content = Get-Content -LiteralPath $initScript -Raw
    Assert-True ($content.Contains('Initialize-RuntimeStorage')) 'database script must use runtime guard'
    Assert-True ($content.Contains('alembic')) 'database script must use alembic'
}

Complete-TestRun
