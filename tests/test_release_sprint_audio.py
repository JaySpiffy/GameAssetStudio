"""Offline, model-free reproductions of release-sprint loader failures."""
import sys
import types

import pytest

from studio_audio.server import AUDIO_ENGINES, AudioEngineManager
from studio_runtime import audio_readiness


def local_manager(tmp_path, monkeypatch, engine):
    folder = tmp_path / AUDIO_ENGINES[engine]['local_subdir']
    folder.mkdir(parents=True)
    (folder / 'model.safetensors').write_bytes(b'fixture, never loaded')
    monkeypatch.setitem(sys.modules, 'torch', types.SimpleNamespace(
        cuda=types.SimpleNamespace(is_available=lambda: False), float32='float32'))
    return AudioEngineManager(models_dir=tmp_path), folder


def test_qwen_loader_explicitly_forbids_downloads(tmp_path, monkeypatch):
    manager, folder = local_manager(tmp_path, monkeypatch, 'qwen3_tts_clone')
    calls = []
    def load(path, **kwargs):
        calls.append((path, kwargs))
        return object()
    monkeypatch.setitem(sys.modules, 'qwen_tts', types.SimpleNamespace(
        Qwen3TTSModel=types.SimpleNamespace(from_pretrained=load)))
    manager._load_tts_sync('qwen3_tts_clone')
    assert calls[0][0] == str(folder)
    assert calls[0][1].get('local_files_only') is True


@pytest.mark.parametrize('engine,module,klass', [
    ('chatterbox', 'chatterbox.tts', 'ChatterboxTTS'),
    ('chatterbox_turbo', 'chatterbox.tts_turbo', 'ChatterboxTurboTTS'),
])
def test_chatterbox_missing_local_loader_never_falls_back_to_download(
        tmp_path, monkeypatch, engine, module, klass):
    manager, _ = local_manager(tmp_path, monkeypatch, engine)
    calls = []
    fake = types.SimpleNamespace(from_pretrained=lambda **kw: calls.append(kw))
    monkeypatch.setitem(sys.modules, 'chatterbox', types.ModuleType('chatterbox'))
    monkeypatch.setitem(sys.modules, module, types.SimpleNamespace(**{klass: fake}))
    with pytest.raises(RuntimeError, match='local.*load|from_local'):
        manager._load_tts_sync(engine)
    assert not calls


def test_dependency_versions_are_checked_without_importing_frameworks(monkeypatch):
    from importlib.metadata import PackageNotFoundError
    from email.message import Message
    def dist(name):
        values = {
            'qwen-tts': ('0.1.1', ['transformers==4.57.3', 'torch>=2.5']),
            'transformers': ('5.2.0', []), 'torch': ('2.11.0', []),
            'torchaudio': ('2.6.0', ['torch==2.6.0']),
            'numpy': ('1.26.4', []), 'soundfile': ('0.13.1', []),
        }
        if name not in values:
            raise PackageNotFoundError(name)
        version, requirements = values[name]
        metadata = Message(); metadata['Name'] = name
        return types.SimpleNamespace(version=version, requires=requirements, metadata=metadata)
    result = audio_readiness.dependency_status('qwen3_tts_clone', lambda _: object(), distribution=dist)
    assert result['status'] == 'incompatible_dependencies'
    assert any('transformers' in c for c in result['conflicts'])
    assert any('torch' in c for c in result['conflicts'])
    assert 'import_tested' not in result or result['import_tested'] is False


def test_stable_unknown_local_format_is_actionable_and_never_downloads(tmp_path, monkeypatch):
    manager, _ = local_manager(tmp_path, monkeypatch, 'stable_audio_open_small')
    with pytest.raises(FileNotFoundError, match='model_config.json|model_index.json'):
        manager._load_stable_audio_sync()


def test_ace_adapter_blocks_downloads_and_model_code_writes(tmp_path):
    from studio_runtime.audio_local import local_ace_handler
    calls = []
    class Handler:
        def _ensure_models_present(self, **kwargs): calls.append('download')
        def _sync_model_code_if_needed(self, *args): calls.append('write')
    checks = types.SimpleNamespace(
        check_main_model_exists=lambda root: False,
        check_model_exists=lambda name, root: False,
        check_vae_exists=lambda name, root: False,
        _check_code_mismatch=lambda name, root: ['modeling.py'],
    )
    handler = local_ace_handler(Handler, checks)
    error = handler._ensure_models_present(checkpoint_path=tmp_path,
        config_path='acestep-v15-turbo', prefer_source=None)
    assert error[1] is False and 'local' in error[0].lower()
    with pytest.raises(RuntimeError, match='code.*mismatch|mismatch.*code'):
        handler._sync_model_code_if_needed('acestep-v15-turbo', tmp_path)
    assert calls == []
