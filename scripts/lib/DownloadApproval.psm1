Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

Import-Module (Join-Path $PSScriptRoot 'RuntimeStorage.psm1')

function New-DownloadManifest {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][string]$Version,
        [Parameter(Mandatory)][string]$Source,
        [Parameter(Mandatory)][long]$DownloadBytes,
        [Parameter(Mandatory)][long]$InstalledBytes,
        [Parameter(Mandatory)][string]$TargetPath,
        [Parameter(Mandatory)][string]$RuntimeRoot,
        [hashtable]$Metadata = @{}
    )

    foreach ($key in $Metadata.Keys) {
        if ($key -match '(?i)api.?key|token|secret|password|cookie|authorization') {
            throw "Sensitive manifest field is forbidden: $key"
        }
    }
    $uri = [Uri]$Source
    if (-not [string]::IsNullOrEmpty($uri.UserInfo)) {
        throw 'Source URL must not contain credentials'
    }
    $safeTarget = Assert-PathInsideProject $RuntimeRoot $TargetPath 'Download target'
    return [pscustomobject][ordered]@{
        Name           = $Name
        Version        = $Version
        Source         = $uri.AbsoluteUri
        DownloadBytes  = $DownloadBytes
        InstalledBytes = $InstalledBytes
        TargetPath     = $safeTarget
        Metadata       = [ordered]@{} + $Metadata
    }
}

function ConvertTo-CanonicalManifestJson {
    param([Parameter(Mandatory)]$Manifest)

    $canonical = [ordered]@{
        Name           = $Manifest.Name
        Version        = $Manifest.Version
        Source         = $Manifest.Source
        DownloadBytes  = [long]$Manifest.DownloadBytes
        InstalledBytes = [long]$Manifest.InstalledBytes
        TargetPath     = $Manifest.TargetPath
        Metadata       = $Manifest.Metadata
    }
    return $canonical | ConvertTo-Json -Depth 8 -Compress
}

function Get-ManifestApprovalCode {
    [CmdletBinding()]
    param([Parameter(Mandatory)]$Manifest)

    $json = ConvertTo-CanonicalManifestJson $Manifest
    $bytes = [Text.Encoding]::UTF8.GetBytes($json)
    # 兼容 .NET Framework：SHA256.HashData / Convert.ToHexString 是 .NET Core 专属 API
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $hash = $sha.ComputeHash($bytes)
    }
    finally {
        $sha.Dispose()
    }
    $hex = -join ($hash | ForEach-Object { $_.ToString('X2') })
    return $hex.Substring(0, 8)
}

function Assert-DownloadApproved {
    [CmdletBinding()]
    param([Parameter(Mandatory)]$Manifest, [string]$ApprovalCode)

    if ([string]::IsNullOrWhiteSpace($ApprovalCode)) {
        throw 'Explicit approval required'
    }
    $expected = Get-ManifestApprovalCode $Manifest
    if (-not [string]::Equals($expected, $ApprovalCode, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Approval code does not match the current manifest'
    }
    return $true
}

function Format-DownloadManifest {
    [CmdletBinding()]
    param([Parameter(Mandatory)]$Manifest)

    $downloadGiB = [math]::Round($Manifest.DownloadBytes / 1GB, 2).ToString('F2')
    $installedGiB = [math]::Round($Manifest.InstalledBytes / 1GB, 2).ToString('F2')
    return @(
        "Component: $($Manifest.Name)",
        "Version: $($Manifest.Version)",
        "Source: $($Manifest.Source)",
        "Estimated download: $downloadGiB GiB",
        "Estimated installed: $installedGiB GiB",
        "Target: $($Manifest.TargetPath)",
        "Approval code: $(Get-ManifestApprovalCode $Manifest)"
    ) -join [Environment]::NewLine
}

Export-ModuleMember -Function @(
    'New-DownloadManifest',
    'Get-ManifestApprovalCode',
    'Assert-DownloadApproved',
    'Format-DownloadManifest'
)
