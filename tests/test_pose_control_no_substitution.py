"""No model load or inference: explicit control requirements must survive routing."""
import pytest
from scripts import studio
from studio_runtime import pose_control


def call(monkeypatch, *, backend=None, prompt='armored humanoid knight', **kwargs):
    monkeypatch.setattr(studio,'_has_studio_sage_patch_node',lambda *a:False)
    monkeypatch.setattr(studio,'_discover_wan_control_model',lambda *a:{'backend':backend})
    return studio.run_wan_motion_controlled_clip('http://isolated','start.png','walk',prompt,
        '',1,512,512,21,16,3.5,8,True,'cpu_contract',**kwargs)


@pytest.mark.parametrize('requested',['fun_control','vace'])
def test_explicit_missing_backend_never_runs_unguided(monkeypatch,requested):
    monkeypatch.setattr(studio,'run_wan22_two_phase_clip',lambda *a,**k:pytest.fail('Unguided substitution'))
    with pytest.raises(RuntimeError,match='unavailable'):
        call(monkeypatch,motion_control=requested)


@pytest.mark.parametrize('kwargs',[{'custom_pose_keyframes':[{'joints':{}}]}, {'motion_control':'fun_control'}])
def test_insect_pose_request_rejected_before_backend_probe(monkeypatch,kwargs):
    monkeypatch.setattr(studio,'_has_studio_sage_patch_node',lambda *a:pytest.fail('Unnecessary backend probe'))
    with pytest.raises(ValueError,match='COCO-18'):
        studio.run_wan_motion_controlled_clip('http://isolated','insect.png','walk',
            'six-legged beetle','',1,512,512,21,16,3.5,8,True,'cpu_contract',**kwargs)


def test_end_image_preserved_in_auto_mode(monkeypatch):
    received=[]
    monkeypatch.setattr(studio,'run_wan22_two_phase_clip',lambda *a,**k:(received.append((a,k)) or ([],0.0)))
    call(monkeypatch,backend='fun_control',end_uploaded='approved-end.png')
    args,kw=received[0]
    assert 'approved-end.png' in args or 'approved-end.png' in kw.values()


def test_explicit_pose_and_end_image_conflict_is_visible(monkeypatch):
    with pytest.raises(ValueError,match='end image'):
        call(monkeypatch,backend='fun_control',motion_control='fun_control',end_uploaded='end.png')


def test_custom_pose_missing_backend_fails_clearly(monkeypatch):
    with pytest.raises(RuntimeError,match='Custom pose keyframes'):
        call(monkeypatch,custom_pose_keyframes=[{'joints':{'head':[.5,.2]}}])


def test_unknown_pose_action_does_not_create_idle(tmp_path):
    out=tmp_path/'unsupported'
    with pytest.raises(ValueError,match='Idle was not substituted'):
        pose_control.render_action_pose_sequence('swimming',out,frame_count=5)
    assert not out.exists()


@pytest.mark.parametrize('action',['idle','idle_stance','breathing','walk','run','jump','attack','hurt','ko'])
def test_existing_supported_guides_remain_available(tmp_path,action):
    paths=pose_control.render_action_pose_sequence(action,tmp_path/action,frame_count=5,width=64,height=64)
    assert len(paths)==5 and all(p.is_file() for p in paths)
