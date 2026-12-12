import json
from pathlib import Path
import sys
import types

from scripts import download_audio_models as downloader
from studio_audio import server as audio_server


def test_gated_missing_audio_download_is_not_success(tmp_path, monkeypatch):
    monkeypatch.delenv('HF_TOKEN', raising=False)
    def forbidden_download(**kwargs):
        raise AssertionError('No network/download is authorized in this regression')
    monkeypatch.setitem(sys.modules, 'huggingface_hub', types.SimpleNamespace(snapshot_download=forbidden_download))
    assert downloader.main(['--engine','stable_audio_open_small','--models-dir',str(tmp_path)]) != 0
    assert not list(tmp_path.iterdir())


def test_audio_config_alone_is_not_installed_weights(tmp_path):
    folder=tmp_path/'sfx/stable-audio-open-small'
    folder.mkdir(parents=True)
    (folder/'model_config.json').write_text('{}',encoding='utf-8')
    manager=audio_server.AudioEngineManager(models_dir=tmp_path)
    assert manager.engine_installed('stable_audio_open_small') is False


@__import__('pytest').mark.parametrize('layout', ['native_pt','empty_diffusers','missing_component'])
def test_stable_audio_layout_matches_supported_loader(tmp_path,layout):
    from studio_runtime.audio_readiness import inspect_engine_weights
    (tmp_path/'unrelated.pt').write_bytes(b'not a supported native checkpoint')
    if layout=='native_pt': (tmp_path/'model_config.json').write_text('{}')
    else:
        index={} if layout=='empty_diffusers' else {'_class_name':'StableAudioPipeline','vae':['diffusers','AutoencoderOobleck']}
        (tmp_path/'model_index.json').write_text(json.dumps(index))
    assert not inspect_engine_weights('stable_audio_open_small',tmp_path)['present']
import asyncio
import pytest
from studio_runtime.audio_readiness import inspect_weights, dependency_status, engine_readiness
from studio_runtime.runtime_diagnostics import audio_service_status


def test_verify_only_does_not_create_or_download(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, 'huggingface_hub', None)
    root=tmp_path/'absent'
    report=tmp_path/'report.json'
    assert downloader.main(['--engine','qwen3_tts_clone','--models-dir',str(root),'--verify-only','--report',str(report)]) == 1
    assert not root.exists()
    assert json.loads(report.read_text())['results'][0]['status']=='missing'


def test_partial_is_explicit_and_still_reports_failure(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv('HF_TOKEN', raising=False)
    assert downloader.main(['--engine','stable_audio_open_small','--models-dir',str(tmp_path),'--allow-partial']) == 0
    assert '"complete": false' in capsys.readouterr().out


@pytest.mark.parametrize('index', [{}, {'weight_map':{}}, {'weight_map':{'a':'missing.safetensors'}}, [], {'weight_map':[]}, {'weight_map':{'a':['invalid']}}, {'weight_map':{'a':'../outside.bin'}}])
def test_bad_or_missing_shards_do_not_report_installed(tmp_path,index):
    (tmp_path/'model.safetensors').write_bytes(b'local-test')
    (tmp_path/'model.safetensors.index.json').write_text(json.dumps(index))
    assert not inspect_weights(tmp_path)['present']


def test_zero_size_and_config_are_not_weights(tmp_path):
    (tmp_path/'model.safetensors').touch()
    (tmp_path/'config.json').write_text('{}')
    assert inspect_weights(tmp_path)['status']=='missing'


def test_incomplete_tango_install_is_not_skipped_as_success(tmp_path,monkeypatch):
    folder=tmp_path/'sfx/tangoflux';folder.mkdir(parents=True)
    weights=folder/'vae.safetensors';weights.write_bytes(b'preserve')
    monkeypatch.setitem(sys.modules,'huggingface_hub',None)
    assert downloader.main(['--engine','tangoflux','--models-dir',str(tmp_path),'--verify-only']) == 1
    assert not audio_server.AudioEngineManager(models_dir=tmp_path).engine_installed('tangoflux')
    assert weights.read_bytes()==b'preserve'


def test_tango_requires_local_text_encoder_without_downloading(tmp_path, monkeypatch):
    from studio_runtime.audio_readiness import inspect_engine_weights
    monkeypatch.setitem(sys.modules,'huggingface_hub',None)
    (tmp_path/'config.json').write_text('{}')
    for name in ('vae.safetensors','tangoflux.safetensors'):(tmp_path/name).write_bytes(b'fixture')
    report=inspect_engine_weights('tangoflux',tmp_path)
    assert not report['present']
    assert any('text encoder' in name for name in report['missing_components'])
    text=tmp_path/'text_encoder';text.mkdir()
    (text/'config.json').write_text('{}');(text/'model.safetensors').write_bytes(b'fixture')
    (text/'tokenizer_config.json').write_text('{}');(text/'spiece.model').write_bytes(b'fixture')
    assert inspect_engine_weights('tangoflux',tmp_path)['present']


def test_explicit_tango_setup_stages_existing_required_encoder(tmp_path, monkeypatch):
    calls=[]
    def snapshot_download(repo_id, local_dir, **kwargs):
        calls.append(repo_id);folder=Path(local_dir);folder.mkdir(parents=True,exist_ok=True)
        (folder/'config.json').write_text('{}')
        if repo_id=='declare-lab/TangoFlux':
            for name in ('vae.safetensors','tangoflux.safetensors'):(folder/name).write_bytes(b'fixture')
        else:
            assert repo_id=='google/flan-t5-large'
            (folder/'model.safetensors').write_bytes(b'fixture')
            (folder/'tokenizer_config.json').write_text('{}');(folder/'spiece.model').write_bytes(b'fixture')
    monkeypatch.setitem(sys.modules,'huggingface_hub',types.SimpleNamespace(snapshot_download=snapshot_download))
    assert downloader.main(['--engine','tangoflux','--models-dir',str(tmp_path)])==0
    assert calls==['declare-lab/TangoFlux','google/flan-t5-large']


def test_t5_rejects_unrelated_weights_and_validates_cached_shards(tmp_path,monkeypatch):
    from studio_runtime.audio_readiness import inspect_t5_directory
    repo=tmp_path/'models--google--flan-t5-large';folder=repo/'snapshots/revision';folder.mkdir(parents=True)
    for name in ('config.json','tokenizer_config.json'):(folder/name).write_text('{}')
    (folder/'spiece.model').write_bytes(b'fixture')
    (folder/'unrelated.pt').write_bytes(b'fixture')
    assert not inspect_t5_directory(folder)
    (repo/'blobs').mkdir();blob=repo/'blobs/weight';blob.write_bytes(b'fixture')
    shard=folder/'model-00001-of-00001.safetensors';shard.write_bytes(b'fixture')
    # Simulate link resolution portably; the Linux image audit covers real links.
    original_resolve=Path.resolve
    target=[blob]
    monkeypatch.setattr(Path,'resolve',lambda self,*a,**kw: original_resolve(target[0],*a,**kw) if self==shard else original_resolve(self,*a,**kw))
    (folder/'model.safetensors.index.json').write_text(json.dumps({'weight_map':{'a':shard.name}}))
    assert not inspect_t5_directory(folder)
    assert inspect_t5_directory(folder,cache_repository=repo)
    target[0]=tmp_path/'outside';target[0].write_bytes(b'outside')
    assert not inspect_t5_directory(folder,cache_repository=repo)


def test_tango_new_setup_cannot_use_cache_to_mask_incomplete_staging(tmp_path,monkeypatch):
    from studio_runtime import audio_readiness
    cached=tmp_path/'cache';cached.mkdir()
    monkeypatch.setattr(audio_readiness,'resolve_tango_text_encoder',lambda _:cached)
    def snapshot_download(repo_id,local_dir,**kwargs):
        folder=Path(local_dir);folder.mkdir(parents=True,exist_ok=True)
        (folder/'config.json').write_text('{}')
        for name in ('vae.safetensors','tangoflux.safetensors'):(folder/name).write_bytes(b'fixture')
    monkeypatch.setitem(sys.modules,'huggingface_hub',types.SimpleNamespace(snapshot_download=snapshot_download))
    assert downloader.main(['--engine','tangoflux','--models-dir',str(tmp_path/'models')])==1
    assert not (tmp_path/'models/sfx/tangoflux').exists()


def test_existing_weights_preserved_without_import_or_download(tmp_path,monkeypatch):
    folder=tmp_path/'tts/qwen3-tts-1.7b-base';folder.mkdir(parents=True)
    weights=folder/'model.safetensors';weights.write_bytes(b'preserved')
    for name in ('config.json','tokenizer_config.json','vocab.json','speech_tokenizer/config.json'):
        target=folder/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_text('{}')
    (folder/'merges.txt').write_text('# fixture')
    (folder/'speech_tokenizer/model.safetensors').write_bytes(b'preserved tokenizer')
    before=weights.stat().st_mtime_ns
    monkeypatch.setitem(sys.modules,'huggingface_hub',None)
    assert downloader.main(['--engine','qwen3_tts_clone','--models-dir',str(tmp_path)])==0
    assert weights.read_bytes()==b'preserved' and weights.stat().st_mtime_ns==before


def test_partial_download_is_staged_and_never_replaces_existing(tmp_path,monkeypatch):
    def failed(**kwargs):
        (Path(kwargs['local_dir'])/'partial.bin').write_bytes(b'partial')
        raise RuntimeError('simulated interrupted transfer')
    monkeypatch.setitem(sys.modules,'huggingface_hub',types.SimpleNamespace(snapshot_download=failed))
    assert downloader.main(['--engine','qwen3_tts_clone','--models-dir',str(tmp_path)])==1
    assert not (tmp_path/'tts/qwen3-tts-1.7b-base').exists()
    assert list(tmp_path.rglob('partial.bin'))
    assert not list(tmp_path.rglob('*.lock'))


def test_incomplete_existing_folder_is_preserved(tmp_path,monkeypatch):
    folder=tmp_path/'tts/qwen3-tts-1.7b-base';folder.mkdir(parents=True)
    (folder/'config.json').write_text('{}')
    monkeypatch.setitem(sys.modules,'huggingface_hub',None)
    assert downloader.main(['--engine','qwen3_tts_clone','--models-dir',str(tmp_path)])==1
    assert (folder/'config.json').read_text()=='{}'


def test_report_inside_models_is_rejected_before_download(tmp_path,monkeypatch):
    monkeypatch.setitem(sys.modules,'huggingface_hub',None)
    assert downloader.main(['--engine','qwen3_tts_clone','--models-dir',str(tmp_path),'--report',str(tmp_path/'report.json')])==2
    assert not list(tmp_path.iterdir())


def test_readiness_distinguishes_weights_dependencies_and_license(tmp_path,monkeypatch):
    from studio_runtime import audio_readiness as readiness
    monkeypatch.setattr(readiness,'dependency_status',lambda _: {'missing':['torch'],'status':'missing_dependencies'})
    data=engine_readiness('tangoflux',audio_server.AUDIO_ENGINES['tangoflux'],tmp_path)
    assert data['weights']['status']=='missing'
    assert data['dependencies']['status']=='missing_dependencies'
    assert data['license']['status']=='restricted_non_commercial'
    assert data['model_load_verified'] is False
    built=engine_readiness('procedural_synth',audio_server.AUDIO_ENGINES['procedural_synth'],tmp_path)
    assert built['weights']['status']=='not_required'
    assert built['license']['status']=='permissive'
    assert dependency_status('qwen3_tts_clone',lambda name: None)['status']=='missing_dependencies'


def test_unavailable_audio_does_not_claim_missing_weights():
    result=asyncio.run(audio_service_status(None,'http://127.0.0.1:1'))
    assert result['service_status']=='unavailable'
    assert result['readiness']['weights']=='unknown'
    assert result['engines']=={}


def test_older_audio_service_remains_compatible():
    class Response:
        status=200
        async def __aenter__(self): return self
        async def __aexit__(self,*args): pass
        async def json(self): return {'ok':True,'engines':{'legacy':{'installed':True}}}
    class Session:
        def get(self,*args,**kwargs): return Response()
    result=asyncio.run(audio_service_status(Session(),'http://127.0.0.1:1'))
    assert result['reachable'] is True
    assert result['engines']['legacy']['installed'] is True
    assert result['engines']['legacy']['readiness']['status']=='unknown'
