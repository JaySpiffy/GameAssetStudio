import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('target,expected', [('starter',['--preset','starter']), ('blackwell',['--preset','blackwell']), ('anim',['--target','anim']), ('all',['--target','all'])])
def test_powershell_downloader_delegates_without_weight_writes(target, expected, tmp_path):
    shell = shutil.which('pwsh') or shutil.which('powershell')
    if not shell: pytest.skip('PowerShell unavailable on this platform')
    script = str(ROOT/'scripts/download_models.ps1').replace("'", "''")
    command = "function Invoke-WebRequest { throw 'Unexpected web request' }; function curl.exe { throw 'Unexpected legacy network command' }; function docker { throw 'Unexpected container command' }; function Remove-Item { throw 'Unexpected deletion' }; function python { $global:LASTEXITCODE=0; ConvertTo-Json -Compress -InputObject @($args) }; & '" + script + "' -Target " + target + " -VerifyOnly -Verification sha256 -Rehash"
    harness = tmp_path/'powershell_stub.ps1'
    harness.write_text(command, encoding='utf-8')
    result = subprocess.run([shell,'-NoProfile','-ExecutionPolicy','Bypass','-File',str(harness)],capture_output=True,text=True,timeout=20)
    assert result.returncode == 0, result.stderr
    args = json.loads(result.stdout)
    assert args[0].endswith('download_models.py')
    assert args[1:3] == expected
    assert '--verify-only' in args and '--rehash' in args
    assert args[args.index('--verification')+1] == 'sha256'


def test_model_sync_preserves_existing_weights_and_staging():
    source = (ROOT/'scripts/sync_models_to_volume.ps1').read_text(encoding='utf-8')
    assert 'cp -an /src/. /dst/' in source
    assert 'rm -f' not in source and 'cp -au' not in source


def test_docker_context_excludes_private_local_material():
    rules = (ROOT/'.dockerignore').read_text(encoding='utf-8').splitlines()
    for rule in ('.git', '.env', '.env.*', 'models', 'input', 'output', '**/Dogfood*', '**/dogfood*'):
        assert rule in rules
