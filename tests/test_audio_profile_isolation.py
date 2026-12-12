"""Real CPU subprocess contract for isolated existing audio dependencies."""
import sys

import pytest


def test_audio_profile_worker_reuses_one_process_and_confines_outputs(tmp_path):
    from studio_audio.profile_worker import AudioProfileWorker
    worker = AudioProfileWorker(sys.executable, tmp_path/'models', (tmp_path/'output',), 'test')
    try:
        first = worker.request('status')
        pid = worker.process.pid
        assert first['ok']
        result = worker.request('sfx', {'engine':'procedural_synth','prompt':'metal bell',
            'duration_s':0.25,'variants':1,'out_dir':str(tmp_path/'output')})
        assert result['ok'] and result['engine']=='procedural_synth'
        assert worker.process.pid == pid
        with pytest.raises(ValueError, match='allowed output roots'):
            worker.request('sfx', {'engine':'procedural_synth','prompt':'bell',
                'out_dir':str(tmp_path/'outside')})
        assert not (tmp_path/'outside').exists()
        with pytest.raises(ValueError, match='Unsupported'):
            worker.request('__import__', {})
    finally:
        worker.close()
    assert worker.process.poll() is not None


def test_profile_selection_keeps_existing_engine_identifiers():
    from studio_audio.profile_worker import profile_for_engine
    assert profile_for_engine('qwen3_tts_clone') == 'qwen'
    assert profile_for_engine('chatterbox_turbo') == 'chatterbox'
    assert profile_for_engine('stable_audio_open_small') == 'stable'
    assert profile_for_engine('tangoflux') == 'tangoflux'
    assert profile_for_engine('ace_step_1_5') == 'ace'
    assert profile_for_engine('procedural_synth') is None
    with pytest.raises(ValueError):
        profile_for_engine('../../private_engine')


def test_manager_switches_profiles_serially_and_preserves_explicit_fallback(tmp_path, monkeypatch):
    from studio_audio import server
    from studio_audio import profile_worker
    monkeypatch.setenv('STUDIO_AUDIO_ENV_ROOT',str(tmp_path/'envs'))
    events=[]
    class Worker:
        def __init__(self, python, models_dir, allowed_roots, profile):
            self.profile=profile; events.append('start:'+profile)
        def request(self, operation, params):
            return {'ok':True,'engine':params['engine'],'_profile_loaded_model':params['engine']}
        def close(self): events.append('close:'+self.profile)
        def is_alive(self): return True
    monkeypatch.setattr(profile_worker,'AudioProfileWorker',Worker)
    for profile in ('qwen','chatterbox'):
        exe=tmp_path/'envs'/profile/'bin/python';exe.parent.mkdir(parents=True);exe.touch()
    mgr=server.AudioEngineManager(models_dir=tmp_path/'models',allowed_out_roots=(tmp_path/'out',))
    mgr.dispatch_generation_sync('tts',{'engine':'qwen3_tts_custom','auto_unload':False})
    mgr.dispatch_generation_sync('tts',{'engine':'qwen3_tts_clone','auto_unload':False})
    mgr.dispatch_generation_sync('tts',{'engine':'chatterbox','auto_unload':True})
    assert events == ['start:qwen','close:qwen','start:chatterbox','close:chatterbox']
    assert mgr.active_model_name is None
    result=mgr.dispatch_generation_sync('sfx',{'engine':'stable_audio_open_small','prompt':'bell',
        'duration_s':0.25,'out_dir':str(tmp_path/'out'),'allow_procedural_fallback':True})
    assert result['engine']=='procedural_synth'
    assert result['requested_engine']=='stable_audio_open_small'
    assert result['files'][0]['fallback_reason']


def test_profile_readiness_distinguishes_installation_and_model_verification(tmp_path):
    import json
    from studio_audio.profile_worker import profile_dependency_report
    assert profile_dependency_report(tmp_path,'qwen3_tts_clone')['status']=='missing_dependencies'
    report=tmp_path/'qwen/installation.json';report.parent.mkdir()
    exe=tmp_path/'qwen/bin/python';exe.parent.mkdir();exe.touch()
    report.write_text(json.dumps({'schema_version':1,'profile':'qwen','ok':True,'pip_check_exit':0,
        'pip_check':'No broken requirements found.','imports':[{'module':m,'ok':True} for m in ('torch','torchaudio','qwen_tts')],
        'versions':{'torch':'2.10.0+cu128','unrelated-build-package':'1.0'},'model_load_verified':False,'gpu_verified':False}))
    result=profile_dependency_report(tmp_path,'qwen3_tts_clone')
    assert result['status']=='cpu_imports_verified'
    assert result['model_load_verified'] is False and result['gpu_verified'] is False
    assert result['versions']=={'torch':'2.10.0+cu128'}
    assert result['verified_distribution_count']==2
    exe.unlink()
    assert profile_dependency_report(tmp_path,'qwen3_tts_clone')['status']=='missing_dependencies'
    exe.touch()
    data=json.loads(report.read_text());data['imports']=[{'module':'qwen_tts','ok':True}]
    report.write_text(json.dumps(data))
    assert profile_dependency_report(tmp_path,'qwen3_tts_clone')['status']=='incompatible_dependencies'
    report.write_text('{}')
    assert profile_dependency_report(tmp_path,'qwen3_tts_clone')['status']=='incompatible_dependencies'


def test_native_stdout_is_separate_from_worker_protocol():
    import subprocess
    code='from studio_audio.profile_worker import protocol_output; import os; out=protocol_output(); os.write(1,b"native diagnostic\\n"); out.write("{\\"ok\\":true}\\n"); out.flush()'
    run=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,timeout=15)
    assert run.returncode==0,run.stderr
    assert run.stdout=='{"ok":true}\n'
    assert 'native diagnostic' in run.stderr


def test_verifier_receipts_cannot_overwrite_weights_or_unrelated_files(tmp_path,monkeypatch):
    from scripts.verify_audio_environment import write_receipt
    models=tmp_path/'models';models.mkdir()
    monkeypatch.setenv('AUDIO_MODELS_DIR',str(models))
    data={'kind':'audio_environment_verification','schema_version':1,'profile':'qwen','ok':True}
    arbitrary=tmp_path/'settings.json';arbitrary.write_text('{"preserve":true}')
    with pytest.raises(ValueError):write_receipt(arbitrary,data)
    assert arbitrary.read_text()=='{"preserve":true}'
    with pytest.raises(ValueError):write_receipt(models/'installation.json',data)
    assert not list(models.iterdir())
    path=tmp_path/'installation.json';write_receipt(path,data);write_receipt(path,{**data,'ok':False})
    with pytest.raises(ValueError):write_receipt(path,{**data,'profile':'stable'})


def test_worker_memory_is_not_reported_as_parent_zero(tmp_path):
    from studio_audio.server import AudioEngineManager
    from types import SimpleNamespace
    manager=AudioEngineManager(models_dir=tmp_path)
    manager._profile_worker=SimpleNamespace(process=SimpleNamespace(pid=123),is_alive=lambda:True,profile='qwen')
    manager._profile_busy=True
    assert manager.runtime_stats()['vram_allocated_mb'] is None
    manager._profile_busy=False
    manager._profile_stats={'cuda_available':True,'vram_allocated_mb':1234,'vram_reserved_mb':1400}
    assert manager.runtime_stats()['vram_allocated_mb']==1234
    manager.active_model_name='qwen3_tts_clone'
    manager._profile_worker.is_alive=lambda:False
    snapshot=manager.status_snapshot()
    assert snapshot['loaded_model'] is None
    assert snapshot['gpu_stats_status']=='worker_exited'


def test_receipt_creation_does_not_clobber_a_racing_file(tmp_path, monkeypatch):
    from scripts import verify_audio_environment as verifier
    path=tmp_path/'receipt.json'
    real_link=verifier.os.link
    def racing_link(source, destination, **kwargs):
        path.write_text('{"preserve":"concurrent writer"}')
        return real_link(source, destination, **kwargs)
    monkeypatch.setattr(verifier.os,'link',racing_link)
    with pytest.raises(FileExistsError):
        verifier.write_receipt(path,{'kind':'audio_environment_verification','profile':'qwen'})
    assert path.read_text()=='{"preserve":"concurrent writer"}'


def test_dead_worker_is_replaced_before_dispatch_without_retry(tmp_path, monkeypatch):
    from studio_audio import server, profile_worker
    from types import SimpleNamespace
    monkeypatch.setenv('STUDIO_AUDIO_ENV_ROOT',str(tmp_path/'envs'))
    exe=tmp_path/'envs/qwen/bin/python';exe.parent.mkdir(parents=True);exe.touch()
    events=[]
    manager=server.AudioEngineManager(models_dir=tmp_path/'models')
    manager._profile_worker=SimpleNamespace(profile='qwen',is_alive=lambda:False,close=lambda:events.append('close dead'))
    class Worker:
        def __init__(self,*args): self.profile='qwen';events.append('start')
        def request(self,*args): events.append('dispatch');raise RuntimeError('failed operation')
        def close(self): events.append('close new')
        def is_alive(self): return True
    monkeypatch.setattr(profile_worker,'AudioProfileWorker',Worker)
    with pytest.raises(RuntimeError,match='failed operation'):
        manager.dispatch_generation_sync('tts',{'engine':'qwen3_tts_clone'})
    assert events==['close dead','start','dispatch','close new']


def test_worker_close_is_idempotent(tmp_path, monkeypatch):
    from studio_audio.profile_worker import AudioProfileWorker
    worker=AudioProfileWorker(sys.executable,tmp_path/'models',(tmp_path/'out',),'test')
    worker.close()
    def forbidden(*args,**kwargs): raise AssertionError('already closed process must not be signaled')
    monkeypatch.setattr(worker,'_terminate_group',forbidden)
    worker.close()


def test_liveness_does_not_wait_for_generation_request_mutex(tmp_path):
    import threading
    from studio_audio.profile_worker import AudioProfileWorker
    worker=AudioProfileWorker(sys.executable,tmp_path/'models',(tmp_path/'out',),'test')
    observed=threading.Event()
    try:
        with worker._lock:
            thread=threading.Thread(target=lambda:(worker.is_alive(),observed.set()),daemon=True)
            thread.start()
            assert observed.wait(1), 'Health checks must not wait behind a generation request'
        thread.join(timeout=1)
    finally: worker.close()
