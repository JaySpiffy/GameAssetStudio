"""CPU contracts for provenance, camera, motion and shared scheduling."""
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest
from PIL import Image

from studio_runtime import export_validator as validator, model_ledger as ledger

ROOT = Path(__file__).resolve().parents[1]
ROW = dict(file="fixture", sha256="a"*64, catalog_sha256="a"*64,
           declared_license="MIT", verification="matched")


def audit(tmp_path, **fields):
    p = tmp_path / "case.zip"
    with ZipFile(p, "w") as z:
        fields.setdefault("model_ledger", {"models": [ROW]})
        z.writestr("test_manifest.json", json.dumps(fields))
    return validator.validate_export_pack(p)


def test_clone_receipt(tmp_path):
    p = tmp_path / "views"
    p.mkdir()
    (p / "batch_summary.json").write_text(json.dumps(dict(model_ledger=dict(
        models=[dict(ROW, sha256="b"*64, verification="mismatch")]))))
    assets = tmp_path / "src/assets"
    assets.mkdir(parents=True)
    (assets / "front.png").write_bytes(b"original")
    src = dict(id="src", generation_jobs=["views"])
    for name in ["first", "second"]:
        snap = ledger.freeze_parent(src, tmp_path, tmp_path / src["id"])
        if name == "first":
            assert "assets/front.png" in snap["source_hashes"]
            (p / "batch_summary.json").unlink()
        (tmp_path / name / "assets").mkdir(parents=True)
        (tmp_path / name / "assets/front.png").write_bytes(name.encode())
        src = dict(id=name, cloned_from=src["id"], parent_receipt=snap)
        result = audit(tmp_path, model_ledger=ledger.directional(src, tmp_path))
        assert not result["valid"] and not result["release_ready"]
        assert result["provenance"]["status"] == "conflict"
    assert ledger.directional({"cloned_from":"lost"}, tmp_path)["missing_receipts"]


def test_audio_receipt_join(tmp_path):
    folder = tmp_path / "music/ace-step-1.5"
    folder.mkdir(parents=True)
    (folder/"vae.bin").write_bytes(b"installed")
    obs = dict(file="vae.bin", sha256="a"*64, verification="opened_during_engine_init")
    rec = ledger.audio_receipt({"id":"k"}, [dict(take_id="t",actual_engine="ace_step_1_5",
                                                executed_weights=[obs])], tmp_path)
    assert len(rec["models"]) == 1 and rec["models"][0]["verification"] == "mismatch"
    assert audit(tmp_path, model_ledger=rec)["provenance"]["status"] == "conflict"
    legacy = dict(models=[dict(ROW, matches_installation=False)])
    assert not audit(tmp_path, model_ledger=legacy)["valid"]


@pytest.mark.parametrize("kind", ["ui_kit", "vfx_kit", "sfx"])
def test_no_weights(tmp_path,kind):
    rec = (ledger.audio_receipt({"id":"k"},[dict(take_id="t",actual_engine="procedural_synth")],tmp_path)
           if kind=="sfx" else ledger.derived(kind,dict(id="k",procedural_outputs=["panel"]),tmp_path,["panel"]))
    assert audit(tmp_path,model_ledger=rec)["release_ready"]
    for fake in (dict(models=[],no_weights=True),dict(models=[])):
        assert not audit(tmp_path,model_ledger=fake)["release_ready"]


@pytest.mark.parametrize("reason,fields", [
    ("human_review_required",dict(human_review_required=True)),
    ("loop_qa",dict(cues=[dict(loop=True,qa_ok=False)])),
    ("interior_mask_hole",dict(qa_flags=["interior_mask_hole"]))])
def test_readiness(tmp_path, reason, fields):
    r = audit(tmp_path, **fields)
    assert r["engine_valid"] and r["valid"] and not r["release_ready"]
    assert reason in r["blockers"]


def test_turnaround_gate():
    from studio_runtime import visual_review as review
    a = Image.new("RGBA",(64,64),"brown")
    b = Image.new("RGBA",(28,64),"blue")
    gate = review.turnaround({"s":a,"e":b,"w":b,"n":a})
    assert gate["hold"] and "rear_facing_risk" in gate["flags"]["n"]
    assert "proportion_drift" in gate["flags"]["e"]
    assert gate["digest"] != review.turnaround({"n":b,"s":a})["digest"]
    worker = (ROOT/"scripts/generate_directional_character.py").read_text(encoding="utf8")
    assert worker.index("turnaround_review") < worker.index("# Stage B: Directional")
    assert "resume_digest" in worker


def test_protected_outfit():
    from studio_runtime.directional_character import _recolor_sprite_image
    im = Image.new("RGBA",(24,24),"#974839")
    mask = np.zeros((24,24),bool)
    mask[10:18] = True
    protected = np.zeros_like(mask)
    protected[:,8] = True
    changed = np.asarray(_recolor_sprite_image(im,color_map={"#974839":"#00FFFF"},
                       garment_mask=mask,protected_mask=protected))
    assert np.array_equal((changed!=np.asarray(im)).any(axis=2),mask & ~protected)
    assert np.all(changed[:,:,3]==255)
    auto = np.asarray(_recolor_sprite_image(im,color_map={"#974839":"#00FFFF"}, garment_only=True))
    assert (auto[:10]==np.asarray(im)[:10]).all() and auto[14,11,1]==255


@pytest.mark.parametrize("name",["topdown_34_prop_sprite","character_portrait",
                                 "sideview_prop_sprite","isometric_prop_sprite","overhead_90_character"])
def test_camera_profiles(name):
    from studio_runtime import camera
    from studio_mcp import server as mcp
    from studio_ui import server
    p = json.loads((ROOT/"profiles"/(name+".json")).read_bytes())
    assert name+".json" in server.BUILTIN_PROFILES
    assert p["cameraLock"] in camera.resolve(p, {}) and not p["pixelArtGrid"]
    tool=next(t for t in mcp.TOOLS if t["name"]=="generate_stills")
    assert "camera_angle" in tool["inputSchema"]["properties"]
    assert name in (ROOT/"skills/game-asset-studio/references/profiles_and_enums.md").read_text(encoding="utf8")
    assert "stillCameraAngle" in (ROOT/"studio_ui/index.html").read_text(encoding="utf8")


def test_camera_overrides():
    from studio_runtime import camera, style_guide
    p = dict(cameraLock="55 degrees",assetCategory="world_prop")
    assert "40" in camera.resolve(p, {"camera_angle":"rpg_40"})
    assert "55" not in camera.resolve(p, {"camera_angle":"rpg_40"})
    assert "west" in camera.resolve({}, {"camera_angle":"isometric","camera_orientation":"west"})
    proj=dict(perspective="top_down",palette=["#19253B","#112233","#aabbcc"],
              style_guide=dict(style_strength="strict",palette_lock_strength=1.0,art_direction="tidal print house, pixel art",
                               camera_notes="45 degree down"))
    for cat in ("portrait","ui_icon"):
        style=style_guide.compile_style_directives(proj,asset_category=cat)
        assert "tidal print house" not in style["positive_prefix"]
        assert "45 degree" not in style["positive_suffix"] and style["palette_lock_ops"]
    assert camera.protect("object",dict(assetCategory="ui_icon",stylePrefix="isolated icon"),"").startswith("isolated icon")


def test_portrait_registration(tmp_path):
    from studio_runtime import camera
    from PIL import ImageDraw
    cells=[]
    for i in range(4):
        im=Image.new("RGBA",(80,100))
        ImageDraw.Draw(im).rectangle((20,5+i,60,75+i),fill=(200,i*45,1,255))
        cells.append(im)
    strip=camera.register_strip(cells)
    assert strip.size==(400,148)
    assert len({strip.crop((i*100,0,i*100+100,148)).getbbox()[1] for i in range(4)})==1
    assert len(camera.expressions([("hero","warm bust")]))==4
    with pytest.raises(ValueError):
        camera.register_strip([cells[0]]*4)


def test_role_palette():
    from studio_runtime.ui_kit import normalize_design_system
    with pytest.raises(ValueError,match="palette.*role"):
        normalize_design_system({},{"palette":["#ffffff"]})
    assert normalize_design_system({},{"palette":{"panel_bg":"#ffffff"}})["palette"]["panel_bg"].lower()=="#ffffff"


def test_queue_fairness():
    from studio_ui import server as s
    queue=[dict(job_id=str(i),status="queued",kind=k,project_id="p") for i,k in
           enumerate(["audio_kit"]+["stills"]*7)]
    order=s._dispatch_order(queue,"qwen_nvfp4")
    assert order[0]["kind"]=="stills" and [it["job_id"] for it in order].index("0")==3
    assert "bypasses" not in queue[0]
    for expected in order:
        item=s._pick_next_queued_item(queue,"qwen_nvfp4")
        assert item["job_id"] == expected["job_id"]
        s._age_waiters(queue,[item])
        queue.remove(item)


def test_blip_and_step():
    from studio_runtime import audio_kit, audio_post
    cue=audio_kit._normalize_cues(None,default_name="test",default_prompt="dialog blip",
        default_duration_s=.1, default_dsp_preset="raw",default_loop=False,min_duration=.1)
    assert cue[0]["duration_s"]==.1
    arr=[audio_post.synthesize_procedural_sfx(p,duration_s=.1,sample_rate=16000,seed=15)
         for p in ("dialog blip","footstep","impact")]
    assert all(1600 in a.shape for a in arr)
    assert max(abs(np.corrcoef(a.flatten(),b.flatten())[0,1]) for a,b in zip(arr,arr[1:]+arr[:1]))<.8


def test_vfx_prompt_is_specific():
    from scripts import generate_vfx_kit as vfx
    for effect in ("slash","smoke_plume","projectile"):
        text=vfx.effect_subject(effect)
        assert "impact" not in text and effect.split("_")[0] in text


def test_temporal_masks():
    from studio_runtime import visual_review as vr
    clean=np.zeros((100,100,4),dtype=np.uint8)
    clean[5:95,20:80]=255
    hole=clean.copy()
    hole[40:63,35:65]=0
    def findings(a,b):
        return list(vr.mask_findings([Image.fromarray(i) for i in (a,b,a)]))
    assert any(f[1]=="interior_mask_hole" and "690" in f[2] for f in findings(clean,hole))
    legs=clean.copy()
    legs[65:,41:58]=0
    assert not findings(clean,legs) and not findings(hole,hole)
    eroded=clean.copy()
    eroded[26:60,:49]=0
    assert any(f[1]=="coverage_loss" for f in findings(clean,eroded))
    assert "interior_mask_hole" in audit_mask(hole,clean)


def audit_mask(hole,clean):
    from studio_runtime import visual_review as vr
    return str(vr.motion([Image.fromarray(i) for i in (clean,hole,clean)],"idle"))


def test_tile_repeat():
    from studio_runtime import asset_qa
    bands=np.repeat(np.tile([40,40,210,210],16).astype("uint8")[:,None],64,1)
    assert asset_qa.tile_repeat(Image.fromarray(bands))["flagged"]
    assert not asset_qa.tile_repeat(Image.new("L",(64,64),110))["flagged"]


def test_quadruped_and_neighbor():
    from studio_runtime import visual_review as vr
    def animal(n):
        im=np.zeros((100,100,4),np.uint8)
        im[20:70,10:90]=255
        for i in range(n):
            im[70:96,12+16*i:20+16*i]=255
        return Image.fromarray(im)
    good=animal(4)
    assert not list(vr.cell_findings([good], True))
    assert "extra_limb" in str(list(vr.cell_findings([animal(5)], True)))
    edge=good.copy()
    edge.paste("white",(0,12,6,70))
    assert "neighbor_bleed" in str(list(vr.cell_findings([edge], False)))


def test_reroll_isolation(tmp_path, monkeypatch):
    from studio_runtime import sprite_keys as sk
    path=tmp_path/"character.png"
    anchor=Image.new("RGBA",(96,96),"red")
    anchor.save(path)
    def fake(worker,url,folder,refs,guide,text,seed,label):
        assert len(refs)==1 and "single isolated" in text and "screen left" in text
        return anchor
    monkeypatch.setattr(sk,"edit",fake)
    item=dict(targetFrames=4,action="walk",seed=19,name="runner",accessorySide="left")
    assert [i for i,_ in sk.render(None,"",item,path,tmp_path,[2],anchor)]==[2]
    assert "no equipment" in sk.costume_hint(dict(equipmentFree=True,accessorySide="right")).lower()
    assert "screen right" in sk.costume_hint(dict(accessorySide="right"))
    with pytest.raises(ValueError):
        sk.costume_hint(dict(accessorySide="up"))



def test_camera_dispatch(monkeypatch):
    from studio_mcp import server
    monkeypatch.setattr(server, "_http_json",lambda path,method,body:body)
    options=dict(camera_angle="portrait",portrait_mode="strip",portrait_eye_rows=[24]*4)
    result=server._handle_tool_call("generate_stills",dict(prompts=["smile"],ref_job_id="job",
        ref_file="face.png",profile="character_portrait.json",**options))
    assert all(result.get(k)==val for k,val in options.items())


def test_camera_precedence():
    from studio_runtime import camera,style_guide
    profile=json.loads((ROOT/"profiles/sideview_prop_sprite.json").read_bytes())
    text=camera.protect("cart",profile,camera.resolve(profile,dict(camera_angle="overhead")))
    assert "side-view" not in text and "straight-down" in text
    d=style_guide.compile_style_directives(dict(perspective="top_down"),asset_category="world_prop",
        subject_prompt="desk, horizontal front edge",camera_override=camera.ANGLES["side"])
    assert "high above" not in d["positive_prefix"]


def test_capped_waiter_blocks_coalescing():
    from studio_ui import server
    def direction(j):
        return dict(job_id=j,status="queued",kind="directional_character",project_id="p",
                    extra_args=[j,"--anim-mode","gpu_wan"])
    old=dict(job_id="s",status="queued",kind="audio_kit",project_id="q",bypasses=3)
    queue=[direction("a"),old,direction("b")]
    order=server._dispatch_order(queue,"wan22")
    assert [d["job_id"] for d in order]==["a","s","b"]


def test_world_kit_repeat(tmp_path):
    from studio_runtime import world_kit
    tile=Image.fromarray(np.repeat(np.tile([40,40,210,210],16).astype("uint8")[:,None],64,1))
    tile.save(tmp_path/"tile.png")
    kit=dict(components=[dict(file="tile.png",kind="tile")])
    world_kit.run_world_kit_qa(tmp_path,kit)
    assert "tile_repeat_banding" in kit["components"][0]["qa_flags"]


def test_legacy_sources_and_holes(tmp_path):
    receipt=dict(scope="directional_character",lineage=[dict(stage="anchor")],models=[ROW])
    assert not audit(tmp_path,model_ledger=receipt,directions=["n","s","e","w"])["release_ready"]
    assert not audit(tmp_path,qa_flags=["interior_alpha_holes"])["release_ready"]


def test_full_bleed_is_not_a_neighbor():
    from studio_runtime import visual_review
    assert not list(visual_review.cell_findings([Image.new("RGBA",(32,32),"red")], False))


def test_export_carries_review(tmp_path,monkeypatch):
    from studio_ui import server
    job=tmp_path/"job"
    job.mkdir()
    monkeypatch.setattr(server,"JOBS_ROOT",tmp_path.resolve())
    Image.new("RGBA",(32,32),"blue").save(job/"subject.png")
    asset=dict(id="still:subject",name="subject",kind="still",file="subject.png",
               human_review_required=True,qa_flags=["interior_alpha_holes"])
    sprites,*_=server._populate_pack_items([("job",job,asset)],tmp_path/"pack","res://",False,False)
    assert sprites[0]["human_review_required"] and sprites[0]["qa_flags"]==asset["qa_flags"]


def test_aggregate_strip_registration(tmp_path):
    from studio_runtime import camera
    records=[]
    for i in [2,1,3,0]:
        path=tmp_path/f"{i}.png"
        Image.new("RGBA",(24,36),(i*60,12,12,255)).save(path)
        records.append(dict(name=f"actor_{i}",cutout_png=str(path)))
    camera.finish_strip(records,tmp_path,[11]*4)
    with Image.open(records[-1]["cutout_png"]) as strip:
        assert [strip.getpixel((50+i*100,58))[0] for i in range(4)]==[0,60,120,180]


def test_review_flag_for_required_loop(tmp_path):
    assert not audit(tmp_path,loop=True,qa={"loop_seamless":False})["release_ready"]
    assert audit(tmp_path,loop=False,qa={"loop_seamless":False})["release_ready"]



def test_discover_portrait_strip(tmp_path, monkeypatch):
    from studio_runtime import camera
    from studio_ui import server
    folder=tmp_path/"actor"
    folder.mkdir()
    monkeypatch.setattr(server,"JOBS_ROOT",tmp_path.resolve())
    records=[]
    for i in range(4):
        path=folder/f"p{i}.png"
        Image.new("RGBA",(24,36),(i*60,12,12,255)).save(path)
        records.append(dict(name=f"pose_{i}",cutout_png=str(path)))
    camera.finish_strip(records,folder)
    assets=server._scan_job_assets_sync("actor")["assets"]
    assert any(a["id"]=="still:portrait_expressions" and a["status"]=="ready" for a in assets)


def test_active_hair_region_is_protected():
    from studio_runtime.directional_character import _recolor_sprite_image
    a=np.full((100,100,4),255,np.uint8)
    a[20:65,30:36,:3]=[151,72,57]
    a[53:72,45:65,:3]=[151,72,57]
    changed=np.asarray(_recolor_sprite_image(Image.fromarray(a),garment_only=True,
                      color_map={"#974839":"#004CFF"}))
    assert np.array_equal(changed[:,30:36],a[:,30:36])
    assert not np.array_equal(changed[56,50],a[56,50])


def test_sheet_blocker_even_without_legacy_flags(tmp_path):
    from io import BytesIO
    buf=BytesIO()
    sheet=Image.new("RGBA",(240,80),"red")
    sheet.paste((0,0,0,0),(100,25,140,55))
    sheet.save(buf,format="PNG")
    with ZipFile(tmp_path/"legacy.zip","w") as z:
        z.writestr("art.png",buf.getvalue())
        z.writestr("animation.json",json.dumps(dict(frames=[
            dict(x=i*80,y=0,w=80,h=80) for i in range(3)])))
        z.writestr("pack_manifest.json",json.dumps(dict(animations=[
            dict(model_ledger=dict(models=[ROW]),files=dict(sheet="art.png",animation_json="animation.json"))])))
    result=validator.validate_export_pack(tmp_path/"legacy.zip")
    assert result["engine_valid"] and "interior_mask_hole" in result["blockers"]


@pytest.mark.parametrize("kind",["directional","character","still"])
def test_project_camera_inheritance(kind):
    from studio_runtime import style_guide,camera
    project={"perspective":"isometric"}
    d=style_guide.compile_style_directives(project,asset_category=kind)
    assert "isometric" in d["positive_suffix"]
    d=style_guide.compile_style_directives(project,asset_category=kind,camera_override=camera.ANGLES["side"])
    assert "isometric" not in d["positive_suffix"] and "side elevation" in d["positive_suffix"]


def test_orphan_paw_in_neighbor_margin():
    from studio_runtime import visual_review
    im=Image.new("RGBA",(128,128))
    im.paste("brown",(26,20,106,113))
    dirty=im.copy()
    dirty.paste("brown",(4,93,16,108))
    issues=list(visual_review.cell_findings([im,dirty,im],True))
    assert [(i,code) for i,code,_ in issues]==[(1,"neighbor_bleed")]


def test_camera_scripts_refresh():
    page=(ROOT/"studio_ui/index.html").read_text(encoding="utf8")
    assert "app_core.js?v=132b5" in page
    assert "app_studios.js?v=132-b1a" in page
    assert 'id="portraitReference"' in page


def test_execution_pins_not_installed_inventory(tmp_path, monkeypatch):
    import hashlib
    engine = "ace_step_1_5"
    kit = dict(id="sample", engine=engine)
    root = tmp_path/"music/ace-step-1.5"
    pins = {}
    obs = []
    for filename in ["vae/diffusion_pytorch_model.safetensors", "Qwen3-Embedding-0.6B/model.safetensors",
                     "acestep-v15-turbo/model.safetensors", "acestep-5Hz-lm-1.7B/model.safetensors"]:
        f = root/filename
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(filename.encode())
        pins[filename] = hashlib.sha256(f.read_bytes()).hexdigest()
        meta = root/".cache/huggingface/download"/(filename+".metadata")
        meta.parent.mkdir(parents=True,exist_ok=True)
        meta.write_text("19671f406d603126926c1b7e2adc169acbcade22"+chr(10))
        if "lm-" not in filename:
            obs.append(dict(file=filename,sha256=pins[filename],verification="opened_during_engine_init"))
    monkeypatch.setattr(ledger, "ACE_PINS", pins, raising=False)
    def check(rows):
        receipt = ledger.audio_receipt(kit, [dict(take_id="cue",actual_engine=engine,executed_weights=rows)], tmp_path)
        return audit(tmp_path,model_ledger=receipt)
    assert check(obs)["release_ready"]
    assert not check([])["release_ready"]
    assert not check(obs[1:])["release_ready"]
    assert check([dict(obs[0],sha256="f"*64),*obs[1:]])["provenance"]["status"]=="conflict"
    (root/obs[0]["file"]).write_bytes(b"changed")
    both_wrong = [dict(obs[0],sha256=hashlib.sha256(b"changed").hexdigest()), *obs[1:]]
    assert check(both_wrong)["provenance"]["status"]=="conflict"
