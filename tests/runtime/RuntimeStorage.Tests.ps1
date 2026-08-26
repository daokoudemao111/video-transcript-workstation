. (Join-Path $PSScriptRoot 'TestHarness.ps1')

$module = Join-Path $PSScriptRoot '..\..\scripts\lib\RuntimeStorage.psm1'
Import-Module $module -Force
$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))

Invoke-TestCase 'layout keeps every managed path inside runtime' {
    $layout = Get-RuntimeLayout $repoRoot
    foreach ($entry in $layout.GetEnumerator()) {
        if ($entry.Key -notin @('ProjectRoot', 'RuntimeRoot')) {
            Assert-PathInsideProject $layout.RuntimeRoot $entry.Value $entry.Key | Out-Null
        }
    }
}

Invoke-TestCase 'runtime root is accepted as its own managed boundary' {
    $layout = Get-RuntimeLayout $repoRoot
    $resolved = Assert-PathInsideProject $layout.RuntimeRoot $layout.RuntimeRoot 'runtime root'
    Assert-Equal $layout.RuntimeRoot $resolved 'runtime root resolution'
}

Invoke-TestCase 'sibling prefix is rejected' {
    $runtime = Join-Path $repoRoot '.runtime'
    $sibling = Join-Path $repoRoot '.runtime-escape\model.bin'
    Assert-Throws { Assert-PathInsideProject $runtime $sibling 'model' } 'outside managed runtime root'
}

Invoke-TestCase 'parent traversal is rejected after normalization' {
    $runtime = Join-Path $repoRoot '.runtime'
    $escape = Join-Path $runtime '..\outside\model.bin'
    Assert-Throws { Assert-PathInsideProject $runtime $escape 'model' } 'outside managed runtime root'
}

Invoke-TestCase 'C drive target is rejected' {
    Assert-Throws {
        Assert-PathInsideProject (Join-Path $repoRoot '.runtime') 'C:\model-cache\large.bin' 'model'
    } 'outside managed runtime root'
}

Invoke-TestCase 'path comparison is case insensitive' {
    $layout = Get-RuntimeLayout $repoRoot
    $upperRoot = $layout.RuntimeRoot.ToUpperInvariant()
    $resolved = Assert-PathInsideProject $upperRoot $layout.WhisperModels 'whisper models'
    Assert-Equal ([IO.Path]::GetFullPath($layout.WhisperModels)) $resolved 'case-insensitive child resolution'
}

Invoke-TestCase 'project root outside E drive is rejected' {
    Assert-Throws { Get-RuntimeLayout 'C:\Windows' } 'Project root must be on E:'
}

Invoke-TestCase 'explicit external runtime root is accepted for desktop mode' {
    $external = Join-Path $repoRoot ".desktop-runtime-test-$([guid]::NewGuid().ToString('N'))"
    try {
        $layout = Initialize-RuntimeStorage $repoRoot -RuntimeRoot $external
        Assert-Equal ([IO.Path]::GetFullPath($external)) $layout.RuntimeRoot 'external runtime root'
        Assert-True (Test-Path -LiteralPath (Join-Path $external '.vtw-runtime.json') -PathType Leaf) 'runtime marker'
        Assert-True (Test-Path -LiteralPath $layout.Database -PathType Container) 'external database directory'
    }
    finally {
        if (Test-Path -LiteralPath $external) {
            Remove-Item -LiteralPath $external -Recurse -Force
        }
    }
}

Invoke-TestCase 'directory initialization is idempotent' {
    $first = Initialize-RuntimeStorage $repoRoot
    $second = Initialize-RuntimeStorage $repoRoot
    Assert-Equal $first.RuntimeRoot $second.RuntimeRoot 'stable runtime root'
    foreach ($entry in $second.GetEnumerator()) {
        if ($entry.Key -ne 'ProjectRoot') {
            Assert-True (Test-Path -LiteralPath $entry.Value -PathType Container) "missing directory: $($entry.Key)"
        }
    }
}

Invoke-TestCase 'environment variables use exact layout paths' {
    $layout = Initialize-RuntimeStorage $repoRoot
    Set-RuntimeEnvironment $layout
    $expected = @{
        TEMP=$layout.Temp; TMP=$layout.Temp; PIP_CACHE_DIR=$layout.PipCache;
        UV_CACHE_DIR=$layout.UvCache; npm_config_cache=$layout.NpmCache;
        HF_HOME=$layout.HuggingFaceCache; TORCH_HOME=$layout.TorchCache;
        OLLAMA_MODELS=$layout.OllamaModels; PLAYWRIGHT_BROWSERS_PATH=$layout.Browsers;
        CUDA_CACHE_PATH=$layout.CudaCache; XDG_CACHE_HOME=$layout.CacheRoot;
        UV_PYTHON_INSTALL_DIR=$layout.PythonInstall; UV_TOOL_DIR=$layout.UvTools;
        NPM_CONFIG_PREFIX=$layout.NpmPrefix; PYTHONPYCACHEPREFIX=$layout.PythonBytecode
    }
    foreach ($item in $expected.GetEnumerator()) {
        Assert-Equal $item.Value ([Environment]::GetEnvironmentVariable($item.Key, 'Process')) $item.Key
    }
}

Complete-TestRun
