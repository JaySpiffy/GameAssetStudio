"""Edition-neutral CPU contracts; synthetic fixtures are not visual dogfood evidence."""
import json
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
import pytest
from studio_runtime import directional_character as dc, directional_character_exporters as de, asset_qa


@pytest.mark.parametrize('mode', ['2dir','4dir','8dir'])
def test_every_hero_facing_has_an_acyclic_mirror_map(mode):
    dirs=dc.DIRECTION_SETS[mode]
    for hero in dirs:
        generated, mirrors=dc.compute_unique_directions(dirs,hero_facing=hero)
        assert hero not in mirrors and hero not in generated
        assert not (set(mirrors) & set(mirrors.values()))
        assert set(generated) | set(mirrors) | {hero} == set(dirs)


def make_kit(tmp_path, **kwargs):
    return dc.create_directional_kit(tmp_path/'kits',tmp_path/'jobs',tmp_path/'chars',
        name='Synthetic test actor',kit_id='test',cell_size=128,generate_gpu=False,**kwargs)


@pytest.mark.parametrize('mode',['2dir','4dir','8dir'])
def test_procedural_and_mirrored_clips_never_claim_articulation(tmp_path,mode):
    kit=make_kit(tmp_path,direction_mode=mode,actions=['idle','walk'],anim_mode='gpu_wan')
    qa=kit['qa_summary']
    assert 'procedural_motion_not_articulated' in qa['flags']
    assert len(qa['procedural_clips'])==2*len(dc.DIRECTION_SETS[mode])
    assert qa['articulation_verified'] is False and qa['technical_grade']!='pass'
    assert all('animation_qa' in item for item in qa['clip_metrics'].values())
    for clip in kit['clips']:
        meta=json.loads((tmp_path/'kits/test'/clip['anim_json_file']).read_text())
        assert meta['motionSource']=='procedural_whole_sprite'


def test_equipment_disables_automatic_mirroring_and_forced_mirror_is_flagged(tmp_path):
    kit=make_kit(tmp_path,description='shield held in left hand, sword in right hand',actions=['idle'])
    assert kit['asymmetric_equipment_detected'] and not kit['auto_mirror']
    kit['auto_mirror']=True
    qa=dc.run_directional_character_qa(tmp_path/'kits/test',kit)['qa_summary']
    assert 'asymmetric_equipment_mirrored' in qa['flags']


def test_directional_qa_propagates_shared_rigid_motion_warning(tmp_path):
    kit=make_kit(tmp_path,direction_mode='2dir',actions=['walk'])
    kit['anim_mode']='gpu_wan'
    base=Image.new('RGBA',(128,128));d=ImageDraw.Draw(base)
    d.rectangle((40,22,85,72),fill='green')
    d.line((48,70,35,113),fill='white',width=5);d.line((75,70,91,113),fill='white',width=5)
    for clip in kit['clips']:
        path=tmp_path/'kits/test'/clip['anim_json_file'];meta=json.loads(path.read_text())
        meta.pop('motionSource',None);path.write_text(json.dumps(meta))
        sheet=Image.new('RGBA',(512,256))
        for index,frame in enumerate(meta['frames']):
            sheet.paste(base,(frame['x']+(index%3)*2,frame['y']))
        sheet.save(tmp_path/'kits/test'/clip['sheet_file'])
        clip.pop('motion_source',None);clip['source_kind']='wan2.2_14b_i2v'
    qa=dc.run_directional_character_qa(tmp_path/'kits/test',kit)['qa_summary']
    assert 'rigid_sprite_motion' in qa['flags']
    assert qa['technical_grade']!='pass'


def test_dense_body_registration_ignores_thin_equipment_extent():
    images={}
    for direction,tip in [('e',94),('w',26)]:
        im=Image.new('RGBA',(128,128));d=ImageDraw.Draw(im)
        d.rectangle((48,20,79,110),fill=(20,180,40,255))
        d.line((64,55,tip,55),fill=(240,30,20,255),width=3)
        images[direction]=im
    normalized,metadata=dc.normalize_direction_set(images,128,pixel_crisp=True)
    centers=[];feet=[]
    for im in normalized.values():
        a=np.asarray(im);ys,xs=np.where((a[:,:,1]>100)&(a[:,:,0]<100)&(a[:,:,3]>128))
        centers.append((xs.min()+xs.max())/2);feet.append(ys.max())
    assert max(centers)-min(centers)<=1.5
    assert max(feet)-min(feet)<=1
    assert metadata['foot_y']==118


def test_invalid_animation_mode_fails_before_any_generation(tmp_path,monkeypatch):
    from scripts import generate_directional_character as gen
    kit=make_kit(tmp_path,actions=['idle'])
    monkeypatch.setattr(gen,'DIR_ROOT',tmp_path/'kits')
    monkeypatch.setattr(gen,'_run_studio_batch',lambda _:pytest.fail('must not generate'))
    with pytest.raises(ValueError,match='no procedural fallback'):
        gen.run_generation(kit['id'],anim_mode='typo')


def test_regeneration_api_rejects_bad_mode_without_queueing(monkeypatch):
    import asyncio
    from aiohttp.test_utils import TestClient,TestServer
    from studio_ui import server as ui
    monkeypatch.setattr(dc,'get_directional_kit',lambda *a:{'directions_list':['e','w'],'anim_mode':'gpu_wan'})
    async def scenario():
        state=ui.StudioState()
        async def forbidden(**kwargs):pytest.fail('invalid mode must not enqueue')
        monkeypatch.setattr(state,'enqueue_batch_job',forbidden)
        app=ui.build_app(state);app.on_startup.clear();app.on_cleanup.clear()
        async with TestClient(TestServer(app)) as client:
            response=await client.post('/api/directional_characters/test/regenerate_direction',
                json={'direction':'e','anim_mode':'typo'})
            assert response.status==400
            assert 'no procedural fallback' in await response.text()
    asyncio.run(scenario())


@pytest.mark.parametrize("description,body", [("human ranger","humanoid"), ("six-legged alien","multi_legged"),
                                               ("swimming fish","swimming"), ("gelatinous blob","amorphous")])
def test_directional_wan_uses_serial_cutout_and_one_ground_pivot(tmp_path,monkeypatch,description,body):
    from scripts import generate_directional_character as gen
    kit=make_kit(tmp_path,direction_mode='8dir',actions=['idle','walk'],auto_mirror=False,description=description)
    monkeypatch.setattr(gen,'DIR_ROOT',tmp_path/'kits');monkeypatch.setattr(gen,'JOBS_ROOT',tmp_path/'jobs')
    monkeypatch.setattr(gen.studio_cli,'free_comfy_memory',lambda *a,**k:None)
    monkeypatch.setenv('STUDIO_BIREFNET_DEVICE','cpu')
    class Captured(Exception):pass
    def capture(args):
        import os
        assert '--no-async-cutout' in args
        assert os.environ['STUDIO_BIREFNET_DEVICE']=='cpu'
        manifest=json.loads(Path(args[0]).read_text())
        assert len(manifest['animations'])==16
        assert {item['fixedFootY'] for item in manifest['animations']}=={118}
        assert all(item['canonicalScale'] and item['referenceFrame'] for item in manifest['animations'])
        assert all(not item['pingpong'] for item in manifest['animations'] if item['action']=='walk')
        for item in manifest['animations']:
            assert item['anchorWalkLoop'] == (item['action'] == 'walk' and body == 'humanoid')
            assert item['motionControl'] == ('auto' if body in ('humanoid','quadruped','multi_legged') else 'none')
            assert item['bodyType'] == body
        raise Captured()
    monkeypatch.setattr(gen,'_run_studio_batch',capture)
    with pytest.raises(Captured):gen.run_generation(kit['id'],anim_mode='gpu_wan',stage_only='b')


def test_export_retains_procedural_warnings_and_labels_static_idle(tmp_path):
    kit=make_kit(tmp_path,direction_mode='2dir',actions=['walk'])
    result=de.export_directional_character_pack(tmp_path/'kits',tmp_path/'packs',kit['id'])
    assert 'procedural_motion_not_articulated' in result['warnings']
    assert set(result['static_idle_fallbacks'])=={'idle_e','idle_w'}
    pack=tmp_path/'packs'/result['pack_id']
    manifest=json.loads((pack/'directional_manifest.json').read_text())
    assert all(x=='procedural_whole_sprite' for x in manifest['animation_provenance'].values())
    assert (pack/'ANIMATION_REVIEW.md').is_file()


@pytest.mark.parametrize('contract',['subtle_idle','rigid_mechanical','intentional_effect'])
def test_explicit_non_locomotion_contract_is_respected_by_shared_qa(tmp_path,contract):
    im=Image.new('RGBA',(256,64));d=ImageDraw.Draw(im)
    for i in range(4):d.rectangle((i*64+20,15,i*64+43,50),fill='green')
    path=tmp_path/'walk_sheet.png';im.save(path)
    qa=asset_qa.analyze_animation_qa(path,{'name':'walk','motionContract':contract,
        'frames':[{'x':i*64,'y':0,'w':64,'h':64} for i in range(4)]})
    assert 'rigid_sprite_motion' not in qa['qa_flags']
    assert qa['qa_metrics']['articulation_review']['status']=='not_assessed'


def test_idle_material_change_requires_review_but_an_effect_can_declare_intent(tmp_path):
    sheet=Image.new('RGBA',(256,64))
    for i,color in enumerate([(35,160,110),(35,160,110),(70,85,140),(70,85,140)]):
        im=Image.new('RGBA',(64,64));d=ImageDraw.Draw(im)
        d.rectangle((14,12,49,53),fill=(*color,255))
        for x in range(16,49,4):d.line((x,14,x+(i%2),50),fill=(220,180,20,255),width=1)
        sheet.paste(im,(i*64,0))
    path=tmp_path/'idle_sheet.png';sheet.save(path)
    meta={'name':'idle','frames':[{'x':i*64,'y':0,'w':64,'h':64} for i in range(4)]}
    qa=asset_qa.analyze_animation_qa(path,meta)
    assert 'idle_appearance_review' in qa['qa_flags']
    fx=asset_qa.analyze_animation_qa(path,{**meta,'motionContract':'intentional_effect'})
    assert 'idle_appearance_review' not in fx['qa_flags']


def test_atomic_asset_save_uses_short_sibling_and_preserves_previous_file_on_failure(tmp_path,monkeypatch):
    from studio_runtime import resource_locks as locks
    target=tmp_path/('authored_character_animation_'*3+'.png')
    target.write_bytes(b'previous asset')
    temp=locks.unique_tmp_path(target,'.tmp.png')
    assert temp.parent==target.parent and len(temp.name)<50
    assert temp!=locks.unique_tmp_path(target,'.tmp.png')
    class BrokenImage:
        def save(self,path,*args,**kwargs):
            Path(path).write_bytes(b'partial')
            raise OSError('simulated write failure')
    with pytest.raises(OSError,match='simulated'):
        locks.atomic_save_png(BrokenImage(),target)
    assert target.read_bytes()==b'previous asset'
    assert list(tmp_path.iterdir())==[target]
