"""Community 1.3.1 regressions. No model, network, editor or GPU required."""
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from studio_runtime import (asset_qa, audio_qa, directional_character, export_formats,
                            material_maps, mechanical, model_ledger, pixel_editor, sprite_keys,
                            style_guide, world_kit_exporters)

ROOT = Path(__file__).resolve().parents[1]


def walker():
    im = Image.new("RGBA", (192,192))
    d = ImageDraw.Draw(im)
    d.rectangle((32,25,159,86),fill="gray")
    d.rectangle((116,58,130,63),fill="red")
    for x,y in [(32,127),(96,162),(159,127)]:
        d.rectangle((x-7,68,x+7,y-4),fill="gray")
        d.rectangle((x-19,y-15,x+19,y),fill="silver")
    return im


@pytest.mark.parametrize("word","arachnid spider walker chassis mech drone quadruped boiler".split())
def test_auto_body(word):
    assert directional_character.resolve_motion_body(None, "reference", word) in ("multi_legged","quadruped")


def test_supports():
    im = walker()
    feet = mechanical.pads(im)
    assert feet == [(32,127),(96,162),(159,127)]
    assert sprite_keys.depth(im,"walk",0,False).tobytes() == sprite_keys.depth(im,"walk",0,True).tobytes()
    a,b = [mechanical.pose(im, feet,"walk",p,"se") for p in (0,.5)]
    assert mechanical.pads(a)[0][0] > mechanical.pads(b)[0][0]
    assert mechanical.pads(a)[1][0] < mechanical.pads(b)[1][0]
    assert mechanical.pads(mechanical.pose(im,feet,"attack",.67,"se")) == feet
    bad = im.copy()
    bad.paste((0,0,0,0),(76,89,117,143))
    hand = im.copy()
    hand.paste("red",(40,84,79,127))
    problems = {(i,k) for i,k,_ in mechanical.findings(im,[im,bad,hand])}
    assert (1,"missing_support") in problems and (2,"unexpected_appendage") in problems
    assert not any(i==0 for i,_ in problems)
    moved = Image.new("RGBA",im.size)
    moved.paste(im,(3,2))
    assert mechanical.register(moved,im).tobytes()==im.tobytes()


@pytest.mark.parametrize("category",["world_prop","item"])
@pytest.mark.parametrize("perspective,word",[("isometric","isometric"),("2d_side","side-view"),("top_down","55 degrees")])
def test_project_camera(category,perspective,word):
    result=style_guide.compile_style_directives({"perspective":perspective},asset_category=category)
    assert word in result["positive_suffix"]
    if perspective == "top_down":
        assert "worm's-eye" in result["negative_append"]
    for name, angle in [("topdown_prop_sprite","55"),("overhead_90_prop","90")]:
        p=json.loads((ROOT/"profiles"/(name+".json")).read_text())
        assert p["assetCategory"]=="world_prop" and angle in p["cameraLock"]


def test_deep_poster(tmp_path):
    (tmp_path/"manifest.json").write_text(json.dumps({"defaults":{"assetCategory":"world_backdrop"},
                                                      "stills":[{"name":"cover","brief":"fixed poster"}]}))
    ctx={"root_dir":tmp_path,"item_id":"still:cover","target_type":"job_still"}
    image=Image.new("RGBA",(160,96),"red")
    image.paste("navy",(75,0,160,96))
    result=asset_qa.analyze_still_qa(image,**asset_qa.deep_still_context(ctx))
    assert not ({"edge_clipped","subject_too_large"} & set(result["qa_flags"]))
    assert result["tiling_penalty"]==result["qa_metrics"]["tiling_penalty"]==0


def test_soft_density_before_model(tmp_path,monkeypatch):
    from scripts import studio
    monkeypatch.setattr(studio,"run_birefnet_cutout",lambda *a,**kw:pytest.fail("semantic cutout"))
    raw=tmp_path/"raw.png"
    out=tmp_path/"ellipse.png"
    im=Image.new("RGB",(128,128),"white")
    ImageDraw.Draw(im).ellipse((8,32,120,96),fill="black")
    im.save(raw)
    studio._run_cutout_entry("birefnet",raw,out,128,0,0,48,"",None,brief="Isolated soft shadow decal")
    a=np.asarray(Image.open(out))
    assert 80<a[:,:,3].max()<150 and np.unique(a[:,:,3]).size>60 and a[a[:,:,3]>0,:3].max()<40


def test_emission_and_secondary_maps():
    im=Image.new("RGBA",(128,128),"#222222")
    im.paste("#00ffff",(40,40,80,80))
    lit=np.asarray(material_maps.compute_material_maps(im,params={"tile_mode":False})[0]["emissive"])
    assert lit[60,60].any() and not lit[:40].any()
    text=material_maps._unity_tex_meta("a"*32,secondary_textures=[("_NormalMap","b"*32)])
    assert "    secondaryTextures:" in text and "_NormalMap" in text
    assert "sRGBTexture: 0" in material_maps._unity_tex_meta("a"*32,srgb=False)


def test_unity_import_and_clips(tmp_path):
    im=Image.new("RGBA",(64,64))
    im.paste("red",(10,10,50,48))
    im.save(tmp_path/"test.png")
    aj=dict(cellHeight=64,frames=[dict(x=0,y=0,w=64,h=64)])
    clips=[dict(clip_name=n,sheet_rel_path="test.png",anim_json=aj) for n in ("charge","rest")]
    files=export_formats.build_unity_pack_files(tmp_path,"unit",[{"file":"test.png"}],clips)
    controller=next(tmp_path.rglob("unit.controller"))
    assert controller.relative_to(tmp_path).as_posix()+".meta" in files
    for meta in tmp_path.rglob("*.anim.meta"):
        assert meta.read_text().split("guid: ")[1][:32] in controller.read_text()
    assert controller.read_text().count("m_Motion:")==2
    assert all("y: 0.25" in p.read_text() for p in tmp_path.rglob("*.png.meta"))
    for name in ["ui_kit_exporters","ui_layout_exporters"]:
        cs=(ROOT/"studio_runtime"/(name+".py")).read_text(encoding="utf8")
        assert "#if UNITY_EDITOR && (UNITY_UGUI || SPIFFY_UGUI)" in cs.split("using UnityEngine.UI;")[0]
    vfx=(ROOT/"studio_runtime/vfx_kit_exporters.py").read_text(encoding="utf8")
    for key in ("_Surface","_Blend","_SrcBlend","_DstBlend","_ZWrite"):
        assert 'mat.SetFloat("'+key+'"' in vfx


def test_isometric_split(tmp_path):
    Image.new("RGBA",(1024,512),"blue").save(tmp_path/"atlas_iso.png")
    world_kit_exporters._export_world_multi_engine(tmp_path,"unity","deck",
        dict(id="deck",tile_size=256,perspective="isometric",name="deck"),[],{"atlas_iso":"atlas_iso.png"})
    meta=next(tmp_path.rglob("atlas_iso.png.meta"))
    assert meta.read_text().count("width: 256")==16
    a=np.asarray(Image.open(meta.with_suffix("")))[:128,:256,3]
    assert (a[:64].sum(1)+a[64:].sum(1)==256*255).all()


def test_edit_chain(tmp_path):
    parent,child=tmp_path/"original",tmp_path/"copy"
    parent.mkdir()
    child.mkdir()
    im=walker()
    name="robot_concept_nvfp4_s17_rgba_192.png"
    im.save(parent/name)
    dest=child/"unit_import_src_s0_rgba_192.png"
    im.save(dest)
    (parent/"manifest.json").write_text('{"projectId":"dev_131"}')
    (parent/"batch_summary.json").write_text('{"model_ledger":{"models":[{"file":"base"}]}}')
    assert not model_ledger.duplicate_parent(child,"other",name,im,dest,{})
    assert not model_ledger.duplicate_parent(child,"dev_131",name,Image.new("RGBA",im.size),dest,{})
    inherited=model_ledger.duplicate_parent(child,"dev_131",name,im,dest,{})
    (child/"batch_summary.json").write_text(json.dumps({"model_ledger":inherited}))
    target=dict(target_type="job_still",source_id="copy",item_id="unit")
    ops={"palette_remap":{"#FF0000":"#00FFFF"}}
    pixel_editor.apply_pixel_edit_to_target(dict(jobs_root=tmp_path),target,{"ops":ops},include_images=False)
    result=model_ledger.with_edits(child,"still:unit",model_ledger.for_export(child))
    assert result["models"][0]["file"]=="base" and result["lineage"][0]["parent_job_id"]=="original"
    edit=result["lineage"][-1]
    assert edit["ops"]==ops and edit["before_rgba_sha256"]!=edit["after_rgba_sha256"]


def test_audio_evidence(tmp_path):
    import hashlib
    folder=tmp_path/"music/ace-step-1.5"
    folder.mkdir(parents=True)
    weight=folder/"test.safetensors"
    weight.write_bytes(b"fixture")
    (folder/"other.bin").write_bytes(b"unrelated")
    take=dict(take_id="x",actual_engine="ace_step_1_5",seed=3,executed_weights=[
        dict(file=weight.name,sha256=hashlib.sha256(b"fixture").hexdigest(),verification="opened_during_engine_init")])
    receipt=model_ledger.audio_receipt({"id":"test"},[take],tmp_path)
    assert receipt["declared_license"]=="MIT" and receipt["takes"][0]["weights"]
    assert {r["file"] for r in receipt["models"] if r.get("take_ids")}=={weight.name}


def test_lull(monkeypatch):
    from studio_runtime import audio_post
    samples=np.full((60000,2),.1,dtype=np.float32)
    monkeypatch.setattr(audio_post,"read_wav",lambda _: (samples,10000))
    def check():
        return audio_qa.analyze_audio_file("fixture",category="music",loop=True)
    assert check()["checks"]["loop_seamless"]
    samples[20000:35000]=.009
    result=check()
    assert result["score"]<100 and not result["checks"]["loop_seamless"]
    assert result["metrics"]["energy_lulls"][0]["start_s"]==2


def test_brace_has_a_continuous_rigid_light():
    im=walker()
    im.paste("red",(54,69,137,74))
    # This test is about a stripe across the shoulder seam, above the leg split.
    posed=mechanical.pose(im,mechanical.pads(im),"attack",.67,"e")
    stripe=np.asarray(posed)[:,:,0]>240
    assert stripe.sum(1).max()>=80


def test_linux_weight_observer(tmp_path):
    import sys
    if sys.platform!="linux":
        return
    p=tmp_path/"opened.safetensors"
    p.write_bytes(b"fixture")
    (tmp_path/"unused.bin").write_bytes(b"unopened")
    with model_ledger.observe_weight_load(tmp_path) as hits:
        p.read_bytes()
    assert [h["file"] for h in hits]==[p.name]


def test_unity_probe_templates():
    import runpy
    probes=runpy.run_path(str(ROOT/"tests"/"unity6_probes.py"))
    code=probes["render_probe"](["crate","pylon"],"spark")
    assert "B4_COLD_OK" in probes["COLD"] and "B4_RENDER_COMPLETE" in code
    assert "ImportVFX_spark." in code and '"crate", "pylon"' in code
    assert "ShaderHasError" in code and "secondarySpriteTextures" in code


def test_brace_removes_extra_link_only_after_matching_visible_rig():
    plate=walker()
    candidate=plate.copy()
    candidate.paste("gray",(37,8,90,27))
    info={}
    clipped=mechanical.register(candidate,plate,info)
    assert info["removedOutsidePixels"]>400
    assert clipped.tobytes()==plate.tobytes()
    # An incomplete hull must stay visible to the reviewer.
    candidate.paste((0,0,0,0),(60,30,130,63))
    info={}
    uncorrected=mechanical.register(candidate,plate,info)
    assert not info and uncorrected.getpixel((50,10))[3]==255
