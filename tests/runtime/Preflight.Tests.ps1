. (Join-Path $PSScriptRoot 'TestHarness.ps1')

$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$preflight = Join-Path $repoRoot 'scripts\preflight.ps1'

function Invoke-PreflightProcess {
    param(
        [string]$ProjectRoot,
        [switch]$SkipWriteProbe,
        [hashtable]$Environment = @{}
    )

    $arguments = @('-NoProfile', '-File', $preflight, '-ProjectRoot', $ProjectRoot, '-Json')
    if ($SkipWriteProbe) { $arguments += '-SkipWriteProbe' }
    $info = [Diagnostics.ProcessStartInfo]::new()
    $info.FileName = (Get-Command powershell).Source
    # 不用 ProcessStartInfo.ArgumentList（旧 .NET Framework 缺失），改用 Arguments 字符串
    $argumentLine = ''
    foreach ($argument in $arguments) { $argumentLine += ' "{0}"' -f $argument }
    $info.Arguments = $argumentLine.Trim()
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

Invoke-TestCase 'safe project passes with valid JSON only' {
    $run = Invoke-PreflightProcess -ProjectRoot $repoRoot
    Assert-Equal 0 $run.ExitCode 'safe project preflight exit code'
    Assert-Equal '' $run.Stderr 'JSON mode stderr'
    $result = $run.Stdout | ConvertFrom-Json
    Assert-True $result.ok 'safe project must pass preflight'
    Assert-Equal 'E:' ([IO.Path]::GetPathRoot($result.runtimeRoot).TrimEnd('\')) 'runtime drive'
}

Invoke-TestCase 'C drive project is rejected as structured JSON' {
    $run = Invoke-PreflightProcess -ProjectRoot 'C:\Windows' -SkipWriteProbe
    Assert-Equal 1 $run.ExitCode 'unsafe project preflight exit code'
    $result = $run.Stdout | ConvertFrom-Json
    Assert-True (-not $result.ok) 'C drive project must fail'
    Assert-True ($result.checks[0].message -match 'Project root must be on E:') 'C drive error message'
}

Invoke-TestCase 'dangerous inherited cache values are overwritten' {
    $run = Invoke-PreflightProcess -ProjectRoot $repoRoot -SkipWriteProbe -Environment @{
        npm_config_cache='C:\unsafe\npm'; TEMP='C:\unsafe\temp'; UV_CACHE_DIR='C:\unsafe\uv'
    }
    $result = $run.Stdout | ConvertFrom-Json
    Assert-True $result.ok 'preflight with unsafe inherited values'
    foreach ($name in @('npm_config_cache', 'TEMP', 'UV_CACHE_DIR')) {
        $check = @($result.checks | Where-Object name -eq "environment:$name")
        Assert-Equal 1 $check.Count "environment check count for $name"
        Assert-True ($check[0].message -like "$($result.runtimeRoot)*") "safe value for $name"
    }
}

Invoke-TestCase 'write probe leaves no file behind' {
    $temp = Join-Path $repoRoot '.runtime\temp'
    $before = @(Get-ChildItem -LiteralPath $temp -Filter '.preflight-*.tmp' -ErrorAction SilentlyContinue).Count
    $run = Invoke-PreflightProcess -ProjectRoot $repoRoot
    Assert-Equal 0 $run.ExitCode 'write probe preflight exit code'
    $after = @(Get-ChildItem -LiteralPath $temp -Filter '.preflight-*.tmp' -ErrorAction SilentlyContinue).Count
    Assert-Equal $before $after 'preflight probe residue count'
}

Invoke-TestCase 'skip write probe reports skipped and creates nothing' {
    $run = Invoke-PreflightProcess -ProjectRoot $repoRoot -SkipWriteProbe
    $result = $run.Stdout | ConvertFrom-Json
    $check = @($result.checks | Where-Object name -eq 'runtime-write-probe')
    Assert-Equal 1 $check.Count 'write probe check count'
    Assert-Equal 'skipped' $check[0].message 'write probe skip message'
}

Complete-TestRun
