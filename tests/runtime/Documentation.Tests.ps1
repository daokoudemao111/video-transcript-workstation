. (Join-Path $PSScriptRoot 'TestHarness.ps1')

$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$readme = Join-Path $repoRoot 'README.md'

Invoke-TestCase 'README documents verified and unverified scope' {
    Assert-True (Test-Path -LiteralPath $readme -PathType Leaf) 'README.md is missing'
    $content = Get-Content -LiteralPath $readme -Raw
    foreach ($required in @(
        '当前已验证范围', '尚未完成或验证',
        'powershell -NoProfile -ExecutionPolicy Bypass -File scripts/preflight.ps1',
        'powershell -NoProfile -ExecutionPolicy Bypass -File scripts/test-runtime.ps1',
        '.runtime', '大型下载必须单独确认',
        'FFmpeg', 'D 盘', 'CUDA',
        '离线 ASR 框架已验证', '本机 GPU ASR 已验证',
        '字幕-ASR 融合核心已验证', '真实视频内容融合尚未验证',
        '后台任务管线已接通', '缺少本地 ASR 时不会下载视频',
        '四类文字内容读取与手工优化稿已验证',
        'Whisper large-v3 模型已下载', '真实视频全流程仍未验证',
        '扫码登录', '收藏夹导入', '每页 10 条', '彻底删除',
        '独立详情页', '一键复制', 'Playwright Chromium'
    )) {
        Assert-True ($content.Contains($required)) "README missing text: $required"
    }
    foreach ($stale in @(
        '尚未安装faster-whisper', '真实 GPU ASR 尚未验证', '未下载Whisper'
    )) {
        Assert-True (-not $content.Contains($stale)) "README contains stale text: $stale"
    }
}

Invoke-TestCase 'README lists every forced environment variable' {
    $content = Get-Content -LiteralPath $readme -Raw
    foreach ($name in @(
        'TEMP','TMP','PIP_CACHE_DIR','UV_CACHE_DIR','npm_config_cache','HF_HOME',
        'TORCH_HOME','OLLAMA_MODELS','PLAYWRIGHT_BROWSERS_PATH','CUDA_CACHE_PATH',
        'XDG_CACHE_HOME','UV_PYTHON_INSTALL_DIR','UV_TOOL_DIR','NPM_CONFIG_PREFIX',
        'PYTHONPYCACHEPREFIX'
    )) {
        Assert-True ($content.Contains($name)) "README missing environment variable: $name"
    }
}

Invoke-TestCase 'README explains current script exit codes' {
    $content = Get-Content -LiteralPath $readme -Raw
    foreach ($code in @('退出码 2','退出码 3','退出码 4','退出码 10')) {
        Assert-True ($content.Contains($code)) "README missing $code"
    }
}

Complete-TestRun
