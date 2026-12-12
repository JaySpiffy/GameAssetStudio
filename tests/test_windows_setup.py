"""Windows setup contracts. No Docker writes, model downloads or shortcut creation."""
from pathlib import Path
import os
import subprocess
import xml.etree.ElementTree as ET

import pytest

from scripts import download_models

ROOT = Path(__file__).resolve().parents[1]


def test_setup_packs_match_download_catalog():
    ps = (ROOT / "scripts/setup_studio.ps1").read_text(encoding="utf-8-sig")
    xaml = (ROOT / "scripts/setup_window.xaml").read_text(encoding="utf-8-sig")
    ET.fromstring(xaml)
    for pack in ("starter", "blackwell", "anim"):
        items = download_models.select_items(pack, None)
        assert items and not any(item["group"] == "minimax_h3" for item in items)
        size = sum(item["expected_bytes"] for item in items)
        assert f"{pack}={size}L" in ps
        assert f"{size / 1e9:.1f} GB" in xaml
    assert "minimax_h3" not in ps
    assert "--verify-only" in ps and "/workspace/models" in ps
    assert "setup_studio.ps1" in (ROOT / "Setup Spiffy Asset Studio.cmd").read_text()


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell and WPF")
def test_setup_windows_choices_and_safety(tmp_path):
    script = r"""
$ErrorActionPreference = 'Stop'
. ./scripts/setup_studio.ps1 -Action Library
$dir = $env:STUDIO_TEST_DESKTOP
if (!$dir -or !(Test-Path -LiteralPath $dir -PathType Container)) { throw 'Missing temporary desktop' }
$shell = New-Object -ComObject WScript.Shell
foreach ($verb in 'Start','Stop') {
    $old = $shell.CreateShortcut((Join-Path $dir "$verb Game Asset Studio.lnk"))
    $old.TargetPath = Join-Path $Root "$verb-Studio.cmd"
    if ($verb -eq 'Stop') { $old.TargetPath = Join-Path $dir 'another-install.cmd' }
    $old.WorkingDirectory = $Root
    $old.Description = "$verb Game Asset Studio Community"
    $old.Save()
}
New-StudioShortcuts -Desktop $dir
New-StudioShortcuts -Desktop $dir
if (Test-Path -LiteralPath (Join-Path $dir 'Start Game Asset Studio.lnk')) { throw 'Duplicate legacy shortcut' }
if (!(Test-Path -LiteralPath (Join-Path $dir 'Stop Game Asset Studio.lnk'))) { throw 'Changed another install' }
foreach ($verb in 'Start','Stop') {
    $new = $shell.CreateShortcut((Join-Path $dir "$verb Spiffy Asset Studio.lnk"))
    if ($new.TargetPath -ne (Join-Path $Root "$verb-Studio.cmd") -or
        $new.Description -ne "$verb Spiffy Asset Studio Community") { throw 'Incorrect shortcut' }
}
$w = New-SetupWindow
if (!$w.FindName('Next') -or $w.FindName('Wan').IsChecked) {throw 'Wizard defaults'}
$w.Close()
if ((Get-StudioVersion) -notmatch '^\d+\.\d+\.\d+') { throw 'Runtime version' }
$memory = @{ DockerBytes=8GB; SystemGiB=32; VramMB=16384; Problems=@(); Occupied=@(); Pack='starter'; Mode='lite' }
if ((Get-MemoryAdvice $memory lite) -notmatch '8 GiB.*16 GiB.*continue.*wslconfig') {throw 'Missing Lite guidance'}
if (Get-InstallProblems $memory standard @()) {throw 'Low memory should warn only'}
$memory.DockerBytes=16GB
if (Get-MemoryAdvice $memory lite) {throw 'Lite threshold'}
if (@(Get-MemoryAdvice $memory standard).Count -ne 2) {throw 'Standard recommendations'}
$memory.DockerBytes=32GB
$memory.SystemGiB=64
if (Get-MemoryAdvice $memory standard) {throw 'Standard threshold'}
$memory.VramMB=12288
if (!(Get-InstallProblems $memory standard @())) {throw 'GPU limit'}
if ((Get-StudioMode 16303 63.9) -ne 'standard') {throw 'Expected Standard'}
if ((Get-StudioMode 12288 64) -ne 'lite') {throw '12 GB GPU'}
if ((Get-StudioMode 16384 32) -ne 'lite') {throw '32 GB RAM'}
if (@(Get-StudioPacks none $false).Count) {throw 'Unexpected download'}
if ((@(Get-StudioPacks starter $true) -join ',') -ne 'starter,anim') {throw 'Pack selection'}
if ((Get-StoragePlan standard @('blackwell','anim')).RecommendedGB -ne 160) {throw 'Storage'}
if ((Get-ComposeOptions lite) -notcontains 'docker-compose.lite.yml') {throw 'Lite compose'}
if ((Get-ComposeOptions standard) -contains 'docker-compose.lite.yml') {throw 'Standard compose'}
$f = @{Mode='standard'; Saved=$null; Occupied=@(8192); Pack='starter'; Problems=@()}
if (!(Get-InstallProblems $f standard @('starter'))) {throw 'Audio conflict missed'}
if (Get-InstallProblems $f lite @('starter')) {throw 'Lite does not use the audio port'}
if (!(Get-InstallProblems $f lite @('blackwell'))) {throw 'GPU compatibility'}
$f.Occupied = @(8190)
if (!(Get-InstallProblems $f lite @())) {throw 'Occupied Studio port'}
$f.Occupied = @()
$f.Saved = @{mode='standard'}
if (!(Get-InstallProblems $f lite @())) {throw 'Saved mode must be preserved'}
$f.Saved = $null
$f.Problems = @('Docker stopped')
if (!(Get-InstallProblems $f lite @())) {throw 'Docker check ignored'}
$env:DOCKER_HOST = 'tcp://example.invalid'
try {Confirm-LocalEngine; throw 'Remote context accepted'} catch {if ($_ -notmatch 'local Docker') {throw}}
Write-Output 'Setup checks passed'
"""
    subprocess.run(["powershell.exe", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass",
                    "-Command", script], check=True, cwd=ROOT, timeout=40,
                    env=dict(os.environ, STUDIO_TEST_DESKTOP=str(tmp_path)))
