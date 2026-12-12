import weakref
import pytest
from studio_runtime import birefnet_cutout as bc, execution_policy as ep


class Session:
    def get_providers(self):return ['CUDAExecutionProvider']
    def disable_fallback(self):pass


def test_extension_strategy_keeps_budget_and_precision_controls():
    before=ep.cuda_arena_options()
    after=ep.cuda_arena_options(strategy='kNextPowerOfTwo')
    assert {k:v for k,v in before.items() if k!='arena_extend_strategy'}=={k:v for k,v in after.items() if k!='arena_extend_strategy'}
    assert after['gpu_mem_limit']==str(8*1024**3)
    with pytest.raises(ValueError):ep.cuda_arena_options(strategy='unbounded')


def test_reusable_session_key_includes_strategy(monkeypatch,tmp_path):
    monkeypatch.setenv('STUDIO_EXECUTION_POLICY','legacy')
    monkeypatch.setattr(bc,'_CACHED_SESSIONS',{})
    monkeypatch.setattr(bc,'_CPU_FALLBACK_SESSIONS',{})
    calls=[]
    monkeypatch.setattr(bc,'create_session',lambda *a,**k:(calls.append(k) or Session()))
    model=tmp_path/'model.onnx'
    a=bc.get_cached_session(model,cuda_arena_mib=8192,cuda_arena_strategy='kNextPowerOfTwo')
    assert bc.get_cached_session(model,cuda_arena_mib=8192,cuda_arena_strategy='kNextPowerOfTwo') is a
    b=bc.get_cached_session(model,cuda_arena_mib=8192,cuda_arena_strategy='kSameAsRequested')
    assert b is not a and len(calls)==2
    assert calls[0]['cuda_arena_strategy']=='kNextPowerOfTwo'


def test_failed_policy_switch_cannot_bypass_caller_release(monkeypatch,tmp_path):
    monkeypatch.setenv('STUDIO_EXECUTION_POLICY','gpu_first')
    monkeypatch.setenv('STUDIO_CPU_ONLY','1')
    monkeypatch.setattr(bc,'_CACHED_SESSIONS',{})
    monkeypatch.setattr(bc,'_CPU_FALLBACK_SESSIONS',{})
    model=tmp_path/'model.onnx';retained=Session();calls=[]
    monkeypatch.setattr(bc,'_GPU_SESSION_REFS',[(str(model.resolve()),weakref.ref(retained),2500)])
    monkeypatch.setattr(bc,'create_session',lambda *a,**k:(calls.append(k) or Session()))
    for _ in range(2):
        with pytest.raises(ep.MemoryReleaseError,match='caller'):
            bc.get_cached_session(model,cuda_arena_mib=8192,cuda_arena_strategy='kNextPowerOfTwo')
    assert not calls
    del retained
    assert isinstance(bc.get_cached_session(model,cuda_arena_mib=8192,cuda_arena_strategy='kNextPowerOfTwo'),Session)
    assert len(calls)==1
