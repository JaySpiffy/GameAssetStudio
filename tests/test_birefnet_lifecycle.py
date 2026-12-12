from pathlib import Path
from types import SimpleNamespace
import weakref
import numpy as np
import pytest
from PIL import Image
from studio_runtime import birefnet_cutout as bc


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setattr(bc, '_check_cpu_headroom', lambda: None)
    monkeypatch.setattr(bc, '_CACHED_SESSIONS', {})
    monkeypatch.setattr(bc, '_CPU_FALLBACK_SESSIONS', {})
    monkeypatch.setenv('STUDIO_BIREFNET_DEVICE', 'auto')
    monkeypatch.setenv('STUDIO_CUTOUT_CPU_THREADS', '4')
    monkeypatch.setattr(bc, '_register_nvidia_dlls', lambda: None)
    monkeypatch.setattr(bc, '_device_policy', lambda: 'auto')
    from studio_runtime import execution_policy as ep
    monkeypatch.setattr(ep, "board_sample", lambda: ep.MemorySample(16384, 14000, 0, 0))


class Session:
    def __init__(self, provider='CUDAExecutionProvider', fail=False):
        self.provider=provider;self.fail=fail;self.disabled=False;self.runs=0
    def get_providers(self):return [self.provider]
    def disable_fallback(self):self.disabled=True
    def get_inputs(self):return [SimpleNamespace(name='input',shape=[1,3,8,8])]
    def get_outputs(self):return [SimpleNamespace(name='output')]
    def run(self,*args):
        self.runs+=1
        if self.fail:raise RuntimeError('GPU failure')
        return [np.ones((1,1,8,8),dtype=np.float32)]


def test_release_drops_both_cache_owners_without_disrupting_other_model(tmp_path):
    a=str((tmp_path/'a.onnx').resolve());b=str((tmp_path/'b.onnx').resolve())
    primary=Session();fallback=Session('CPUExecutionProvider')
    refs=[weakref.ref(primary),weakref.ref(fallback)]
    bc._CACHED_SESSIONS[a+'|device=auto|threads=4']=primary
    bc._CPU_FALLBACK_SESSIONS[a+'|threads=4']=fallback
    bc._CPU_FALLBACK_SESSIONS[b+'|threads=4']=Session()
    del primary,fallback
    bc.release_cached_session(Path(a))
    assert all(ref() is None for ref in refs)
    assert len(bc._CPU_FALLBACK_SESSIONS)==1
    bc.release_cached_session();assert not bc._CPU_FALLBACK_SESSIONS


def test_same_model_batch_reuses_one_session_and_policy_change_releases_fallback(tmp_path,monkeypatch):
    model=tmp_path/'a.onnx';calls=[]
    monkeypatch.setattr(bc,'create_session',lambda *a,**kw:(calls.append(kw) or Session()))
    one=bc.get_cached_session(model)
    assert all(bc.get_cached_session(model) is one for _ in range(12))
    assert len(calls)==1
    bc._CPU_FALLBACK_SESSIONS[str(model.resolve())+'|threads=4']=Session()
    monkeypatch.setenv('STUDIO_CUTOUT_CPU_THREADS','2')
    assert bc.get_cached_session(model) is not one
    assert not bc._CPU_FALLBACK_SESSIONS


@pytest.mark.parametrize('failure',['missing_provider','constructor','returned_cpu'])
def test_strict_creation_never_retries_on_cpu(tmp_path,monkeypatch,failure):
    model=tmp_path/'model.onnx';model.touch();calls=[]
    monkeypatch.setattr(bc.ort,'get_available_providers',lambda:['CPUExecutionProvider'] if failure=='missing_provider' else ['CUDAExecutionProvider','CPUExecutionProvider'])
    def factory(*args,**kwargs):
        calls.append(kwargs)
        if failure=='constructor':raise RuntimeError('load failed')
        return Session('CPUExecutionProvider')
    monkeypatch.setattr(bc.ort,'InferenceSession',factory)
    with pytest.raises(RuntimeError):bc.create_session(model,strict_gpu=True)
    assert len(calls)<=1


def test_strict_runtime_failure_never_creates_cpu_session(monkeypatch,tmp_path):
    sess=Session(fail=True)
    def forbidden(*a,**kw):pytest.fail('CPU fallback construction attempted')
    monkeypatch.setattr(bc.ort,'InferenceSession',forbidden)
    with pytest.raises(RuntimeError,match='GPU failure'):
        bc.predict_alpha_birefnet(Image.new('RGB',(8,8)),tmp_path/'a.onnx',session=sess,allow_fallback=False)
    assert sess.runs==1 and not bc._CPU_FALLBACK_SESSIONS


def test_strict_session_remains_strict_with_default_prediction_arguments(monkeypatch,tmp_path):
    sess=Session(fail=True);sess._studio_strict_gpu=True
    monkeypatch.setattr(bc.ort,'InferenceSession',lambda *a,**kw:pytest.fail('Strict session fell back'))
    with pytest.raises(RuntimeError,match='GPU failure'):
        bc.predict_alpha_birefnet(Image.new('RGB',(8,8)),tmp_path/'a.onnx',session=sess)


def test_existing_cpu_fallback_reuses_and_releases_session(tmp_path,monkeypatch):
    cpu=Session('CPUExecutionProvider');calls=[]
    monkeypatch.setattr(bc.ort,'InferenceSession',lambda *a,**kw:(calls.append(kw) or cpu))
    for _ in range(3):bc.predict_alpha_birefnet(Image.new('RGB',(8,8)),tmp_path/'a.onnx',session=Session(fail=True))
    assert len(calls)==1 and cpu.runs==3
    bc.release_cached_session();assert not bc._CPU_FALLBACK_SESSIONS


def test_strict_session_disables_ort_retry_and_profiles(tmp_path,monkeypatch):
    model=tmp_path/'a.onnx';model.touch();sess=Session();calls=[]
    monkeypatch.setattr(bc.ort,'get_available_providers',lambda:['CUDAExecutionProvider','CPUExecutionProvider'])
    monkeypatch.setattr(bc.ort,'InferenceSession',lambda *a,**kw:(calls.append(kw) or sess))
    assert bc.create_session(model,strict_gpu=True,profile_prefix=str(tmp_path/'trace')) is sess
    assert sess.disabled and calls[0]['sess_options'].enable_profiling


@pytest.mark.parametrize('failure',[None,RuntimeError,SystemExit,KeyboardInterrupt])
def test_warm_worker_cleans_sessions_on_success_failure_and_interrupt(monkeypatch,failure):
    import io
    from scripts import studio_worker as worker
    def run(*args):
        bc._CACHED_SESSIONS['model|device=auto']=Session()
        bc._CPU_FALLBACK_SESSIONS['model|threads=4']=Session('CPUExecutionProvider')
        if failure:raise failure(1)
        return 0
    monkeypatch.setattr(worker.studio_cli,'main',run)
    if failure is KeyboardInterrupt:
        with pytest.raises(KeyboardInterrupt):worker._execute_batch_command('test',[],io.StringIO())
    else:
        assert worker._execute_batch_command('test',[],io.StringIO())==(1 if failure else 0)
    assert not bc._CACHED_SESSIONS and not bc._CPU_FALLBACK_SESSIONS


def test_warm_worker_reports_cleanup_failure(monkeypatch):
    import io,json
    from scripts import studio_worker as worker
    monkeypatch.setattr(worker.studio_cli,'main',lambda *a:0)
    def fail():raise RuntimeError('cleanup refused')
    monkeypatch.setattr(bc,'release_cached_session',fail)
    output=io.StringIO()
    assert worker._execute_batch_command('test',[],output)==1
    events=[json.loads(line) for line in output.getvalue().splitlines()]
    assert any('Session cleanup failed' in e.get('line','') for e in events)
