import json
from pathlib import Path
import shutil
import pytest
from scripts.collect_audio_notices import supplemental_notice

SOURCE = Path(__file__).resolve().parents[1]/'studio_audio/notices'


def test_notice_maps_exact_package_version():
    result = supplemental_notice('gradio_client', '2.2.0', SOURCE)
    assert result['source'].is_file() and result['provenance'].is_file()
    assert supplemental_notice('gradio-client', '2.2.1', SOURCE) is None
    assert supplemental_notice('unrelated', '2.2.0', SOURCE) is None


def test_missing_notice_fails_build(tmp_path):
    with pytest.raises(RuntimeError, match='missing'):
        supplemental_notice('gradio-client', '2.2.0', tmp_path)


def test_altered_notice_fails_build(tmp_path):
    shutil.copytree(SOURCE/'gradio-client-2.2.0', tmp_path/'gradio-client-2.2.0')
    (tmp_path/'gradio-client-2.2.0/LICENSE').write_text('wrong licence')
    with pytest.raises(RuntimeError, match='checksum'):
        supplemental_notice('gradio-client', '2.2.0', tmp_path)


def test_mismatched_provenance_fails_build(tmp_path):
    shutil.copytree(SOURCE/'gradio-client-2.2.0', tmp_path/'gradio-client-2.2.0')
    (tmp_path/'gradio-client-2.2.0/PROVENANCE.json').write_text(json.dumps({'package':'gradio-client','version':'2.2.1'}))
    with pytest.raises(RuntimeError, match='version'):
        supplemental_notice('gradio-client', '2.2.0', tmp_path)
