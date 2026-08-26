. (Join-Path $PSScriptRoot 'TestHarness.ps1')

$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$pyproject = Join-Path $repoRoot 'pyproject.toml'

Invoke-TestCase 'pyproject pins Python 3.11 and foundation dependencies' {
    Assert-True (Test-Path -LiteralPath $pyproject -PathType Leaf) 'pyproject.toml is missing'
    $content = Get-Content -LiteralPath $pyproject -Raw
    Assert-True ($content.Contains('requires-python = ">=3.11,<3.12"')) 'Python range must be >=3.11,<3.12'
    foreach ($package in @('fastapi','uvicorn','sqlalchemy','alembic','pydantic-settings','httpx')) {
        $pattern = '(?m)^\s*"' + [regex]::Escape($package) + '[=>~<]'
        Assert-True ($content -match $pattern) "missing runtime dependency: $package"
    }
    foreach ($package in @('pytest','pytest-asyncio','pytest-cov','ruff')) {
        $pattern = '(?m)^\s*"' + [regex]::Escape($package) + '[=>~<]'
        Assert-True ($content -match $pattern) "missing dev dependency: $package"
    }
}

Invoke-TestCase 'foundation dependencies exclude heavy inference components' {
    $content = Get-Content -LiteralPath $pyproject -Raw
    foreach ($forbidden in @('faster-whisper','ctranslate2','torch','onnxruntime-gpu','ollama','cuda','nvidia-')) {
        Assert-True (-not ($content.IndexOf($forbidden, [StringComparison]::OrdinalIgnoreCase) -ge 0)) "forbidden foundation dependency: $forbidden"
    }
}

Invoke-TestCase 'media and browser control dependencies exclude bundled binaries' {
    $manifest = Get-Content -Raw -LiteralPath (Join-Path $repoRoot 'pyproject.toml')
    Assert-True ($manifest -match '(?m)^\s*"yt-dlp[><=]') 'yt-dlp must be pinned'
    Assert-True ($manifest -match '(?m)^\s*"playwright[><=]') 'Playwright control library must be pinned'
    foreach ($forbidden in @('imageio-ffmpeg','ffmpeg-python','faster-whisper')) {
        Assert-True ($manifest -notmatch [regex]::Escape($forbidden)) "forbidden media dependency: $forbidden"
    }
}

Invoke-TestCase 'uv lock file is project-local and not ignored' {
    $lock = Join-Path $repoRoot 'uv.lock'
    Assert-True (Test-Path -LiteralPath $lock -PathType Leaf) 'uv.lock is missing'
    & git -c "safe.directory=$($repoRoot.Replace('\','/'))" -C $repoRoot check-ignore --quiet 'uv.lock'
    Assert-True ($LASTEXITCODE -ne 0) 'uv.lock must not be ignored'
}

Complete-TestRun
