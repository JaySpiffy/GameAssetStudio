"""Community 1.3.2 production contracts. Offline tests only."""
import json
from pathlib import Path

import pytest
from PIL import Image
from scripts import studio
from studio_runtime import sprite_keys as keys, animation_repair, model_ledger
from studio_mcp import server as mcp


@pytest.mark.parametrize("route", ["sheet", "reroll", "west", "explicit", "draft"])
def test_sampler_graph(tmp_path, monkeypatch, route):
    src = tmp_path / "hero.png"
    Image.new("RGBA", (96, 160), "orange").save(src)
    data = dict(name="strike", animMode="keyframe_sprites", action="attack",
                seed=7, targetFrames=4, start=str(src), facing="w")
    if route == "reroll":
        parent = tmp_path / "parent"
        parent.mkdir()
        (parent/"manifest.json").write_text(json.dumps(dict(animations=[dict(data, qualityTier="high20")])))
        (parent/"strike_animation.json").write_text(json.dumps(dict(frames=[{}]*4, cellWidth=512,
                  cellHeight=512, fps=8)))
        data = animation_repair.snapshot(parent, tmp_path, dict(animation="strike",operation="reroll",start_frame=2), "")
    elif route == "west":
        payload = mcp._handle_tool_call
        monkeypatch.setattr(mcp, "_http_json", lambda *a, **kw:kw["body"])
        data.update(payload("regenerate_direction", dict(kit_id="hero",direction="w",tier="pbr20")))
    else:
        data.update({"sheet":dict(quality_tier="high20"),"explicit":dict(noLightning=True),
                     "draft":dict(tier="fast8")}[route])
    graphs = []
    def submit(url, data, **kw):
        graphs.append(data["prompt"])
        return dict(prompt_id="graph")
    monkeypatch.setattr(studio, "_discover_qwen_controlnet_patch",lambda u:"depth.safetensors")
    monkeypatch.setattr(studio, "upload_image",lambda u,p,t:t)
    monkeypatch.setattr(studio, "http_json",submit)
    monkeypatch.setattr(studio, "wait_for_prompt",lambda *a,**kw:dict(
        prompt=[1,"graph",graphs[-1]],outputs={"42":{"images":[{}]}}))
    dim = 512 if route=="reroll" else 1024
    monkeypatch.setattr(studio,"download_output_image",lambda u,i,p:Image.new("RGB",(dim,dim)).save(p))
    list(keys.render(studio,"local",data,src,tmp_path,[2] if route=="reroll" else None))
    graph, = graphs
    assert [v["inputs"]["steps"] for v in graph.values() if v["class_type"]=="KSampler"] == [8 if route=="draft" else 20]
    assert ("lightning" in json.dumps(graph).lower()) == (route=="draft")
    with model_ledger.collecting():
        model_ledger.capture(dict(prompt=[1,"g",graph], outputs={"42":{}}), "g")
        recorded = model_ledger.report(tmp_path)["sampling"][0]
        assert recorded["steps"] == (8 if route=="draft" else 20)
        assert bool(recorded["adapters"]) == (route=="draft")


def test_bad_keyframe_quality():
    with pytest.raises(ValueError):
        keys.quality(dict(qualityTier="unknown"))
    with pytest.raises(ValueError):
        keys.quality(dict(tier="pbr20", noLightning=False))


def test_key_cache_retry(tmp_path,monkeypatch):
    calls = []
    src = tmp_path/"source.png"
    Image.new("RGBA",(32,32),"orange").save(src)
    def fake(*a,**kwargs):
        calls.append(True)
        return Image.new("RGB",(1024,1024),"red")
    monkeypatch.setattr(keys,"edit",fake)
    item=dict(name="hero",action="attack",targetFrames=4,seed=7,qualityTier="high20")
    for seed in (7,7,8):
        list(keys.cached_render(None,"",dict(item,seed=seed),src,tmp_path))
    assert len(calls)==2

from studio_runtime import directional_character as dc, export_validator
from zipfile import ZipFile


@pytest.mark.parametrize("file",["materials_manifest.json","ui_manifest.json","world_manifest.json"])
def test_derived_release(tmp_path,file):
    ledger = dict(scope="ui_kit",generator="studio_procedural",items=["bar"],models=[],no_weights=True)
    path=tmp_path/"test.zip"
    for state in ("pending","approved"):
        data=dict(model_ledger=ledger)
        if file=="materials_manifest.json":
            if state=="approved":
                data["source_review"]=dict(review_state=state,human_review_required=False)
        else:
            data["components"]=[dict(id="bar",review_state=state)]
        with ZipFile(path,"w") as z:
            z.writestr(file,json.dumps(data))
        result=export_validator.validate_export_pack(path)
        assert result["engine_valid"]
        assert result["release_ready"] is (state=="approved")
        if state=="pending":
            assert "human_review_required" in result["blockers"]


def test_custom_timeline(tmp_path):
    path=tmp_path/"test.zip"
    for present in (True,False):
        with ZipFile(path,"w") as z:
            z.writestr("animation_events.json",json.dumps(dict(godot_res_root="res://custom",model_ledger={
                "models":[dict(file="encoder",sha256="a"*64,catalog_sha256="a"*64,
                               verification="matched",declared_license="MIT")]})))
            z.writestr("audio/cue.ogg.import",'[remap]\n[deps]\n[params]\nsource_file="res://custom/audio/cue.ogg"')
            if present:
                z.writestr("audio/cue.ogg",b"OggS")
        result=export_validator.validate_export_pack(path)
        assert result["engine_valid"] is present
        assert result["provenance"]["records"]==1


def test_matrix(tmp_path):
    kit=dict(id="actor",directions_list=["e","w"],actions=["idle"],status="ready",
             review_state="approved",directions=[],clips=[], cell_size=32)
    im=Image.new("RGBA",(32,32),"red")
    for d in ("e","w"):
        im.save(tmp_path/(d+".png"))
        kit["directions"].append(dict(direction=d,file=d+".png",status="ready"))
        kit["clips"].append(dc.synthesize_procedural_directional_clip(im,tmp_path/"assets/animations",
            clip_name="idle_"+d,action="idle",direction=d,frame_count=4,cell_size=32,fps=12,pixel_crisp=False))
    assert dc.check_matrix(tmp_path,kit)["complete"]
    (tmp_path/kit["clips"][0]["sheet_file"]).unlink()
    assert "idle_e" in dc.check_matrix(tmp_path,kit)["missing"]
    assert kit["status"]=="partial" and not kit["release_ready"]
    kit["clips"].pop(0)
    kit["status"]="ready"
    assert "idle_e" in dc.check_matrix(tmp_path,kit)["missing"]


def test_transitive_review():
    review=model_ledger.review_evidence(dict(review_state="approved",
        parent=dict(review_state="pending",human_review_required=True,qa_flags=["coverage_loss"])))
    assert review["human_review_required"] and "coverage_loss" in review["qa_flags"]

from studio_runtime import camera, visual_review, style_guide, asset_qa


def test_compass_lock():
    dirs = ["n","e","s","w"]
    prompts,neg = dc.build_directional_turnaround_prompts(None, dirs, camera_lock=camera.ANGLES["overhead"])
    for d in dirs:
        assert "90" in prompts[d] and "full body" not in prompts[d] and "lateral" not in prompts[d]
    im=Image.new("RGBA",(100,100))
    im.paste("cyan",(8,31,92,72))
    im.paste("tan",(30,6,66,40))
    views={d:dc.overhead_view(im,"n",d) for d in dirs}
    assert not visual_review.turnaround(views,overhead=True,hero="n")["hold"]
    views["e"]=im
    views["s"]=im.resize((45,200))
    issues=visual_review.turnaround(views,overhead=True,hero="n")["flags"]
    assert "compass_drift" in issues["e"] and "pitch_drift" in issues["s"]


@pytest.mark.parametrize("angle", ["", "rpg_35","rpg_40","rpg_45","rpg_55"])
def test_front_building(angle):
    proj=dict(id="shop",perspective="top_down",style_guide=dict(art_direction="painted",
        camera_notes="flat horizontal bottom wall, NO isometric projection, zero angled side walls"))
    d=style_guide.compile_style_directives(proj,asset_category="world_prop",camera_override=camera.ANGLES.get(angle))
    pos,neg=style_guide.inject_style_into_prompt("flat horizontal front facade, zero angled side walls","",d)
    assert "0-degree yaw" in pos and "angled side walls" not in pos and "isometric" not in pos
    assert "isometric" in neg
    p=json.loads((Path(__file__).parents[1]/"profiles/pixel_ortho_prop.json").read_text())
    assert "isometric" not in (p["stylePrefix"]+p["cameraLock"]).lower()


def test_portrait_collarbone():
    src=Image.new("RGBA",(400,480))
    src.paste("orange",(152,5,274,94))
    src.paste("blue",(170,94,249,120))
    src.paste("gold",(126,120,298,204))
    src.paste("red",(88,105,119,177))
    src.paste("green",(307,105,335,177))
    src.paste("purple",(29,165,374,270))
    for x in [120,220]:
        src.paste("black",(x,270,x+70,466))
    crop,box=camera.portrait_reference(src)
    assert 120 < box[3] < 165 and box[0]>=119 and box[2]<=307


def test_portrait_drops_detached_fingertips():
    src=Image.new("RGBA",(300,500))
    src.paste("orange",(82,10,220,104))
    src.paste("blue",(129,104,171,140))
    src.paste("gold",(102,140,200,220))
    src.paste("red",(45,110,88,202))
    src.paste("navy",(113,220,193,490))
    crop,box=camera.portrait_reference(src)
    assert box[3] > 110  # the hand and collar share a row
    assert crop.getchannel("A").crop((0,110-box[1],88-box[0],crop.height)).getbbox() is None


def test_face_lock():
    neutral=Image.new("RGBA",(160,160),"brown")
    other=Image.new("RGBA",neutral.size,"silver")
    for im in (neutral,other):
        im.paste("#CE7847",(46,30,115,110))
    other.paste("black",(59,63,71,66))
    other.paste("red",(68,87,91,95))
    result,metrics=camera.lock_expressions([neutral,other,other,other],[64]*4)
    for i,im in enumerate(result):
        assert im.getchannel("A").tobytes()==neutral.getchannel("A").tobytes()
        assert im.crop((0,0,160,30)).tobytes()==neutral.crop((0,0,160,30)).tobytes()
        assert im.crop((0,112,160,160)).tobytes()==neutral.crop((0,112,160,160)).tobytes()
    assert result[1].getpixel((65,64))!=neutral.getpixel((65,64))
    assert result[1].getpixel((76,89))==neutral.getpixel((76,89))
    assert result[2].getpixel((76,89))!=neutral.getpixel((76,89))
    assert len(metrics)==4

from studio_runtime import ui_kit, refinement, audio_exporters, birefnet_cutout
from PIL import ImageDraw


def test_unity_guide_links():
    import re
    guide=Path(__file__).parents[1]/"skills/unity6-2d-urp-polish/SKILL.md"
    for target in re.findall(r"\]\(([^)]+)\)",guide.read_text(encoding="utf8")):
        assert (guide.parent/target).is_file()


def test_skills_bundle():
    root=Path(__file__).parents[1]/"skills"
    for folder,phrase in [("unity6-2d-urp-polish","RenderTexture"),("godot4-2d-polish-and-shaders","AnimationTree"),
                          ("2d-game-art-direction","pbr20")]:
        assert phrase in (root/folder/"SKILL.md").read_text(encoding="utf8")


def test_qa_contract(tmp_path):
    vfx=Image.new("RGBA",(128,128),"black")
    ImageDraw.Draw(vfx).ellipse((24,24,104,104),fill="orange")
    result=asset_qa.analyze_still_qa(vfx,asset_category="vfx",additive=True)
    assert not set(result["qa_flags"]) & {"subject_too_large","edge_clipped"}
    assert "empty_foreground" in asset_qa.analyze_still_qa(Image.new("RGB",(128,128)),additive=True)["qa_flags"]
    strip=asset_qa.analyze_still_qa(vfx,expression_strip=True)
    assert "collage_multi_grid" not in strip["qa_flags"]


def test_floor_diamond():
    im=Image.new("RGBA",(160,160))
    ImageDraw.Draw(im).polygon([(0,55),(70,0),(159,60),(159,95),(80,159),(0,95)],"red")
    assert "prop_skew" in {f["code"] for f in visual_review.still(im,"flat side elevation floor platform")["findings"]}


def test_hover(tmp_path):
    kit=dict(components=[dict(id="button_hover",file="hover.png",kind="structural")],
             design_system=dict(palette=dict(text_primary="#FFFFFF",panel_bg="#040404")))
    Image.new("RGBA",(80,30),"#EFEFEF").save(tmp_path/"hover.png")
    ui_kit.run_ui_kit_qa(tmp_path,kit)
    assert "low_text_contrast" in kit["components"][0]["qa_flags"]
    assert kit["qa_summary"]["worst_button_contrast"]<2


def test_brush_bounds():
    with pytest.raises(ValueError, match="normalized"):
        refinement.normalize_refinement_ops(dict(erase_strokes=[dict(x=3,y=.8)]))


def test_schema(monkeypatch):
    monkeypatch.setattr(mcp,"_http_json",lambda *a,**kw:kw["body"])
    props={t["name"]:t["inputSchema"]["properties"] for t in mcp.TOOLS}
    assert "ornate_bevel" in props["generate_ui_kit"]["design_system"]["properties"]["geometry_style"]["enum"]
    for arg in ("take_id","asset_id"):
        assert mcp._handle_tool_call("export_audio_pack",dict(kit_id="k",**{arg:"a"}))[arg]=="a"
    assert "cell_sources" in props["import_sprite_sheet_animation"]


def test_audio_select():
    takes=[dict(take_id="bad",qa=dict(ok=False)),dict(take_id="pass",qa=dict(ok=True))]
    assert audio_exporters.select_take(takes,"pass","")==[takes[1]]
    with pytest.raises(ValueError):
        audio_exporters.select_take(takes,"missing","")


def test_voice_loader(tmp_path,monkeypatch):
    from scripts.download_audio_models import MODEL_SPECS
    import hashlib
    engine="qwen3_tts_voicedesign"
    base=tmp_path/MODEL_SPECS[engine]["subdir"]
    pins={}
    weights=[]
    for file in ["model.safetensors","speech_tokenizer/model.safetensors"]:
        src=base/file
        src.parent.mkdir(parents=True,exist_ok=True)
        src.write_bytes(file.encode())
        pins[file]=hashlib.sha256(src.read_bytes()).hexdigest()
        side=base/".cache/huggingface/download"/(file+".metadata")
        side.parent.mkdir(parents=True,exist_ok=True)
        side.write_text("a"*40)
        weights.append(dict(file=file,sha256=pins[file],verification="opened_during_engine_init"))
    monkeypatch.setattr(model_ledger,"VOICE_PINS",pins)
    monkeypatch.setattr(model_ledger,"VOICE_REVISION","a"*40)
    def receipt(w):
        return model_ledger.audio_receipt(dict(id="cast",engine=engine),[dict(take_id="a",actual_engine=engine,executed_weights=w)],tmp_path)
    assert receipt(weights[:1])["missing_receipts"]
    assert all(r["verification"]=="matched" for r in receipt(weights)["models"])
    weights[0]["sha256"]="b"*64
    assert any(r["verification"]=="mismatch" for r in receipt(weights)["models"])


def test_import_cells(tmp_path):
    job=tmp_path/"source"
    job.mkdir()
    (job/"manifest.json").write_text(json.dumps(dict(projectId="show")))
    (job/"batch_summary.json").write_text(json.dumps(dict(model_ledger=dict(models=[dict(file="ink")]))))
    src=job/"pose_style_nvfp4_s1_rgba_512.png"
    im=Image.new("RGBA",(64,64),"brown")
    im.save(src)
    link=dict(job_id="source",file=src.name,asset_id="still:pose")
    ledger=model_ledger.import_cells(tmp_path,"show",[im,im],[link,None],[1,0])
    rows=ledger["cell_sources"]
    assert rows[1]["job_id"]=="source" and len(rows[1]["sha256"])==64 and rows[1]["human_review_required"]
    assert rows[0]["status"]=="unverified_external" and ledger["missing_receipts"]
    assert ledger["models"]==[dict(file="ink")]
    for project,cell in [("other",im),("show",Image.new("RGBA",im.size,"red"))]:
        with pytest.raises(ValueError):
            model_ledger.import_cells(tmp_path,project,[cell],[link],None)


def test_memory_admission(monkeypatch):
    events=[]
    monkeypatch.setattr(birefnet_cutout,"_CACHED_SESSIONS",{"old":object()})
    monkeypatch.setattr(birefnet_cutout.gc,"collect",lambda:events.append("gc"))
    monkeypatch.setattr(birefnet_cutout,"_check_cpu_headroom",lambda:events.append("guard"))
    birefnet_cutout.preflight_cpu_cutout()
    assert not birefnet_cutout._CACHED_SESSIONS and events==["gc","guard"]

@pytest.mark.parametrize("mode", ["gpu_wan", "keyframe_sprites"])
def test_west_stage_a_honors_high20_without_tier(tmp_path, monkeypatch, mode):
    from scripts import generate_directional_character as director
    kits, jobs = tmp_path/"kits", tmp_path/"jobs"
    monkeypatch.setattr(director,"DIR_ROOT",kits)
    monkeypatch.setattr(director,"JOBS_ROOT",jobs)
    (jobs/"fixture").mkdir(parents=True)
    Image.new("RGBA",(128,128),"teal").save(jobs/"fixture/hero.png")
    kit=dc.create_directional_kit(kits,jobs,tmp_path/"chars",name="Actor",kit_id="actor",
        direction_mode="2dir",actions=["idle"],source_job_id="fixture",source_file="hero.png",
        anim_mode=mode, generate_gpu=True,quality_tier="high20",target_frames=4)
    class Captured(Exception):
        pass
    def capture(args):
        stage=json.loads(Path(args[0]).read_text(encoding="utf8"))
        cfg=stage["defaults"]
        view = Path(stage["fusions"][0]["ref1"])
        assert view.name == "_mirror_reference_w.png"
        assert Image.open(view).tobytes()==Image.open(view.parent/"_ref_hero_matte.png").transpose(Image.Transpose.FLIP_LEFT_RIGHT).tobytes()
        assert len(stage["fusions"])==1 and stage["fusions"][0]["name"].endswith("_w")
        graph=studio.build_edit_2511_prompt(["west.png"],"west","",42,cfg["quant"],cfg["steps"],
            False,cfg["width"],cfg["height"],"west",cfg=cfg["cfg"],no_lightning=cfg["noLightning"])
        assert model_ledger.sampler(graph)==dict(steps=20,adapters=[])
        raise Captured
    monkeypatch.setattr(director,"_run_studio_batch",capture)
    monkeypatch.setattr(director.studio_cli,"free_comfy_memory",lambda *a,**kw:None)
    with pytest.raises(Captured):
        director.run_generation(kit["id"],only_directions=["w"],stage_only="a")

def test_reroll_checks_memory_before_sampling(tmp_path,monkeypatch):
    src=tmp_path/"image.png"
    Image.new("RGBA",(32,32),"red").save(src)
    monkeypatch.setattr(birefnet_cutout,"cpu_cutout_expected",lambda:True)
    def reject():
        raise RuntimeError("insufficient")
    monkeypatch.setattr(birefnet_cutout,"preflight_cpu_cutout",reject)
    monkeypatch.setattr(keys,"render",lambda *a:pytest.fail("sampling started despite memory guard"))
    with pytest.raises(RuntimeError,match="insufficient"):
        keys.cached_render(None,"",dict(name="x"),src,tmp_path,[2])

def test_approved_derivative_cannot_release_held_cells():
    ledger = dict(review_state="approved", lineage=[dict(cell_sources=[
        dict(human_review_required=True, qa_flags=["coverage_loss"])])])
    review = model_ledger.review_evidence(ledger)
    assert review["human_review_required"] and review["qa_flags"] == ["coverage_loss"]

def test_mcp_routes_directional_profile_to_generation(monkeypatch):
    def post(path, **kwargs):
        assert path == "/api/directional_characters/generate"
        return kwargs["body"]
    monkeypatch.setattr(mcp,"_http_json",post)
    req=dict(name="Tide keeper", camera_angle="overhead", profile="overhead_90_character",
             noLightning=True, quality_tier="high20")
    body=mcp._handle_tool_call("generate_directional_character",req)
    assert {k:body.get(k) for k in req} == req

def test_backdrop_export_dispatch(monkeypatch):
    posts=[]
    def post(path, **kwargs):
        posts.append((path,kwargs["body"]))
        return {}
    monkeypatch.setattr(mcp,"_http_json",post)
    mcp._handle_tool_call("export_pack",dict(job_id="scene",wrap_backdrops=True))
    assert posts[0][0]=="/api/export_pack" and posts[0][1].get("wrapBackdrops") is True

def test_offset_expression_registration(tmp_path):
    import numpy as np
    from PIL import ImageDraw
    # Off-centre portrait. The first two edits ignored the expression brief.
    ref=Image.new("RGBA",(320,320))
    draw=ImageDraw.Draw(ref)
    draw.ellipse((52,8,286,263),fill="#422820")
    draw.rectangle((68,215,265,299),fill="teal")
    draw.ellipse((125,49,238,204),fill="#C07D47")
    draw.polygon([(176,140),(184,113),(191,140)],fill="#663019")
    draw.line((166,153,201,153),fill="#5A2911",width=3)
    for x in (161,203):
        draw.ellipse((x-10,107,x+10,119),fill="white",outline="black",width=2)
        draw.ellipse((x-3,110,x+3,116),fill="black")
    edited=ref.copy()
    g=ImageDraw.Draw(edited)
    for x in (161,203):
        g.rectangle((x-11,106,x+11,120),fill="#C07D47")
        g.line((x-10,114,x+10,114),fill="#381E1B",width=3)
    g.ellipse((166,146,201,163),fill="#361E10")
    shifted=Image.new("RGBA",ref.size)
    shifted.paste(edited,(-19,11))
    output,checks=camera.lock_expressions([ref,ref,ref,shifted])
    assert len({im.tobytes() for im in output})==4
    assert output[1].getpixel((155,113))!=ref.getpixel((155,113))
    assert output[2].getpixel((182,157))!=ref.getpixel((182,157))
    assert all(im.getchannel("A").tobytes()==ref.getchannel("A").tobytes() for im in output)
    assert np.array_equal(np.asarray(ref)[175:],np.asarray(output[3])[175:])
    assert checks[1]["donor"]==checks[2]["donor"]==3
