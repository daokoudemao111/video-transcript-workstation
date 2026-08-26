. (Join-Path $PSScriptRoot 'TestHarness.ps1')

$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$bootstrap = Join-Path $repoRoot 'scripts\bootstrap.ps1'
$start = Join-Path $repoRoot 'scripts\start.ps1'

function Invoke-ScriptProcess {
    param([string]$Script, [string[]]$Arguments=@(), [hashtable]$Environment=@{})
    $info = [Diagnostics.ProcessStartInfo]::new()
    $info.FileName = (Get-Command powershell).Source
    # 不用 ProcessStartInfo.ArgumentList（旧 .NET Framework 缺失），改用 Arguments 字符串
    $argumentLine = '-NoProfile -File "{0}"' -f $Script
    foreach ($argument in $Arguments) { $argumentLine += ' "{0}"' -f $argument }
    $info.Arguments = $argumentLine
    $info.UseShellExecute = $false
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $previous = @{}
    foreach ($item in $Environment.GetEnumerator()) {
        $previous[$item.Key] = [Environment]::GetEnvironmentVariable($item.Key, 'Process')
        [Environment]::SetEnvironmentVariable($item.Key, [string]$item.Value, 'Process')
    }
    try {
        $process = [Diagnostics.Process]::Start($info)
        $stdout = $process.StandardOutput.ReadToEnd()
        $stderr = $process.StandardError.ReadToEnd()
        $process.WaitForExit()
        return [pscustomobject]@{ ExitCode=$process.ExitCode; Stdout=$stdout.Trim(); Stderr=$stderr.Trim() }
    }
    finally {
        foreach ($item in $previous.GetEnumerator()) {
            [Environment]::SetEnvironmentVariable($item.Key, $item.Value, 'Process')
        }
    }
}

Invoke-TestCase 'bootstrap reaches runtime ready without package managers' {
    $run = Invoke-ScriptProcess $bootstrap @('-Json','-SkipWriteProbe') @{
        TEMP='C:\unsafe\temp'; UV_CACHE_DIR='C:\unsafe\uv'; npm_config_cache='C:\unsafe\npm'
    }
    Assert-Equal 0 $run.ExitCode 'bootstrap exit code'
    Assert-Equal '' $run.Stderr 'bootstrap stderr'
    $result = $run.Stdout | ConvertFrom-Json
    Assert-True $result.ok 'bootstrap result'
    Assert-Equal 'runtime-ready' $result.stage 'bootstrap stage'
    Assert-Equal $false $result.packageManagersInvoked 'package manager flag'
    Assert-Equal $false $result.downloadsStarted 'download flag'
    foreach ($name in @('TEMP','UV_CACHE_DIR','npm_config_cache')) {
        Assert-True ($result.environment.$name -like "$($result.runtimeRoot)*") "bootstrap safe $name"
    }
}

Invoke-TestCase 'bootstrap creates no files in managed runtime' {
    $runtime = Join-Path $repoRoot '.runtime'
    $before = @(Get-ChildItem -LiteralPath $runtime -File -Recurse -ErrorAction SilentlyContinue).Count
    $run = Invoke-ScriptProcess $bootstrap @('-Json','-SkipWriteProbe')
    Assert-Equal 0 $run.ExitCode 'side effect bootstrap exit code'
    $after = @(Get-ChildItem -LiteralPath $runtime -File -Recurse -ErrorAction SilentlyContinue).Count
    Assert-Equal $before $after 'bootstrap runtime file count'
}

Invoke-TestCase 'start stops clearly when dependencies are absent' {
    $missingRoot = Join-Path $repoRoot '.runtime\temp\start-missing-dependencies'
    New-Item -ItemType Directory -Path $missingRoot -Force | Out-Null
    $run = Invoke-ScriptProcess $start @('-SkipWriteProbe','-ProjectRoot',$missingRoot)
    Assert-Equal 10 $run.ExitCode 'start missing dependencies exit code'
    $combined = "$($run.Stdout)`n$($run.Stderr)"
    Assert-True ($combined -match '应用依赖尚未安装') 'missing dependencies message'
}

Invoke-TestCase 'start check reports local service commands without launching' {
    $run = Invoke-ScriptProcess $start @('-SkipWriteProbe','-CheckOnly','-Json')
    Assert-Equal 0 $run.ExitCode 'start check exit code'
    Assert-Equal '' $run.Stderr 'start check stderr'
    $result = $run.Stdout | ConvertFrom-Json
    Assert-True $result.ok 'start check result'
    Assert-Equal $false $result.servicesStarted 'check-only service flag'
    Assert-True ($result.backend.executable -like "$repoRoot\.venv\Scripts\python.exe") 'backend executable'
    Assert-True (($result.backend.arguments -join ' ') -match '--app-dir backend app\.web:app') 'backend app directory'
    Assert-True ($result.frontend.workingDirectory -like "$repoRoot\frontend") 'frontend directory'
    Assert-True ($result.environment.npm_config_cache -like "$repoRoot\.runtime\cache\npm") 'npm cache path'
}

Invoke-TestCase 'start check reports optional Playwright Chromium status' {
    $fakeRoot = Join-Path $repoRoot ".runtime\temp\start-browser-$([guid]::NewGuid().ToString('N'))"
    New-Item -ItemType Directory -Path (Join-Path $fakeRoot '.venv\Scripts') -Force | Out-Null
    New-Item -ItemType File -Path (Join-Path $fakeRoot '.venv\Scripts\python.exe') -Force | Out-Null
    New-Item -ItemType Directory -Path (Join-Path $fakeRoot 'frontend\node_modules') -Force | Out-Null

    $missingRun = Invoke-ScriptProcess $start @('-SkipWriteProbe','-CheckOnly','-Json','-ProjectRoot',$fakeRoot)
    Assert-Equal 0 $missingRun.ExitCode 'start check without browser exit code'
    $missing = $missingRun.Stdout | ConvertFrom-Json
    Assert-Equal $false $missing.browser.installed 'missing browser status'
    Assert-True ($missing.browser.target -like "$fakeRoot\.runtime\browsers") 'browser target'

    $fakeBrowser = Join-Path $fakeRoot '.runtime\browsers\chromium-1234\chrome-win64\chrome.exe'
    New-Item -ItemType Directory -Path ([IO.Path]::GetDirectoryName($fakeBrowser)) -Force | Out-Null
    New-Item -ItemType File -Path $fakeBrowser -Force | Out-Null
    $installedRun = Invoke-ScriptProcess $start @('-SkipWriteProbe','-CheckOnly','-Json','-ProjectRoot',$fakeRoot)
    Assert-Equal 0 $installedRun.ExitCode 'start check with browser exit code'
    $installed = $installedRun.Stdout | ConvertFrom-Json
    Assert-Equal $true $installed.browser.installed 'installed browser status'
    Assert-True ($installed.browser.executable -like '*chromium-1234*chrome.exe') 'browser executable'
}

Complete-TestRun
