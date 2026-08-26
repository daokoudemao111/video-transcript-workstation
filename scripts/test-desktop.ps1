[CmdletBinding()]
param([string]$ReleaseRoot = '')
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
if (-not $ReleaseRoot) { $ReleaseRoot = Join-Path $projectRoot '.runtime\build\release' }
$unpacked = Join-Path $ReleaseRoot 'win-unpacked\resources'
$required = @(
    (Join-Path $unpacked 'backend\video-transcript-backend.exe'),
    (Join-Path $unpacked 'frontend\index.html'),
    (Join-Path $unpacked 'tools\ffmpeg.exe'),
    (Join-Path $unpacked 'tools\ffprobe.exe'),
    (Join-Path $unpacked 'tools\yt-dlp.exe'),
    (Join-Path $unpacked 'components.json')
)
foreach ($path in $required) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Installer missing required file: $path" }
}
$forbidden = Get-ChildItem -LiteralPath $unpacked -Recurse -File | Where-Object {
    $_.Name -match '(^\.env|cookie|secret|app\.db$|\.wav$|\.mp4$|model\.bin$)'
}
if ($forbidden) { throw "Installer contains user data or privacy files: $($forbidden.FullName -join ', ')" }
$installer = Get-ChildItem -LiteralPath $ReleaseRoot -Filter '*.exe' -File |
    Where-Object Name -NotMatch '__uninstaller' | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $installer) { throw 'Windows installer not found' }
$hash = Get-FileHash -LiteralPath $installer.FullName -Algorithm SHA256
[pscustomobject]@{ ok=$true; installer=$installer.FullName; bytes=$installer.Length; sha256=$hash.Hash }
