# Compatibility entry point. All weight safety, catalogs and verification live in Python.
[CmdletBinding()]
param(
    [ValidateSet('starter','blackwell','all','core','aa','flux','birefnet','anim','anim_nvfp4','fast_q4','fast_nvfp4','control')]
    [string]$Target = 'starter',
    [switch]$InDocker,
    [string]$ContainerName = 'game-asset-studio',
    [switch]$VerifyOnly,
    [ValidateSet('size','sha256')][string]$Verification = 'size',
    [string]$ChecksumManifest,
    [string]$VerificationCache,
    [switch]$Rehash
)
$ErrorActionPreference = 'Stop'
$downloaderArgs = @((Join-Path $PSScriptRoot 'download_models.py'))
if ($Target -in @('starter','blackwell')) {
    $downloaderArgs += @('--preset', $Target)
} else {
    $downloaderArgs += @('--target', $Target)
}
if ($InDocker) { $downloaderArgs += @('--in-docker', '--container', $ContainerName) }
if ($VerifyOnly) { $downloaderArgs += '--verify-only' }
$downloaderArgs += @('--verification', $Verification)
if ($ChecksumManifest) { $downloaderArgs += @('--checksum-manifest', $ChecksumManifest) }
if ($VerificationCache) { $downloaderArgs += @('--verification-cache', $VerificationCache) }
if ($Rehash) { $downloaderArgs += '--rehash' }
& python @downloaderArgs
if ($LASTEXITCODE -ne 0) { throw "Model downloader failed with exit code $LASTEXITCODE" }
