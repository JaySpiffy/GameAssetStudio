"""The exported maps must be the artist's saved revision, including an erased glow."""
import hashlib
import json
from zipfile import ZipFile

from PIL import Image, ImageDraw
import pytest

from studio_runtime import material_maps as maps


@pytest.fixture
def painted(tmp_path):
    roots = {"jobs_root": tmp_path/"jobs", "packs_root": tmp_path/"packs"}
    job = roots["jobs_root"]/"20990101_000010_lantern"
    job.mkdir(parents=True)
    image = job/"lantern_concept_nvfp4_s1_rgba_128.png"
    im = Image.new("RGBA", (128,128), "#302020")
    ImageDraw.Draw(im).rectangle((52,52,76,76), fill="#fff376")
    im.save(image)
    target = dict(target_type="job_still", source_id=job.name, item_id="still:lantern")
    maps.generate_material_maps(roots,target,params={"emissive_mode":"luminance"})
    folder = next((job/"_materials").iterdir())
    for channel,mode in (("height","paint"), ("emissive","erase")):
        maps.apply_material_brush_strokes(roots,target,channel=channel,
            strokes=[dict(x=.5,y=.5,radius=.18,hardness=1,mode=mode)])
    expected = {k:(folder/(k+".png")).read_bytes() for k in ("normal","emissive")}
    assert Image.open(folder/"emissive.png").getpixel((64,64))==(0,0,0)
    return roots,target,image,folder,expected


@pytest.mark.parametrize("engine",["godot4","unity"])
@pytest.mark.parametrize("bundle",[True,False])
def test_workbench_saved_pack_maps(painted,monkeypatch,engine,bundle):
    from studio_ui import server
    roots,target,image,folder,expected = painted
    if bundle:
        result = maps.export_material_bundle(roots,roots["packs_root"],target,target_engine=engine)
    else:
        monkeypatch.setattr(server,"JOBS_ROOT",roots["jobs_root"])
        monkeypatch.setattr(server,"PACKS_ROOT",roots["packs_root"])
        result = server._export_pack_sync(target["source_id"],None,"test",
            include_godot=engine=="godot4",include_unity=engine=="unity")
    with ZipFile(roots["packs_root"]/(result["pack_id"]+".zip")) as z:
        for key,data in expected.items():
            files=[p for p in z.namelist() if p.lower().endswith("_"+key+".png")
                   and p.startswith("unity/")== (engine=="unity")]
            assert files and all(z.read(p)==data for p in files)
            assert (folder/(key+".png")).read_bytes()==data
        rec = json.loads(z.read("materials_manifest.json" if bundle else "pack_manifest.json"))
        if not bundle:
            rec = rec["sprites"][0]
        if not bundle and engine=="unity":
            meta=z.read(next(p for p in z.namelist() if p.endswith("/lantern.png.meta"))).decode()
            assert "    secondaryTextures:" in meta and "_NormalMap" in meta and "_EmissiveTex" in meta
        if not bundle and engine=="godot4":
            scene=z.read(rec["godot_scene"]).decode()
            assert "CanvasTexture" in scene and "lantern_emissive.png" in scene
        edit = rec["model_ledger"]["lineage"][-1]
        assert edit["action"]=="workbench_material_maps"
        assert edit["source_sha256"]==hashlib.sha256(image.read_bytes()).hexdigest()
        assert set(edit["painted_channels"])=={"height","emissive"}
        for k,data in expected.items():
            assert edit["map_sha256"][k]==hashlib.sha256(data).hexdigest()


def test_new_diffuse_never_inherits_saved_maps(painted):
    roots,target,image,folder,expected = painted
    Image.new("RGBA",(128,128),"black").save(image)
    result=maps.export_material_bundle(roots,roots["packs_root"],target,target_engine="godot4")
    with ZipFile(roots["packs_root"]/(result["pack_id"]+".zip")) as z:
        rec=json.loads(z.read("materials_manifest.json"))
        assert "emissive" not in rec["textures"]
        assert z.read(rec["textures"]["normal"])!=expected["normal"]
        assert not rec["model_ledger"].get("lineage")
    assert (folder/"normal.png").read_bytes()==expected["normal"]
