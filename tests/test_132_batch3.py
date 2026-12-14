"""Character identity, strike isolation and workspace contracts."""
import json
from PIL import Image, ImageDraw, ImageOps
import numpy as np
from studio_runtime import directional_character as dc, visual_review as vr, sprite_keys as sk


def hero():
    im = Image.new("RGBA",(128,128))
    p = ImageDraw.Draw(im)
    p.rectangle((32,12,96,111),fill="teal")
    p.rectangle((32,12,96,39),fill="ivory")
    p.rectangle((14,32,31,51),fill="red")
    p.rectangle((97,32,110,60),fill="blue")
    return im


def test_planar_compass():
    views = dc.planar_views(hero(), "n", dc.COMPASS, 128)
    for d, im in views.items():
        assert im.size == (128,128)
        if d in dc.COMPASS[::2]:
            restored = dc.overhead_view(im,d,"n")
            assert restored.getchannel("A").tobytes() == views["n"].getchannel("A").tobytes()
            assert restored.getpixel((24,40))[0] > 200 and restored.getpixel((104,40))[2] > 200
        assert abs(np.asarray(im)[:,:,3].sum()/np.asarray(hero())[:,:,3].sum()-1)<.01
    assert dc.overhead_view(views["s"],"s","n").tobytes() != views["n"].tobytes()
    assert not vr.turnaround(views,overhead=True,hero="n")["flags"]


def test_lateral_headwear():
    a = hero()
    w = ImageOps.mirror(a)
    assert not vr.lost_head_identity(a,w)
    ImageDraw.Draw(w).rectangle((31,12,95,39), fill="#94512b")
    assert vr.turnaround({"e":a,"w":w},hero="e")["flags"]["w"] == ["head_identity_drift"]


def test_strike_terminal_mass():
    a=hero()
    ImageDraw.Draw(a).rectangle((97,32,110,60),fill=(0,0,0,0))
    f=a.copy()
    ImageDraw.Draw(f).rectangle((85,49,126,56),fill="red")
    assert not vr.strike_extension(a,f)
    ImageDraw.Draw(f).ellipse((111,39,127,67),fill="grey")
    assert vr.strike_extension(a,f)
    assert vr.strike_extension(ImageOps.mirror(a),ImageOps.mirror(f))
    assert "target disc" in sk.STRIKE_NEGATIVE

def test_hub_follows_only_same_character_repair_lineage(tmp_path):
    from studio_runtime.character_hub import collect
    project = dict(id="demo",linked_jobs=["repair","walk","unrelated","base","foreign"],
                   linked_characters=["id1"],linked_directional_kits=[])
    manifests = {"base":{}, "walk":{"animations":[{"name":"walk","start":"/jobs/base/a.png"}]},
                 "repair":{"animations":[{"name":"walk","repair":{"parent":"walk"}}]},
                 "unrelated":{"animations":[{"name":"walk","start":"/jobs/base/b.png"}]},
                 "foreign":{"characterId":"id1","projectId":"other"}}
    for jid, row in manifests.items():
        (tmp_path/jid).mkdir()
        (tmp_path/jid/"manifest.json").write_text(json.dumps({"projectId":"demo",**row}))
    def scan(jid):
        return {"assets":[dict(id="asset",file="a.png",kind="still" if jid=="base" else "animation",name="walk",status="ready")]}
    def identity(cid):
        return dict(hero_job_id="base",hero_file="a.png",character_id=cid)
    hub = collect(project, "id1",tmp_path,tmp_path,identity,scan)
    assert {clip["job"] for clip in hub["clips"]}=={"walk","repair"}
    assert hub["anchor"]["job"]=="base"
    assert not hub["anchor"]["verified"]
    import pytest
    with pytest.raises(ValueError):
        collect(project, "missing",tmp_path,tmp_path,identity,scan)

def test_mcp_empty_actions_and_symmetric(monkeypatch):
    from studio_mcp import server
    monkeypatch.setattr(server,"_http_json",lambda url,method,body:body)
    payload=server._handle_tool_call("generate_directional_character",
            dict(name="Keeper",actions=[],camera_angle="overhead",symmetric=True,project_id="project"))
    assert payload["actions"]==[] and payload["symmetric"] and payload["camera_angle"]=="overhead"


def test_strike_prompts_sheet_and_cell(tmp_path,monkeypatch):
    hero().save(tmp_path/"hero.png")
    texts=[]
    def capture(worker,url,folder,refs,guide,text,*args,**kwargs):
        texts.append(text)
        return guide
    monkeypatch.setattr(sk,"edit",capture)
    item=dict(name="hero",action="attack",targetFrames=4,seed=10,bodyType="humanoid",facing="e")
    for indices in (None,[2]):
        list(sk.render(None,"",item,tmp_path/"hero.png",tmp_path,indices=indices))
    assert len(texts)==2 and all("strict 90-degree side profile facing right, punching into empty open air" in text for text in texts)

def test_wrong_way_strike_is_flagged_not_reflected():
    f = Image.new("RGBA",(128,128))
    ImageDraw.Draw(f).rectangle((60,12,92,111),fill="green")
    ImageDraw.Draw(f).rectangle((10,38,74,50),fill="red")
    assert vr.reversed_strike(f,"e")
    assert not vr.reversed_strike(f,"w")
    assert not vr.reversed_strike(f,"n")
    assert not vr.reversed_strike(hero(),"e")


def test_overhead_guides_do_not_invent_standing_body(tmp_path,monkeypatch):
    hero().save(tmp_path/"hero.png")
    monkeypatch.setattr(sk,"depth",lambda *a,**kw: (_ for _ in ()).throw(AssertionError()))
    monkeypatch.setattr(sk,"edit",lambda worker,url,folder,refs,guide,text,*a,**kw: guide)
    item=dict(name="keeper",action="walk",targetFrames=4,seed=10,bodyType="humanoid",facing="s",overhead=True)
    assert len(list(sk.render(None,"",item,tmp_path/"hero.png",tmp_path)))==4

def test_direction_methods_and_prior_helmet(tmp_path,monkeypatch):
    from scripts import generate_directional_character as gen
    from pathlib import Path
    jobs,kits=tmp_path/"jobs",tmp_path/"kits"
    (jobs/"seed").mkdir(parents=True)
    hero().save(jobs/"seed/a.png")
    monkeypatch.setattr(gen,"JOBS_ROOT",jobs)
    monkeypatch.setattr(gen,"DIR_ROOT",kits)
    monkeypatch.setattr(gen.studio_cli,"free_comfy_memory",lambda *a,**k:None)
    def create(name,**kwargs):
        return dc.create_directional_kit(kits,jobs,tmp_path/"chars",name=name,kit_id=name,
            actions=[],cell_size=128,source_job_id="seed",source_file="a.png",generate_gpu=True,**kwargs)
    def forbidden(*args):
        raise AssertionError("Unexpected diffusion")
    monkeypatch.setattr(gen,"_run_studio_batch",forbidden)
    create("bird",hero_facing="n",direction_mode="8dir",camera_lock="overhead")
    bird=gen.run_generation("bird",stage_only="a",job_id="rotate")
    assert {d["source_kind"] for d in bird["directions"]}=={"planar_overhead_relight"}
    assert len(json.loads((jobs/"rotate/view_operation.json").read_text())["directions"])==8
    create("twin",hero_facing="e",direction_mode="2dir",symmetric=True)
    gen.run_generation("twin",stage_only="a",job_id="reflect")
    folder=kits/"twin/assets/directions"
    assert Image.open(folder/"dir_w.png").tobytes()==ImageOps.mirror(Image.open(folder/"dir_e.png")).tobytes()
    create("west",hero_facing="e",direction_mode="2dir",auto_mirror=False)
    def batch(args):
        f=Path(args[0]).parent/"view.png"
        im=ImageOps.mirror(hero())
        if f.parent.name=="bad":
            ImageDraw.Draw(im).rectangle((31,12,95,39),fill="#772211")
        im.save(f)
        Path(args[args.index("--summary-out")+1]).write_text(json.dumps({"fusions":[dict(name="west_dir_w",cutout_png=str(f))]}))
    monkeypatch.setattr(gen,"_run_studio_batch",batch)
    gen.run_generation("west",stage_only="a",job_id="good")
    path=kits/"west/assets/directions/dir_w.png"
    before=path.read_bytes()
    result=gen.run_generation("west",stage_only="a",only_directions=["w"],job_id="bad")
    assert result["turnaround_review"]["rejected_candidates"]["w"]["retained_previous"]
    assert path.read_bytes()==before
