"""CPU regressions for provenance, pigment transfer and visual review."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from scripts import generate_world_kit, studio
from studio_runtime import asset_qa, material_maps, model_ledger, style_guide, visual_review


def test_birefnet_revision(tmp_path):
    assert model_ledger.describe(tmp_path,"onnx","BiRefNet-general-epoch_244.onnx",[])["catalog_revision"] == "v0.0.0"


@pytest.mark.parametrize("kind",["world_kit","vfx_kit","ui_kit","material","timeline"])
def test_lineage(tmp_path,kind):
    job = tmp_path/"studio_jobs"/"source"
    job.mkdir(parents=True)
    model = {"file":"example","sha256":"f"*64}
    (job/"batch_summary.json").write_text(json.dumps({"model_ledger":{"models":[model]}}))
    ledger = model_ledger.derived(kind, {"id":"parent","generation_jobs":["source","source","../bad"]},
                                  tmp_path/"studio_jobs", ["part"])
    assert ledger["models"] == [model] and ledger["source_jobs"] == ["source"]
    assert ledger["parent_id"] == "parent" and ledger["items"] == ["part"]
    assert not model_ledger.derived(kind, {"id":"other"},tmp_path,[])["models"]


def test_audio_receipts(tmp_path):
    kit=dict(id="kit",engine="ace_step_1_5")
    for i in range(5):
        d=tmp_path/"music/ace-step-1.5"/str(i)
        d.mkdir(parents=True)
        (d/"model.safetensors").write_bytes(bytes([i]))
        cache=d.parent/".cache/huggingface/download"/str(i)
        cache.mkdir(parents=True)
        (cache/"model.safetensors.metadata").write_text("b"*40+"\n")
    ledger=model_ledger.audio_receipt(kit,[dict(take_id="t")],tmp_path)
    assert len(ledger["models"])==5
    for i,row in enumerate(ledger["models"]):
        assert row["sha256"]==hashlib.sha256(bytes([i])).hexdigest()
        assert row["catalog_revision"]=="b"*40 and row["verification"]=="installed_only"
    proc=model_ledger.audio_receipt(kit,[dict(take_id="t",engine="procedural_synth")],tmp_path)
    assert proc["models"]==[] and proc["no_weights"] and proc["declared_license"]=="CC0"


def test_adjacent_colour_and_lock():
    src=Image.new("RGBA",(100,100))
    src.paste("#211a34",(10,5,90,96))
    src.paste("#B9400F",(20,30,75,65))
    src.paste("#B9400F",(28,9,36,16))
    dst=src.copy()
    dst.paste("#9f6d34",(20,30,75,65))
    dst.paste("white",(78,2,86,10))
    dst.paste("#202030",(28,71,60,91))
    corrected=style_guide.limit_colour_revision(src,dst,"#E69B3D")
    assert corrected.getpixel((40,40))==(230,155,61,255)
    assert np.array_equal(np.array(src)[:,:,3],np.array(corrected)[:,:,3])
    assert np.array_equal(np.array(src)[:26],np.array(corrected)[:26])
    assert np.array_equal(np.array(src)[67:],np.array(corrected)[67:])


def test_failed_edit_restores_source_and_flags_qa(tmp_path):
    brief="Colour-only change. Recolour only the burnt-orange outer coat cloth to warm kiln ochre #E69B3D."
    assert style_guide.colour_only_request(brief)
    orig=Image.new("RGBA",(128,128))
    orig.paste("red",(25,8,96,120))
    orig.save(tmp_path/"original.png")
    dest=tmp_path/"candidate.png"
    Image.new("RGBA",(20,20)).save(dest)
    rec={"name":"coat"}
    studio.constrain_colour_edit(dict(brief=brief,hero_ref=tmp_path/"original.png",cutout_path=dest,rec=rec))
    assert rec["colour_revision_fallback"] and rec["qa_warnings"]
    assert Image.open(dest).tobytes()==orig.tobytes()
    (tmp_path/"batch_summary.json").write_text(json.dumps(dict(stills=[rec])))
    asset=dict(kind="still",name="coat",id="still:coat",status="ready",file=dest.name)
    asset_qa.run_job_qa_sync(tmp_path,[asset])
    qa=json.loads((tmp_path/"qa_report.json").read_text())["assets"]["still:coat"]
    assert "colour_revision_fallback" in qa["qa_flags"]


def test_relative_sky():
    x=np.tile(np.arange(128,dtype=np.uint8)%23,(128,1))
    x[:,-1]=22
    seam=asset_qa.analyze_backdrop_seam_qa(Image.fromarray(x))
    assert seam["flagged"] and seam["median_step"]==1
    x[:,-1]=0
    assert not asset_qa.analyze_backdrop_seam_qa(Image.fromarray(x))["flagged"]


def test_open_water():
    positive,negative=generate_world_kit._tile_prompt_pair("grass bank","deep open water ripples","text")
    assert "full-bleed" in positive and "bank" not in positive
    assert "shore" in negative and "moss" in negative and "rock" in negative
    assert generate_world_kit._tile_prompt_pair("terrain","brick","text")==("terrain","text")


def test_open_water_inherits_world_camera():
    brief = "Uninterrupted open water texture. Continuous painted blue water ripples ONLY."
    side = style_guide.surface_brief(brief, perspective="side_scroller")
    assert "side elevation" in side and "from above" not in side
    assert "from above" in style_guide.surface_brief(brief, perspective="top_down")
    assert "side elevation" in style_guide.surface_brief("water seen from the side")


def test_soft_shadow(tmp_path,monkeypatch):
    def empty(*a,**kw):
        raise ValueError("BiRefNet produced an empty foreground mask")
    monkeypatch.setattr(studio,"run_birefnet_cutout",empty)
    raw=tmp_path/"raw.png"
    dst=tmp_path/"pool.png"
    im=Image.new("RGB",(64,64),"white")
    im.paste((214,215,220),(10,28,54,36))
    im.save(raw)
    def run(prompt):
        return studio._run_cutout_entry("birefnet",raw,dst,64,0,0,48,"",None,brief=prompt)
    with pytest.raises(ValueError):
        run("An orange coat casting a shadow")
    assert run("contact shadow only, soft oval")["shadow_fallback"]
    result=np.array(Image.open(dst))
    assert result[0,0,3]==0 and 0<result[32,32,3]<90 and result[32,32,:3].max()<75


def test_prompt_cleans_faint_shadow_rim(tmp_path, monkeypatch):
    def cut(rp, cp, *args, **kwargs):
        im = Image.new("RGBA", (64,64), (255,255,255,20))
        im.paste((22,27,39,89), (8,26,56,38))
        im.save(cp)
    monkeypatch.setattr(studio,"run_birefnet_cutout",cut)
    out=tmp_path/"spot.png"
    studio._run_cutout_entry("birefnet",tmp_path/"raw.png",out,64,0,0,48,"",None,
                             brief="Soft contact shadow. Single feathered oval.")
    im=Image.open(out)
    assert im.getpixel((0,0))[3] == 0 and im.getpixel((30,31)) == (22,27,39,89)


def test_soft_shadow_grey_paper(tmp_path,monkeypatch):
    def empty(*a,**kw):
        raise ValueError("BiRefNet produced an empty foreground mask")
    monkeypatch.setattr(studio,"run_birefnet_cutout",empty)
    raw=tmp_path/"raw.png"
    dst=tmp_path/"contact.png"
    im=Image.new("RGB",(96,64),(133,134,134))
    im.paste("black",(5,9,91,55))
    im.save(raw)
    info=studio._run_cutout_entry("birefnet",raw,dst,96,0,0,48,"",None,brief="Soft dark contact shadow. Blurred spot.")
    out=np.array(Image.open(dst))
    assert info["shadow_fallback"] and out[48,48,3]>100 and not out[0,:,3].any()
    assert not out[18,:,3].any()


def test_specular_islands():
    glow=Image.new("RGB",(128,128))
    glow.paste("white",(30,25,65,72))
    glow.paste("white",(88,16,91,20))
    out=material_maps.remove_base_reflection(glow,Image.new("RGBA",glow.size,"grey"))
    assert out.getpixel((90,18))==(0,0,0) and out.getpixel((40,50))==(255,255,255)


def test_bystander_before_head_review(tmp_path,monkeypatch):
    from studio_runtime import animation_head_review
    im=Image.new("RGBA",(100,100))
    im.paste("grey",(20,10,56,95))
    intruder=im.copy()
    intruder.paste("red",(78,19,86,90))
    frames=[im,intruder,im]
    path=tmp_path/"sump_ram_sheet.png"
    atlas=Image.new("RGBA",(300,100))
    for i,frame in enumerate(frames):
        atlas.paste(frame,(100*i,0))
    atlas.save(path)
    monkeypatch.setattr(animation_head_review,"review_heads",lambda *args: pytest.fail("tracked wrong head"))
    qa=asset_qa.analyze_animation_qa(path,dict(name="sump_ram",cellWidth=100,cellHeight=100,
        frames=[dict(x=i*100,y=0,w=100,h=100) for i in range(3)]))
    assert "extra_figure_suspected" in qa["qa_flags"]
    for name in ("sump_ram","kit_hurt","kit_land","kit_tap","idle"):
        review=visual_review.motion(frames,name)
        assert any(f["frame"]==1 and f["code"]=="extra_figure_suspected" for f in review["findings"])
    assert not visual_review.motion([im,im],"idle")["findings"]
    intruder.paste("grey",(54,80,79,83))
    assert visual_review.extra_subjects([im,intruder]) == [1]


def test_receipts_inside_archives(tmp_path):
    import zipfile
    import wave
    from studio_runtime import (
        world_kit, world_kit_exporters, vfx_kit, vfx_kit_exporters,
        ui_kit, ui_kit_exporters, audio_kit, audio_exporters,
    )
    packs = tmp_path/"packs"
    src = tmp_path/"studio_jobs"/"sample"
    src.mkdir(parents=True)
    records = [dict(file="stage.safetensors",sha256="7"*64)]
    (src/"batch_summary.json").write_text(json.dumps({"model_ledger":{"models":records}}))

    def ledger(result, key):
        with zipfile.ZipFile(packs/(result["pack_id"]+".zip")) as archive:
            row = json.loads(archive.read(key+"_manifest.json"))["model_ledger"]
            assert row["parent_id"]
            return row

    for name,create,save,export,kw in [
        ("world",world_kit.create_world_kit,world_kit.save_world_kit_raw,
         world_kit_exporters.export_world_kit_pack,dict(tile_size=64,generate_gpu=False)),
        ("vfx",vfx_kit.create_vfx_kit,vfx_kit.save_vfx_kit_raw,
         vfx_kit_exporters.export_vfx_kit_pack,dict(frame_size=64,frame_count=6,effect_type="slash",generate_gpu=False)),
        ("ui",ui_kit.create_ui_kit,ui_kit.save_ui_kit_raw,ui_kit_exporters.export_ui_kit_pack,
         dict(presets_dir=Path(__file__).resolve().parents[1]/"profiles/ui_presets",
              preset="custom",custom_icons=[],generate_icons=False)),
    ]:
        root=tmp_path/name
        kit=create(root,name=name,kit_id="demo_"+name,**kw)
        kit["generation_jobs"]=["sample"]
        save(root,kit)
        row=ledger(export(root,packs,kit["id"],target_engine="generic"),name)
        assert row["source_jobs"] == ["sample"] and row["models"] == records and row["items"]

    Image.new("RGBA",(64,64),"brown").save(src/"cup_concept_nvfp4_s1_rgba_64.png")
    target=dict(target_type="job_still",source_id="sample",item_id="still:cup")
    row=ledger(material_maps.export_material_bundle({"jobs_root":src.parent},packs,target,
                                                    target_engine="generic"),"materials")
    assert row["source_jobs"]==["sample"] and row["items"]==["still:cup"] and row["models"]==records
    audio=tmp_path/"audio"
    (audio/"dev").mkdir(parents=True)
    with wave.open(str(audio/"dev"/"fixture.wav"),"wb") as w:
        w.setparams((1,2,8000,0,"NONE",""))
        w.writeframes(bytes(1600))
    audio_kit.save_audio_kit_raw(audio,dict(name="Cue",id="dev",category="sfx",engine="procedural_synth",
        takes=[dict(cue_id="cue",take_id="test",wav_rel="fixture.wav",review_state="approved")]))
    row=ledger(audio_exporters.export_audio_kit_pack(audio,packs,"dev",target_engine="generic"),"audio")
    assert row["declared_license"]=="CC0" and row["no_weights"] and not row["models"]


def test_link_material_back_to_world_component(tmp_path):
    ctx = dict(target_type="world_component",source_id="town",item_id="stone",
               kit={"generation_jobs":["old","new"],"components":[{"id":"stone","produced_by":"new"}]})
    row = model_ledger.derived("material",ctx,tmp_path,["stone"])
    assert row["source_jobs"]==["new"] and row["missing_receipts"]==["new"]


def test_partial_subject_before_entry():
    base = Image.new("RGBA", (100,100))
    base.paste("grey", (10,30,85,95))
    emerging = base.copy()
    emerging.paste("red", (75,20,85,30))
    full = base.copy()
    full.paste("red", (75,5,86,80))
    assert visual_review.extra_subjects([base, emerging]) == []
    assert visual_review.extra_subjects([base, emerging, full]) == [1,2]
