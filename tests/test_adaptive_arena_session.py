import time
import pytest
from studio_runtime import execution_policy as ep
from studio_runtime import birefnet_cutout as bc


def receipt(used=2500, age=0):
    now=time.monotonic()-age
    return dict(device_uuid='gpu', requested_mib=10240,baseline_used_mib=used,
                samples=[dict(uuid='gpu',total_mib=16303,used_mib=used,free_mib=15996-used,
                              monotonic_s=now-2.2+i*.2) for i in range(12)])


def test_larger_budget_requires_fresh_matching_raw_telemetry():
    assert ep.cuda_arena_options(10240,admission=receipt())['gpu_mem_limit']==str(10*1024**3)
    with pytest.raises(ep.MemoryReleaseError):ep.cuda_arena_options(10240)
    with pytest.raises(ValueError):ep.cuda_arena_options(10240,admission=receipt(age=1))
    with pytest.raises(ep.MemoryReleaseError):ep.cuda_arena_options(10240,admission=receipt(used=4000))
    with pytest.raises(ep.MemoryReleaseError):ep.cuda_arena_options(10496,admission=receipt())


def test_same_model_reuses_admitted_session_without_rebudgeting(monkeypatch,tmp_path):
    monkeypatch.setenv('STUDIO_EXECUTION_POLICY','gpu_first')
    monkeypatch.setenv('STUDIO_CPU_ONLY','1')
    monkeypatch.setattr(bc,'_CACHED_SESSIONS',{})
    monkeypatch.setattr(bc,'_CPU_FALLBACK_SESSIONS',{})
    monkeypatch.setattr(bc,'_GPU_SESSION_REFS',[])
    monkeypatch.setattr(bc,'_device_policy',lambda:'auto')
    monkeypatch.setattr(bc,'_register_nvidia_dlls',lambda:None)
    monkeypatch.setattr(bc.ort,'get_available_providers',lambda:['CUDAExecutionProvider','CPUExecutionProvider'])
    counts=[]; calls=[]
    monkeypatch.setattr(ep,'admit_cuda_arena',lambda size:(counts.append(size) or receipt()))
    class Session:
        def get_providers(self):return ['CUDAExecutionProvider']
        def disable_fallback(self):self.disabled=True
    monkeypatch.setattr(bc.ort,'InferenceSession',lambda *a,**k:(calls.append(k) or Session()))
    model=tmp_path/'model.onnx';model.touch()
    args=dict(strict_gpu=True,cuda_arena_mib=10240,cuda_arena_strategy='kNextPowerOfTwo')
    first=bc.get_cached_session(model,**args)
    monkeypatch.setattr(ep,'admit_cuda_arena',lambda *a:pytest.fail('Rebudgeted live session'))
    assert all(bc.get_cached_session(model,**args) is first for _ in range(14))
    assert counts==[10240] and len(calls)==1 and first.disabled
    assert calls[0]['providers'][0][1]['gpu_mem_limit']==str(10*1024**3)
    assert calls[0]['providers'][0][1]['cudnn_conv_use_max_workspace']=='0'


def test_admission_failure_precedes_session_creation(monkeypatch,tmp_path):
    monkeypatch.setenv('STUDIO_EXECUTION_POLICY','legacy')
    monkeypatch.setattr(bc,'_device_policy',lambda:'auto')
    monkeypatch.setattr(bc,'_register_nvidia_dlls',lambda:None)
    monkeypatch.setattr(bc.ort,'get_available_providers',lambda:['CUDAExecutionProvider'])
    def fail(*a):raise ep.MemoryReleaseError('No headroom')
    monkeypatch.setattr(ep,'admit_cuda_arena',fail)
    monkeypatch.setattr(bc.ort,'InferenceSession',lambda *a,**k:pytest.fail('Loaded before admission'))
    model=tmp_path/'model.onnx';model.touch()
    with pytest.raises(ep.MemoryReleaseError,match='headroom'):
        bc.create_session(model,cuda_arena_mib=10240)


@pytest.mark.parametrize("size", [4097, 5000, 8191])
def test_existing_explicit_arena_sizes_remain_compatible(size):
    assert ep.cuda_arena_options(size)["gpu_mem_limit"] == str(size * ep.MIB)
