. (Join-Path $PSScriptRoot 'TestHarness.ps1')

$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
Import-Module (Join-Path $repoRoot 'scripts\lib\RuntimeStorage.psm1') -Force
Import-Module (Join-Path $repoRoot 'scripts\lib\DownloadApproval.psm1') -Force
$layout = Initialize-RuntimeStorage $repoRoot

function New-TestManifest {
    param([string]$Version='pinned-test', [string]$TargetPath=$layout.WhisperModels)
    New-DownloadManifest -Name 'whisper-large-v3' -Version $Version `
        -Source 'https://huggingface.co/example' -DownloadBytes 3221225472 `
        -InstalledBytes 3221225472 -TargetPath $TargetPath -RuntimeRoot $layout.RuntimeRoot
}

Invoke-TestCase 'approval code is deterministic and exact' {
    $manifest = New-TestManifest
    $code = Get-ManifestApprovalCode $manifest
    Assert-True ($code -match '^[A-F0-9]{8}$') 'approval code format'
    Assert-Equal $code (Get-ManifestApprovalCode $manifest) 'approval code determinism'
    Assert-Throws { Assert-DownloadApproved $manifest '' } 'Explicit approval required'
    Assert-Throws { Assert-DownloadApproved $manifest '00000000' } 'Approval code does not match'
    Assert-Equal $true (Assert-DownloadApproved $manifest $code) 'matching approval code'
}

Invoke-TestCase 'manifest changes invalidate prior approval' {
    $first = New-TestManifest -Version 'one'
    $second = New-TestManifest -Version 'two'
    $firstCode = Get-ManifestApprovalCode $first
    Assert-True ($firstCode -ne (Get-ManifestApprovalCode $second)) 'version must affect code'
    Assert-Throws { Assert-DownloadApproved $second $firstCode } 'Approval code does not match'
}

Invoke-TestCase 'manifest rejects C drive and sibling-prefix targets' {
    Assert-Throws { New-TestManifest -TargetPath 'C:\models\whisper' } 'outside managed runtime root'
    Assert-Throws { New-TestManifest -TargetPath (Join-Path $repoRoot '.runtime-escape\model') } 'outside managed runtime root'
}

Invoke-TestCase 'manifest exposes size source and absolute target' {
    $manifest = New-TestManifest
    $display = Format-DownloadManifest $manifest
    Assert-True ($display -match '3.00 GiB') 'download size display'
    Assert-True ($display -match [regex]::Escape($manifest.Source)) 'source display'
    Assert-True ($display -match [regex]::Escape($manifest.TargetPath)) 'target display'
}

Invoke-TestCase 'manifest rejects secret-bearing fields' {
    Assert-Throws {
        New-DownloadManifest -Name 'x' -Version '1' -Source 'https://example.test' `
            -DownloadBytes 1 -InstalledBytes 1 -TargetPath $layout.Temp `
            -RuntimeRoot $layout.RuntimeRoot -Metadata @{ ApiKey='secret' }
    } 'Sensitive manifest field is forbidden'
    Assert-Throws {
        New-DownloadManifest -Name 'x' -Version '1' -Source 'https://user:secret@example.test/file' `
            -DownloadBytes 1 -InstalledBytes 1 -TargetPath $layout.Temp -RuntimeRoot $layout.RuntimeRoot
    } 'Source URL must not contain credentials'
}

Invoke-TestCase 'dry-run installer waits for approval without downloading' {
    $installer = Join-Path $repoRoot 'scripts\install-component.ps1'
    $before = @(Get-ChildItem -LiteralPath $layout.PythonInstall -File -Recurse -ErrorAction SilentlyContinue).Count
    $output = & powershell -NoProfile -File $installer -Component python311 -DryRun 2>&1
    Assert-Equal 2 $LASTEXITCODE 'dry-run without approval exit code'
    Assert-True (($output -join "`n") -match 'Approval code') 'approval prompt display'
    $after = @(Get-ChildItem -LiteralPath $layout.PythonInstall -File -Recurse -ErrorAction SilentlyContinue).Count
    Assert-Equal $before $after 'installer file side effects'
}

Invoke-TestCase 'Playwright manifest pins Chromium and supports approved dry run' {
    $installer = Join-Path $repoRoot 'scripts\install-component.ps1'
    $output = & powershell -NoProfile -File $installer -Component playwright -DryRun 2>&1
    Assert-Equal 2 $LASTEXITCODE 'Playwright manifest approval exit code'
    $display = $output -join "`n"
    Assert-True ($display -match 'Playwright 1\.62\.0') 'Playwright version'
    Assert-True ($display -match 'Chromium 151\.0\.7922\.34') 'Chromium version'
    Assert-True ($display -match 'Estimated download: 0\.24 GiB') 'Playwright download estimate'
    Assert-True ($display -match [regex]::Escape($layout.Browsers)) 'Playwright E drive target'
    $approval = [regex]::Match($display, 'Approval code: ([A-F0-9]{8})').Groups[1].Value
    Assert-True (-not [string]::IsNullOrWhiteSpace($approval)) 'Playwright approval code'

    $approved = & powershell -NoProfile -File $installer -Component playwright -DryRun -ApprovalCode $approval 2>&1
    Assert-Equal 0 $LASTEXITCODE 'approved Playwright dry run exit code'
    Assert-True (($approved -join "`n") -match 'No network request was started') 'dry run network guard'
}

Complete-TestRun
