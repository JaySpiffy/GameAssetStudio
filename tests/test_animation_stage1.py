"""CPU-only stage one contracts. No live server or model files needed."""
import asyncio
import inspect
import json
from pathlib import Path

import pytest
from PIL import Image

from scripts import studio
from studio_runtime import animation_repair as repair, sprite_keys as keys, model_ledger
from studio_ui import server
from studio_mcp import server as mcp


def anchor():
    im = Image.new("RGBA",(128,128))
    im.paste("orange",(15,33,100,108))
    return im


@pytest.mark.parametrize("action",["walk","run","idle","jump","land","attack","tap","ram","hurt"])
@pytest.mark.parametrize("count",[4,6])
def test_beats(action,count):
    assert len(set(keys.beats(action,count))) == count


@pytest.mark.parametrize("walker",[False,True])
def test_guidance_matches_anchor_and_closes(tmp_path,walker):
    im = keys.fit(anchor(),(480,480))
    seq = keys.control_sequence(im,"attack",tmp_path,13,walker,"e",True)
    assert Image.open(seq[0]).getbbox()==im.getchannel("A").point(lambda x:255 if x>=128 else 0).getbbox()
    assert seq[0].read_bytes()==seq[-1].read_bytes()!=seq[8].read_bytes()
    walk = keys.control_sequence(im,"walk",tmp_path,13,walker,"w",True)
    assert len(set(p.read_bytes() for p in walk))>=5


@pytest.mark.parametrize("body",["humanoid","quadruped","multi_legged"])
def test_same_end_pose_keeps_control(tmp_path,monkeypatch,body):
    monkeypatch.setattr(studio,"_has_studio_sage_patch_node",lambda u:False)
    monkeypatch.setattr(studio,"_discover_wan_control_model",lambda u:dict(backend="fun_control",high_model="hi",low_model="lo"))
    monkeypatch.setattr(studio,"_has_studio_batch_nodes",lambda u:False)
    monkeypatch.setattr(studio,"release_persistent_birefnet_session",lambda:None)
    monkeypatch.setattr(studio,"free_comfy_memory",lambda *a,**kw:None)
    controls = []
    def upload(url,path,name):
        controls.append(path.read_bytes())
        return name
    monkeypatch.setattr(studio,"upload_image",upload)
    def submit(url,data,timeout):
        assert data["prompt"]["67"]["class_type"]=="Wan22FunControlToVideo"
        assert len(controls)==9 and controls[0]==controls[-1]!=controls[5]
        raise StopIteration
    monkeypatch.setattr(studio,"http_json",submit)
    with pytest.raises(StopIteration):
        studio.run_wan_motion_controlled_clip("invalid","a","attack","one sprite","",1,
            128,128,9,20,3.5,8,True,"test",body_type=body,anchor_rgba=anchor(),end_uploaded="a")


def test_lossless_repair_and_timing(tmp_path):
    cells=[anchor() for _ in range(6)]
    for i,im in enumerate(cells):
        im.putpixel((0,0),(i,64,128,0))
    frames=[dict(index=i,duration_ms=70+i,event="tap" if i==2 else "") for i in range(6)]
    meta=dict(name="move",columns=3,cellWidth=128,cellHeight=128,fps=10,loop=True,frames=frames,
              spriteSheet="move_sheet.png",framesBoard="board.png",previewGif="out.gif")
    result,proof=repair.splice(meta,cells,1,2,[Image.new("RGBA",(128,128),"red")]*2)
    keys.write_clip(tmp_path,meta,result)
    doc,images=repair.unpack(tmp_path,"move")
    assert proof["changed"]==[1,2]
    assert [repair.digest(im) for im in images]==proof["after"]
    assert doc["loop"] and doc["frames"][2]["event"]=="tap"
    assert [x["duration_ms"] for x in doc["frames"]]==list(range(70,76))
    assert repair.selection(6,0,2,True,False)==(5,3)
    with pytest.raises(ValueError):repair.selection(6,0,2,False,False)
    with pytest.raises(ValueError):repair.selection(6,3,5,True,True)
    with pytest.raises(ValueError):repair.selection(6,-1,1,True,False)


def test_pose_mode_and_mcp(tmp_path,monkeypatch):
    monkeypatch.setattr(server,"JOBS_ROOT",tmp_path)
    (tmp_path/"job").mkdir()
    anchor().save(tmp_path/"job/hero.png")
    app=server.build_app(object())
    handlers={r.resource.canonical:r.handler for r in app.router.routes()}
    assert "/api/run/animate/repair" in handlers
    build=inspect.getclosurevars(handlers["/api/run/animate"]).nonlocals["_build_single_animate_payload"]
    monkeypatch.setattr(mcp,"_http_json",lambda url,method,body:(url,body))
    url,body=mcp._handle_tool_call("animate_sprite",dict(animation_mode="keyframe_sprites",key_action="ram",
        source_job_id="job",source_file="hero.png",body_type="multi_legged"))
    item=asyncio.run(build(body,tmp_path))[0]
    assert item["action"]=="ram" and item["animMode"]=="keyframe_sprites" and item["targetFrames"]==4
    url,body=mcp._handle_tool_call("animate_sprite",dict(operation="span",source_job_id="job",
        source_file="clip_sheet.png",start_frame=2,end_frame=4))
    assert url.endswith("/repair") and body["animation"]=="clip" and body["end_frame"]==4


def test_snapshot_confines_projects_and_timeline(tmp_path):
    src=tmp_path/"one"
    src.mkdir()
    (src/"manifest.json").write_text(json.dumps(dict(projectId="a",animations=[])))
    (src/"hero_animation.json").write_text(json.dumps(dict(frames=[{}]*4,cellWidth=128,cellHeight=128,fps=12)))
    (src/"hero_timeline.json").write_bytes(b"{}")
    body=dict(animation="hero",operation="span",start_frame=1,end_frame=2)
    with pytest.raises(ValueError):repair.snapshot(src,tmp_path,body,"other")
    with pytest.raises(ValueError):repair.snapshot(src,tmp_path,dict(body,animation="../hero"),"a")
    item=repair.snapshot(src,tmp_path,body,"a")
    assert (tmp_path/"source/hero_timeline.json").read_bytes()==b"{}"
    assert item["repair"]["parent"]=="one"


def test_model_patch_slot(tmp_path):
    graph={"a":dict(class_type="ModelPatchLoader",inputs={"name":"qwen_image_depth_diffsynth_controlnet.safetensors"})}
    with model_ledger.collecting():
        model_ledger.capture({"prompt":[0,"id",graph],"outputs":{"a":{}}},"id")
        assert model_ledger.report(tmp_path)["models"][0]["loader_input"]=="model_patch_name"


def test_legacy_walker_inference_and_explicit_beats():
    assert studio._control_body("auto", "mechanical walker") == "multi_legged"
    assert studio._control_body("auto", "quadruped") == "quadruped"
    assert studio._control_body("auto", "six-legged beetle") == "auto"
    assert studio._control_body("humanoid", "mechanical walker") == "humanoid"
    for beat in ("ram", "tap", "land"):
        assert studio._infer_motion_control_action("clip", beat) == ("land" if beat=="land" else "attack")


def test_braced_walker_keeps_rigid_overhang_and_torso_relief(tmp_path):
    im=Image.new("RGBA",(180,144))
    im.paste("navy",(25,28,118,94))
    im.paste("gold",(66,28,76,94))
    for x in (32,96):
        im.paste("brown",(x,88,x+14,128))
    im.paste("orange",(115,92,154,103))
    im.paste("orange",(141,101,154,115))
    files=keys.control_sequence(im,"ram",tmp_path,13,True,"e",True)
    initial=Image.open(files[0])
    hit=Image.open(files[8])
    assert initial.getbbox()==im.getbbox() and hit.getbbox()[3]==128
    assert hit.getbbox()[2]>im.getbbox()[2]
    assert initial.getpixel((70,60))[0]>initial.getpixel((58,60))[0]
    assert initial.tobytes()==Image.open(files[-1]).tobytes()


@pytest.mark.parametrize("wide",[True,False])
def test_repair_matches_neighbour_scale_and_stage(wide):
    def pose(x,b,size):
        im=Image.new("RGBA",(512,512))
        w,h=(size, size//2) if wide else (size//2,size)
        im.paste("orange",(x-w//2,b-h,x+w//2,b))
        return im
    fixed=repair.register_span(pose(220,470,400),pose(240,500,280),pose(280,502,320),.5)
    l,t,r,b=fixed.getchannel("A").point(lambda n:255 if n>=128 else 0).getbbox()
    assert (b,(l+r)//2,max(r-l,b-t))==(501,260,300)
    with pytest.raises(ValueError,match="Empty"):
        repair.register_span(Image.new("RGBA",(512,512)),fixed,fixed,.5)


def test_grounded_action_absorbs_only_small_contact_jitter(tmp_path):
    from studio_runtime.export_formats import godot_grounded_clip
    sheet=Image.new("RGBA",(1024,512))
    sheet.paste("red",(120,200,260,499))
    sheet.paste("blue",(720,200,820,505))
    path=tmp_path/"clip.png"
    sheet.save(path)
    m=dict(name="strike",action="attack",canonicalFootY=500,cellWidth=512,cellHeight=512,
           frames=[dict(x=512*i,y=0,w=512,h=512) for i in range(2)])
    fitted,_=godot_grounded_clip(path,m)
    margin=fitted["frames"][0]["godotMargin"]
    assert margin[1]-margin[3]/2==6
    for action in ("land","jump","run"):
        assert godot_grounded_clip(path,dict(m,action=action))[0]==m|{"action":action}
    assert godot_grounded_clip(path,dict(m,pivotY=.6))[1] is None
    sheet.paste((0,0,0,0),(0,460,512,512))
    sheet.save(path)
    assert godot_grounded_clip(path,m)[0]==m
