import numpy as np
from PIL import Image, ImageDraw
import pytest
from studio_runtime import asset_qa, birefnet_cutout as bc
from studio_runtime.animation_motion_review import review_articulation


def beetle(phase=0):
    im=Image.new('RGBA',(160,128));d=ImageDraw.Draw(im)
    d.ellipse((35,25,120,75),fill=(60,150,140,255));d.ellipse((110,42,140,76),fill=(90,70,30,255))
    for side in (-1,1):
        for i in range(3):
            x=50+i*25;dx=(phase if (i%2==0)==(side==1) else -phase)
            d.line((x,65,x+side*12,85,x+side*20+dx,112-abs(dx)//2),fill=(100,70,35,255),width=4)
    return im


@pytest.mark.parametrize('kind',['translation','rotation','scale','flicker'])
def test_rigid_motion_and_flicker_do_not_pass_as_articulation(kind):
    import cv2
    base=beetle();frames=[]
    for step in (0,1,2,1):
        if kind=='translation':matrix=np.float32([[1,0,step*4],[0,1,0]])
        elif kind=='rotation':matrix=cv2.getRotationMatrix2D((80,65),step*3,1)
        else:matrix=cv2.getRotationMatrix2D((80,65),0,1+step*.03)
        a=cv2.warpAffine(np.asarray(base),matrix,(160,128))
        if kind=='flicker':
            a=np.asarray(base).copy();a[:,:,:3]=np.clip(a[:,:,:3].astype(float)*(1+step*.1),0,255).astype('uint8')
        frames.append(Image.fromarray(a))
    result=review_articulation(frames,required=True)
    assert 'rigid_sprite_motion' in result['flags'],result


def test_leg_changes_are_evidence_for_review_not_automatic_gait_approval():
    result=review_articulation([beetle(p) for p in (0,12,-12,0)],required=True)
    assert result['status']=='nonrigid_change_requires_review'
    assert result['human_review_required'] is True


def test_one_frame_walk_cannot_pass(tmp_path):
    path=tmp_path/'walk_sheet.png';beetle().save(path)
    result=asset_qa.analyze_animation_qa(path,{'name':'walk','frames':[{'x':0,'y':0,'w':160,'h':128}]})
    assert result['qa_grade']=='fail'
    assert 'insufficient_animation_frames' in result['qa_flags']


def test_cpu_cutout_selects_no_gpu_provider_or_cuda_registration(tmp_path,monkeypatch):
    model=tmp_path/'model.onnx';model.write_bytes(b'test')
    monkeypatch.setenv('STUDIO_BIREFNET_DEVICE','cpu');monkeypatch.delenv('STUDIO_CPU_ONLY',raising=False)
    monkeypatch.setattr(bc,'_register_nvidia_dlls',lambda:pytest.fail('must not initialize CUDA'))
    monkeypatch.setattr(bc.ort,'get_available_providers',lambda:['CUDAExecutionProvider','CPUExecutionProvider'])
    seen=[]
    class Session:
        def get_providers(self):return ['CPUExecutionProvider']
    def create(*args,**kwargs):seen.append(kwargs['providers']);return Session()
    monkeypatch.setattr(bc.ort,'InferenceSession',create)
    bc.create_session(model)
    assert seen==[['CPUExecutionProvider']]


def test_device_switch_never_reuses_cached_gpu_session(tmp_path,monkeypatch):
    monkeypatch.delenv('STUDIO_CPU_ONLY',raising=False);monkeypatch.setenv('STUDIO_BIREFNET_DEVICE','auto')
    monkeypatch.setattr(bc,'_CACHED_SESSIONS',{})
    monkeypatch.setattr(bc,'create_session',lambda _:object())
    model=tmp_path/'model.onnx';first=bc.get_cached_session(model)
    monkeypatch.setenv('STUDIO_BIREFNET_DEVICE','cpu');second=bc.get_cached_session(model)
    assert second is not first and bc.get_cached_session(model) is second
    assert len(bc._CACHED_SESSIONS)==1
    bc.release_cached_session(model);assert not bc._CACHED_SESSIONS


def test_cpu_thread_control_is_explicit_and_invalidates_session_cache(tmp_path, monkeypatch):
    monkeypatch.setenv('STUDIO_BIREFNET_DEVICE', 'cpu')
    monkeypatch.setattr(bc, '_CACHED_SESSIONS', {})
    seen = []
    monkeypatch.setattr(bc.ort, 'get_available_providers', lambda: ['CPUExecutionProvider'])
    class Session:
        def get_providers(self): return ['CPUExecutionProvider']
    def create(*args, **kwargs):
        seen.append(kwargs.get('sess_options'))
        return Session()
    monkeypatch.setattr(bc.ort, 'InferenceSession', create)
    model = tmp_path / 'test.onnx'; model.write_bytes(b'not loaded')
    monkeypatch.setenv('STUDIO_CUTOUT_CPU_THREADS', '2')
    first = bc.get_cached_session(model)
    monkeypatch.setenv('STUDIO_CUTOUT_CPU_THREADS', '4')
    second = bc.get_cached_session(model)
    assert first is not second
    assert [s.intra_op_num_threads for s in seen] == [2, 4]
    assert all(s.inter_op_num_threads == 1 for s in seen)
    monkeypatch.setenv('STUDIO_CUTOUT_CPU_THREADS', '-1')
    with pytest.raises(ValueError, match='STUDIO_CUTOUT_CPU_THREADS'):
        bc.get_cached_session(model)

def test_incomplete_sheet_fails_instead_of_certifying_or_crashing(tmp_path):
    sheet=tmp_path/'broken.png';sheet.write_bytes(b'not a completed PNG')
    qa=asset_qa.analyze_animation_qa(sheet,{'frames':[{}]})
    assert qa['qa_grade']=='fail' and qa['qa_flags']==['unreadable_animation_sheet']

@pytest.mark.parametrize('metadata',[{'name':'idle','motionContract':'grounded_character'}, {'name':'subtle_idle'}, {'name':'trunk_sway'}, {'name':'run','motionContract':'rigid_mechanical'}, {'name':'walk_trail','motionContract':'intentional_effect'}, {'name':'walk','motionContract':'subtle_idle'}])
def test_motion_policy_respects_idle_rigid_assets_effects_and_word_boundaries(metadata):
    from studio_runtime.animation_motion_review import motion_review_policy
    assert motion_review_policy(metadata)['required'] is False

@pytest.mark.parametrize('name',['walk','beetle_walk_cycle','walking','crawler_run','crawl','running'])
def test_character_locomotion_still_requires_articulation(name):
    from studio_runtime.animation_motion_review import motion_review_policy
    assert motion_review_policy({'name':name})['required'] is True
