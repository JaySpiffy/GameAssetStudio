"""Community regression cases for the market customer trial."""
import json
from pathlib import Path
import zipfile

import numpy as np
from PIL import Image, ImageDraw
import pytest

from studio_runtime import (asset_qa, audio_qa, export_validator, material_maps,
                            model_ledger, sprite_keys, style_guide, visual_review,
                            world_kit, world_kit_exporters)


def test_directional_receipts(tmp_path):
    for j, phase in (("source","batch_summary"), ("walk","summary_turnaround"),
                     ("walk","batch_summary"), ("repair","batch_summary")):
        p = tmp_path / j
        p.mkdir(exist_ok=True)
        doc = dict(model_ledger=dict(models=[dict(file=j+phase)]),
                   animations=[dict(name="walk_n" if phase=="batch_summary" else "dir_n")])
        (p/(phase+".json")).write_text(json.dumps(doc))
    Image.new("RGBA",(16,16)).save(tmp_path/"source"/"hero.png")
    kit = dict(source_job_id="source", source_file="hero.png", generation_jobs=["walk","repair"])
    result = model_ledger.directional(kit, tmp_path)
    assert len(result["models"]) == 4 and len(result["lineage"]) == 4
    assert result["component_jobs"]["walk_n"] == "repair"
    assert not result["missing_receipts"]


def test_provenance_conflict(tmp_path):
    z = tmp_path/"pack.zip"
    for records in [[], [dict(file="enc", verification="matched", sha256="a"*64, catalog_sha256="b"*64)]]:
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("world_manifest.json",json.dumps(dict(model_ledger=dict(models=records))))
        result = export_validator.validate_export_pack(z)
        assert result["engine_valid"] and not result["release_ready"]
        assert result["provenance"]["status"] == ("conflict" if records else "review")
        assert result["valid"] == (not records)


def test_unstable_hash(tmp_path, monkeypatch):
    (tmp_path/"clip").mkdir()
    (tmp_path/"clip"/"tiny").write_bytes(b"test")
    monkeypatch.setitem(model_ledger._PINS, "tiny", ("url","rev","expected"))
    results = iter(["bad","expected"])
    monkeypatch.setattr(model_ledger.model_integrity,"hash_file",lambda _: next(results))
    receipt = model_ledger.describe(tmp_path,"clip_name","tiny",[])
    assert receipt["verification"] == "unstable" and receipt["observed_sha256"] == ["bad","expected"]


@pytest.mark.parametrize("mode", ["pending","race","preview"])
def test_world_snapshot(tmp_path, monkeypatch, mode):
    world = tmp_path/"world"
    packs = tmp_path/"packs"
    world_kit.create_world_kit(world, name="Street", kit_id="street", perspective="top_down",
        tile_size=64, pixel_crisp=True, primary_terrain_prompt="stone", secondary_terrain_prompt="wood",
        backdrop_prompt="", props=[], generate_gpu=False)
    path = world/"street"/"world_kit.json"
    export = world_kit_exporters.export_world_kit_pack
    if mode == "preview":
        result = export(world,packs,"street")
        with Image.open(packs/result["pack_id"]/"previews/repeat_tile_primary.png") as im:
            assert im.size == (256,256)
        return
    if mode == "pending":
        data = json.loads(path.read_text())
        next(c for c in data["components"] if c["id"]=="tile_secondary")["status"] = "queued"
        path.write_text(json.dumps(data))
    else:
        original = zipfile.ZipFile.write
        def change_during_copy(self,*args,**kwargs):
            path.write_bytes(path.read_bytes()+b" ")
            return original(self,*args,**kwargs)
        monkeypatch.setattr(zipfile.ZipFile,"write",change_during_copy)
    with pytest.raises(ValueError,match="not ready|changed during"):
        export(world,packs,"street")
    assert not list(packs.glob("*.zip")) and not list(packs.glob("*.partial"))


def test_axial_guides():
    im = Image.new("RGBA",(128,128))
    im.paste("blue",(40,10,88,117))
    north = sprite_keys.depth(im,"walk",0,False,"n")
    assert north.tobytes() != sprite_keys.depth(im,"walk",0,False,"e").tobytes()
    assert north.tobytes() != sprite_keys.depth(im,"walk",.5,False,"n").tobytes()


def test_walk_review():
    im = Image.new("RGBA",(100,100),"navy")
    changed = im.copy()
    changed.paste("#9b5131",(28,6,72,23))
    changed.paste("white",(5,40,95,53))
    changed.paste((0,0,0,0),(26,67,78,99))
    result = visual_review.motion([im,changed],"walk_n",im,"humanoid")
    assert {(f["code"],f["frame"]) for f in result["findings"]} >= {
        ("rear_facing_risk",1), ("hem_split",1), ("sleeve_ghost",1)}
    assert not visual_review.motion([im]*4,"walk_n",im,"humanoid")["findings"]


def test_poster_category():
    result = asset_qa.analyze_still_qa(Image.new("RGBA",(160,90),"red"), asset_category="poster")
    assert not {"edge_clipped","subject_too_large"}.intersection(result["qa_flags"])
    assert result["tiling_penalty"] == 0


def test_screen_parallel():
    brief = "shop counter horizontal long edge"
    result = style_guide.compile_style_directives(dict(perspective="top_down"), asset_category="world_prop",subject_prompt=brief)
    assert "perfectly horizontal" in result["positive_prefix"]
    im = Image.new("RGBA",(160,160))
    ImageDraw.Draw(im).polygon([(0,55),(70,0),(159,60),(159,95),(80,159),(0,95)],"red")
    assert "prop_skew" in {f["code"] for f in visual_review.still(im,brief)["findings"]}


def test_wood_and_pool():
    assert material_maps.non_emissive_brief("oak shop counter with brass knobs")
    assert not material_maps.non_emissive_brief("glowing potion in unlit iron exterior")
    glow = Image.new("RGB",(80,80))
    glow.paste("cyan",(10,10,70,30))
    glow.paste("cyan",(40,45,43,48))
    assert material_maps.liquid_emission(glow).getbbox() == (10,10,70,30)


def test_quiet_loop_tail_with_transients():
    samples = np.ones(4000)*.1
    assert not audio_qa.energy_lulls(samples,1000)
    samples[-1500:] = .003
    samples[-1500::500] = .14
    assert audio_qa.energy_lulls(samples,1000)


def test_review_controls():
    root = Path(__file__).resolve().parents[1]/"studio_ui"
    html = (root/"index.html").read_text(encoding="utf8")
    for key, script in [("wkRepeatTile","studios"),("wbEmissionMask","workbench")]:
        assert key in html and key in (root/f"static/js/app_{script}.js").read_text(encoding="utf8")
    assert "background-size:25% 25%" in html


def test_invalid_palette_operation():
    from studio_runtime import pixel_editor
    with pytest.raises(ValueError, match="palette_remap"):
        pixel_editor.apply_pixel_ops_to_image(Image.new("RGBA",(4,4)), dict(palette_swap=[]))


def test_wardrobe_colour_exchange():
    hero = Image.new("RGBA",(48,96),"red")
    assert not visual_review.costume_change(hero, hero)
    assert visual_review.costume_change(hero, Image.new("RGBA",hero.size,"blue"))


def test_anchor_receipt_and_directional_edits(tmp_path):
    from studio_runtime import refinement
    source, job, kit = tmp_path/"hero", tmp_path/"generate", tmp_path/"kit"
    for path in (source,job,kit):
        path.mkdir()
        (path/"batch_summary.json").write_text(json.dumps(dict(model_ledger=dict(models=[dict(file=path.name)]))))
    im = source/"hero.png"
    Image.new("RGBA",(16,16),"red").save(im)
    model_ledger.record_anchor(job,source,im)
    original = (job/"anchor_receipt.json").read_bytes()
    Image.new("RGBA",(16,16),"blue").save(im)
    model_ledger.record_anchor(job,source,im)
    assert original == (job/"anchor_receipt.json").read_bytes()
    history = kit/"_originals"/refinement._backup_key("directional_clip","walk_n")/"h"
    history.mkdir(parents=True)
    (history/"history.json").write_text(json.dumps(dict(cursor=0, versions=[dict(action="pixel_edit")])))
    result = model_ledger.directional(dict(source_job_id="hero",source_file="hero.png",
        generation_jobs=["generate"],clips=[dict(clip_name="walk_n")]), tmp_path, kit)
    assert any(x["stage"]=="conditioning" for x in result["lineage"])
    assert result["lineage"][-1]["edits"][0]["action"] == "pixel_edit"


def test_cutout_rechecks_without_bypassing_memory_limit():
    from unittest.mock import Mock
    worker = Mock()
    pressure = RuntimeError("BiRefNet CPU cutout needs 8 GiB")
    worker.create_persistent_birefnet_session.side_effect = [pressure, "session", pressure, pressure]
    assert sprite_keys.cutout_session(worker, "local") == "session"
    worker.release_persistent_birefnet_session.assert_called_once()
    with pytest.raises(RuntimeError, match="8 GiB"):
        sprite_keys.cutout_session(worker, "local")


def test_profile_walk_head_turn():
    anchor = Image.new("RGBA", (100,100), "navy")
    anchor.paste("orange", (40,4,83,24))
    turned = anchor.copy()
    turned.paste("navy", (0,0,100,25))
    turned.paste("orange", (18,4,62,24))
    poses = [anchor,turned,anchor,anchor]
    checks = visual_review.motion(poses,"walk_e",anchor,"humanoid")
    assert [f["frame"] for f in checks["findings"] if f["code"]=="head_pose_outlier"] == [1]
    assert not visual_review.motion([anchor]*4,"walk_e",anchor,"humanoid")["findings"]


def test_repeat_selection_empty_and_loaded_editor():
    import shutil
    import subprocess
    js = (Path(__file__).resolve().parents[1]/"studio_ui/static/js/app_studios.js").read_text(encoding="utf8")
    body = js[js.index("function renderWorldKitEditor()"):].split("  const bd = comps.find",1)[0]
    assert 'const repeatTile =' in body and body.index("const comps =") < body.index("const repeatTile =")
    if shutil.which("node"):
        probe = """
const values = {}, document = {getElementById(id) {
    return values[id] ??= {value:"",style:{},replaceChildren(...options){this.value = options[0]?.value || ""}};
}};
class Option { constructor(label, value){this.value = value;} }
const renderWorldPainter = () => {};
let selectedKit;
function getSelectedWorldKit(){return selectedKit}
""" + body + """
}
renderWorldKitEditor();
selectedKit = {components:[{id:"tile_primary",kind:"tile",preview_url:"one"},
                           {id:"tile_secondary",kind:"tile",preview_url:"two"}]};
renderWorldKitEditor();
if(!values.wkTileWrapPreview.style.backgroundImage.includes("one")) throw Error("primary");
values.wkRepeatTile.value="tile_secondary";
values.wkRepeatTile.onchange();
renderWorldKitEditor();
if(!values.wkTileWrapPreview.style.backgroundImage.includes("two")) throw Error("secondary");
selectedKit=null;
renderWorldKitEditor();
if(values.wkTileWrapPreview.style.backgroundImage) throw Error("stale");
"""
        subprocess.run(["node","-e",probe],check=True,timeout=10)
