"""Shared-edition lifecycle contracts; no CUDA contexts, weights or inference."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import sys
import weakref
import pytest
from studio_runtime import execution_policy as ep


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.delenv('STUDIO_EXECUTION_POLICY', raising=False)
    monkeypatch.delenv('STUDIO_AUDIO_DEVICE', raising=False)


def sample(used=2500, reserved=0, allocated=0):
    return ep.MemorySample(16384, 16384-used, reserved, allocated)


def timer():
    now = [0.0]
    return lambda: now[0], lambda dt: now.__setitem__(0, now[0]+dt)


def test_release_waits_for_owned_allocator_and_stable_board():
    clock, sleep = timer()
    seen = []
    def probe():
        seen.append(clock())
        return sample(reserved=8000, allocated=7000) if clock() < .3 else sample()
    assert ep.wait_for_release(probe, clock=clock, sleep=sleep) == sample()
    assert clock() >= .8 and len(seen) >= 9


@pytest.mark.parametrize('bad', [sample(reserved=100), sample(allocated=17,reserved=20),
                               sample(used=14500), sample(used=15500),
                               ep.MemorySample(16384,float('nan'),0,0)])
def test_unreleased_invalid_or_over_cap_memory_cannot_admit_stage(bad):
    clock,sleep=timer()
    with pytest.raises(ep.MemoryReleaseError):
        ep.wait_for_release(lambda:bad, timeout_s=.5, clock=clock,sleep=sleep)


def test_unload_ack_is_not_release_proof(monkeypatch):
    calls=[]
    def http(url,**kw):
        calls.append(url)
        return {}  # /free succeeds but stats are absent.
    with pytest.raises(ep.MemoryReleaseError):ep.release_comfy(http,'http://isolated')
    assert calls==['http://isolated/free','http://isolated/system_stats']


def test_comfy_free_stat_subtracts_reclaimable_allocator_bytes():
    data={'devices':[dict(type='cuda',vram_total=16384*ep.MIB,vram_free=10000*ep.MIB,
                          torch_vram_total=4000*ep.MIB,torch_vram_free=3000*ep.MIB)]}
    got=ep.comfy_sample(lambda *a,**k:data,'http://isolated')
    assert got.free_mib==7000 and got.owned_allocated_mib==1000


def test_decode_selection_prefers_gpu_without_changing_quality():
    assert ep.choose_full_decode(sample(),required_mib=6144)=='cuda'
    assert ep.choose_full_decode(sample(used=11000),required_mib=6144)=='cpu'
    assert ep.choose_full_decode(None,required_mib=6144)=='cpu'


def test_policy_is_explicit_and_does_not_promote_unqualified_defaults(monkeypatch):
    assert not ep.gpu_first_enabled()
    monkeypatch.setenv('STUDIO_EXECUTION_POLICY','gpu_first');assert ep.gpu_first_enabled()
    monkeypatch.setenv('STUDIO_EXECUTION_POLICY','typo')
    with pytest.raises(ValueError):ep.gpu_first_enabled()


@pytest.mark.parametrize('size',[0,8193,-1,True])
def test_arena_controls_cannot_expand_experiment_budget(size):
    with pytest.raises(ValueError):ep.cuda_arena_options(size)


def test_bounded_ort_options_and_same_model_reuse(monkeypatch,tmp_path):
    from studio_runtime import birefnet_cutout as bc
    model=tmp_path/'model.onnx';model.touch();calls=[]
    class Session:
        def get_providers(self):return ['CUDAExecutionProvider']
        def disable_fallback(self):self.no_fallback=True
    monkeypatch.setattr(bc,'_CACHED_SESSIONS',{})
    monkeypatch.setattr(bc,'_CPU_FALLBACK_SESSIONS',{})
    monkeypatch.setattr(bc,'_device_policy',lambda:'auto')
    monkeypatch.setattr(bc,'_register_nvidia_dlls',lambda:None)
    monkeypatch.setattr(bc.ort,'get_available_providers',lambda:['CUDAExecutionProvider','CPUExecutionProvider'])
    monkeypatch.setattr(bc.ort,'InferenceSession',lambda *a,**k:(calls.append(k) or Session()))
    monkeypatch.setattr(ep, "board_sample", sample)
    one=bc.get_cached_session(model,strict_gpu=True,cuda_arena_mib=8192)
    assert all(bc.get_cached_session(model,strict_gpu=True,cuda_arena_mib=8192) is one for _ in range(14))
    assert len(calls)==1 and one.no_fallback
    opts=calls[0]['providers'][0][1]
    assert opts['gpu_mem_limit']==str(8192*ep.MIB) and opts['cudnn_conv_use_max_workspace']=='0'
    assert bc.get_cached_session(model,strict_gpu=True,cuda_arena_mib=4096) is not one


def test_caller_retaining_session_blocks_incompatible_stage(monkeypatch):
    from studio_runtime import birefnet_cutout as bc
    class Session:pass
    sess=Session()
    monkeypatch.setenv('STUDIO_EXECUTION_POLICY','gpu_first')
    monkeypatch.setenv('STUDIO_CPU_ONLY','1')
    monkeypatch.setattr(bc,'_CACHED_SESSIONS',{'x':sess})
    monkeypatch.setattr(bc,'_CPU_FALLBACK_SESSIONS',{})
    monkeypatch.setattr(bc,'_GPU_SESSION_REFS',[('x',weakref.ref(sess),2500)])
    with pytest.raises(ep.MemoryReleaseError,match='caller'):bc.release_cached_session()
    del sess
    bc.release_cached_session()
    assert not bc._GPU_SESSION_REFS


def test_auto_cpu_audio_never_probes_cuda(monkeypatch):
    monkeypatch.setenv('STUDIO_CPU_ONLY','1')
    torch=SimpleNamespace(cuda=SimpleNamespace(is_available=lambda:pytest.fail('CPU-only probed CUDA')))
    assert ep.audio_device(torch)=='cpu'


def test_audio_older_cuda_profile_uses_cpu_unless_cuda_forced(monkeypatch):
    monkeypatch.delenv("STUDIO_CPU_ONLY", raising=False)
    monkeypatch.setenv("STUDIO_AUDIO_DEVICE", "auto")
    monkeypatch.setenv("STUDIO_EXECUTION_POLICY", "gpu_first")
    cuda = SimpleNamespace(is_available=lambda: True, get_device_capability=lambda i: (12, 0),
                           get_arch_list=lambda: ["sm_80", "sm_90"])
    torch = SimpleNamespace(version=SimpleNamespace(cuda="12.4"), cuda=cuda, device=str)
    assert ep.audio_device(torch) == "cpu"
    monkeypatch.setenv("STUDIO_AUDIO_DEVICE", "cuda")
    with pytest.raises(ep.MemoryReleaseError, match="sm_120"):
        ep.audio_device(torch)
    cuda.get_arch_list = lambda: ["sm_90", "sm_120"]
    monkeypatch.setattr(ep, "torch_sample", lambda *a: sample())
    assert ep.audio_device(torch) == "cuda"


def test_audio_candidate_hardware_policy(monkeypatch):
    monkeypatch.delenv('STUDIO_CPU_ONLY',raising=False)
    monkeypatch.setenv('STUDIO_EXECUTION_POLICY','gpu_first')
    torch=SimpleNamespace(cuda=SimpleNamespace(is_available=lambda:True),device=lambda s:s,
                          version=SimpleNamespace(cuda=None))
    monkeypatch.setattr(ep,'torch_sample',lambda *a:sample())
    assert ep.audio_device(torch)=='cuda'
    monkeypatch.setattr(ep,'torch_sample',lambda *a:sample(used=12000))
    assert ep.audio_device(torch)=='cpu'
    monkeypatch.setenv('STUDIO_AUDIO_DEVICE','cuda')
    with pytest.raises(ep.MemoryReleaseError):ep.audio_device(torch)


@pytest.mark.parametrize('name',['build_wan22_video_prompt','build_wan22_phase_low_prompt',
 'build_wan22_fun_control_prompt','build_wan22_fun_control_phase_low_prompt','build_wan_vace_prompt'])
def test_all_wan_conditioning_paths_route_through_candidate(monkeypatch,name):
    import inspect
    from scripts import studio
    monkeypatch.setenv('STUDIO_EXECUTION_POLICY','gpu_first')
    monkeypatch.delenv('STUDIO_WAN_DECODE_MODE',raising=False)
    values=dict(start_name='character.png',end_name='end.png',ref_image_name='character.png',
        control_frame_names=['pose.png'],prompt_text='walk',negative_text='flicker',seed=1,
        width=512,height=512,frames=21,steps=16,cfg=3.5,shift=8,no_lightning=True,
        prefix='cpu_contract',latent_input_name='high.latent',precomputed_pos_rel='p.pt',precomputed_neg_rel='n.pt')
    builder=getattr(studio,name)
    graph=builder(**{k:values[k] for k,p in inspect.signature(builder).parameters.items() if p.default is inspect.Parameter.empty})
    assert graph['8']['class_type']=='StudioSequentialVAEDecode'


def test_sequential_vae_blocks_tiled_retry_without_mutating_original():
    spec=importlib.util.spec_from_file_location('sequential_vae',Path(__file__).resolve().parents[1]/'custom_nodes/studio_batch_nodes/sequential_vae.py')
    node=importlib.util.module_from_spec(spec);spec.loader.exec_module(node)
    vae=SimpleNamespace(decode_tiled=lambda:'explicit tiled')
    guarded=node.guarded_full_vae(vae)
    with pytest.raises(RuntimeError,match='without substitution'):guarded.decode_tiled()
    assert vae.decode_tiled()=='explicit tiled'


@pytest.mark.parametrize('fail,used,expected',[(False,2500,'cuda:0'),(True,2500,'cuda:0'),(False,11000,'cpu')])
def test_sequential_decoder_unloads_before_and_after_without_retry(monkeypatch,fail,used,expected):
    spec=importlib.util.spec_from_file_location('sequential_test',Path(__file__).resolve().parents[1]/'custom_nodes/studio_batch_nodes/sequential_vae.py')
    node=importlib.util.module_from_spec(spec);spec.loader.exec_module(node)
    events=[]
    device=lambda name:SimpleNamespace(type=name.split(':')[0],name=name)
    gpu=device('cuda:0')
    torch=SimpleNamespace(device=device,cuda=SimpleNamespace(is_available=lambda:True,synchronize=lambda *a:events.append('sync')))
    mm=SimpleNamespace(get_torch_device=lambda:gpu,unload_all_models=lambda:events.append('unload'),
        soft_empty_cache=lambda **k:events.append('empty'),loaded_models=lambda:[])
    monkeypatch.setitem(sys.modules,'torch',torch)
    monkeypatch.setitem(sys.modules,'comfy',SimpleNamespace(model_management=mm))
    monkeypatch.setitem(sys.modules,'comfy.model_management',mm)
    monkeypatch.delenv('STUDIO_CPU_ONLY',raising=False)
    monkeypatch.setattr(ep,'wait_for_release',lambda *a,**k:(events.append('verified') or sample(used=used)))
    original_patcher=SimpleNamespace(clone=lambda:SimpleNamespace())
    vae=SimpleNamespace(vae_dtype='torch.float32',patcher=original_patcher,device='original',
        first_stage_model=SimpleNamespace(current_patcher=original_patcher),
        memory_used_decode=lambda *a:0,model_size=lambda:0)
    class Decoder:
        def decode(self,local,samples):
            events.append('decode')
            assert events[:4]==['unload','sync','empty','verified']
            assert local.device.name==expected and local.output_device.type=='cpu'
            with pytest.raises(RuntimeError):local.decode_tiled()
            if fail:raise MemoryError('decode OOM')
            return ('frames',)
    monkeypatch.setitem(sys.modules,'nodes',SimpleNamespace(VAEDecode=Decoder))
    if fail:
        with pytest.raises(MemoryError):node.StudioSequentialVAEDecode().decode(vae,{'samples':SimpleNamespace(shape=(1,16,6,64,64))})
    else:
        assert node.StudioSequentialVAEDecode().decode(vae,{'samples':SimpleNamespace(shape=(1,16,6,64,64))})==('frames',)
    assert events.count('decode')==1 and events.count('unload')==2 and events[-1]=='verified'
    assert vae.device=='original' and vae.first_stage_model.current_patcher is original_patcher


def test_audio_candidate_discards_weights_without_cpu_copy(monkeypatch,tmp_path):
    from studio_audio import server
    monkeypatch.setenv('STUDIO_EXECUTION_POLICY','gpu_first')
    monkeypatch.setenv('STUDIO_CPU_ONLY','1')
    monkeypatch.setitem(sys.modules,'torch',SimpleNamespace(cuda=SimpleNamespace(is_available=lambda:False)))
    monkeypatch.setattr(server,'_torch_cuda_stats',lambda:{'cuda_available':False})
    class Model:
        def to(self,*a):pytest.fail('Unloading must not allocate a CPU weight copy')
    model=Model();ref=weakref.ref(model)
    manager=server.AudioEngineManager(models_dir=tmp_path,allowed_out_roots=(tmp_path,))
    manager.active_model_obj=('test',model);manager.active_model_name='test';del model
    assert manager.unload_sync()['release_verified']
    assert ref() is None


@pytest.mark.asyncio
@pytest.mark.parametrize('verified',[True,False])
async def test_queue_requires_audio_release_receipt(monkeypatch,verified):
    from studio_ui import server
    monkeypatch.setenv('STUDIO_EXECUTION_POLICY','gpu_first')
    monkeypatch.delenv('STUDIO_CPU_ONLY',raising=False)
    class Response:
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        def raise_for_status(self):pass
        async def json(self):return {'release_verified':verified}
    state=SimpleNamespace(http=SimpleNamespace(post=lambda *a,**k:Response()))
    if verified:
        await server._unload_audio_service_best_effort(state)
    else:
        with pytest.raises(ep.MemoryReleaseError):await server._unload_audio_service_best_effort(state)


def test_inpaint_does_not_swallow_candidate_session_ownership_failure(monkeypatch):
    from studio_runtime import ai_inpaint
    monkeypatch.setenv('STUDIO_EXECUTION_POLICY','gpu_first')
    def fail():raise ep.MemoryReleaseError('retained owner')
    monkeypatch.setattr(ai_inpaint,'_birefnet_module',lambda:SimpleNamespace(release_cached_session=fail))
    with pytest.raises(ep.MemoryReleaseError):ai_inpaint._release_cached_birefnet()
