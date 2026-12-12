import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


def test_zero_dependency_mcp_source_remains_python_310_compatible():
    exe = os.environ.get('GAS_TEST_PYTHON_310') or shutil.which('python3.10')
    if not exe and sys.version_info[:2] == (3, 10):
        exe = sys.executable
    if not exe:
        pytest.skip('Set GAS_TEST_PYTHON_310 for the native Python 3.10 MCP compatibility check')
    source = (Path(__file__).resolve().parents[1] / 'studio_mcp/server.py').read_text(encoding='utf-8')
    result = subprocess.run([exe, '-B', '-S', '-c', "import sys; compile(sys.stdin.read(), 'studio_mcp/server.py', 'exec')"],
                            input=source, text=True, capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
