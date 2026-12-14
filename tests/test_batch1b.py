"""CPU-only Godot retarget contracts. All rasters and text resources are synthetic."""
import json
from pathlib import Path

from PIL import Image
import pytest

from studio_runtime import camera


NEGATIVES = {
    "topdown_34_prop_sprite": "isometric, diamond projection, 45-degree diagonal base, rotated furniture, yaw, visible side panels, cast shadow, low camera angle, eye-level view",
    "sideview_prop_sprite": "isometric, 3/4 view, visible top surface, tilted perspective, aerial view, cast shadow",
    "isometric_prop_sprite": "flat front view, 90-degree overhead, perspective vanishing point, horizon, cast shadow",
    "overhead_90_character": "side view, 3/4 view, front elevation, isometric, standing profile, pedestal, cast shadow",
    "character_portrait": "full body, waist-down, legs, feet, miniature figure, diorama, cast shadow"
}


@pytest.mark.parametrize("name", NEGATIVES)
def test_profile_contract(name):
    profile = json.loads((Path(__file__).resolve().parents[1]/"profiles"/(name+".json")).read_bytes())
    prefix, lock = profile["stylePrefix"], profile["cameraLock"]
    assert prefix.startswith(lock) and prefix.endswith(":")
    assert "uniform solid #1B1E24 flat matte background" in prefix
    assert not set(NEGATIVES[name].split(", ")) - set(profile["negativePrompt"].split(", "))
    assert profile["exportSize"] == (256 if name.endswith("prop_sprite") else 512)
    assert "smooth" not in prefix.lower()
    if name == "sideview_prop_sprite":
        assert "smooth" not in profile["description"].lower()
        assert "Single freestanding 2D game environment prop" in prefix
    text = camera.protect("bold ink. " + lock + ", a moth", profile, lock)
    assert text.startswith(lock) and text.count(lock)==1


def test_override_negatives():
    p = json.loads((Path(__file__).resolve().parents[1]/"profiles/sideview_prop_sprite.json").read_bytes())
    lock = camera.resolve(p, {"camera_angle":"isometric"})
    assert "isometric" not in camera.negatives(p, lock)
    assert "isometric" in camera.negatives(p, p["cameraLock"])
    assert "cast shadow" in camera.negatives(p, lock)


def fixture(tmp_path):
    project, src = tmp_path/"game", tmp_path/"pack"
    project.mkdir()
    src.mkdir()
    Image.new("RGBA",(24,8),"green").save(project/"unit.png")
    im = Image.new("RGBA",(8,8))
    im.paste("red",(1,1,4,7))
    im.save(src/"walk.png")
    equip = Image.new("RGBA",(24,16))
    equip.paste("blue",(2,1,4,6))
    equip.paste("blue",(10,9,12,14))
    equip.save(project/"tool.png")
    spec = dict(targets=[
        dict(kind="sheet", path="unit.png", cell=[8,8], grid=[3,1], sole_y=6, entries=[
            dict(state="walk_e", source="walk.png", targets=[0]),
            dict(state="walk_w", source="walk.png", targets=[1], mirror=True),
            dict(state="hurt", targets=[2])]),
        dict(kind="overlay", path="tool.png", body="unit.png", layers=2, source="walk.png")
    ])
    return project,src,spec


def test_retarget_and_dry_run(tmp_path):
    from studio_runtime.godot_retarget import run
    project,src,spec=fixture(tmp_path)
    before=(project/"unit.png").read_bytes()
    (project/"x.tscn").write_text('[gd_scene format=3]\n[ext_resource path="res://a.gd" type="Script" id="1"]')
    (project/"a.gd").write_text("invalid script - must not run")
    spec["resources"]=["x.tscn"]
    dry=run(project,src,spec,tmp_path/"dry",dry_run=True)
    assert {p.name for p in (tmp_path/"dry").iterdir()}=={"mapping.json","mapping.md"}
    out=tmp_path/"out"
    r=run(project,src,spec,out)
    assert r["targets"]==dry["targets"] and not r["complete"]
    assert (project/"unit.png").read_bytes()==before
    with Image.open(out/"textures/unit.png") as im:
        assert im.crop((0,0,8,8)).getbbox()==(1,0,4,6)
        assert im.crop((8,0,16,8)).getbbox()==(4,0,7,6)
        assert im.crop((16,0,24,8)).getbbox()
    assert "hurt" in str(r["missing"])
    with Image.open(out/"textures/tool.png") as im:
        assert im.crop((0,0,24,8)).getbbox()==(2,1,4,6)
        assert im.crop((0,8,24,16)).getbbox()==(10,1,12,6)
    assert r["targets"][1]["cells"][1]["body_frame"]==1
    with pytest.raises(FileExistsError):
        run(project,src,spec,out)


@pytest.mark.parametrize("case",["escape","bad_grid","collision","invalid_cell","outside","bad_layer","script"])
def test_retarget_rejects(tmp_path,case):
    from studio_runtime.godot_retarget import run
    project,src,spec=fixture(tmp_path)
    actor,overlay=spec["targets"]
    if case=="escape": actor["entries"][0]["source"]="../game/unit.png"
    if case=="bad_grid": actor["grid"]=[1,1]
    if case=="collision": actor["entries"][1]["targets"]=[0]
    if case=="invalid_cell": actor["entries"][0]["frames"]=[-1]
    if case=="outside": actor["path"]="res://../unit.png"
    if case=="bad_layer": overlay["layers"]=3
    if case=="script": spec["resources"]=["script.gd"]
    with pytest.raises(ValueError):
        run(project,src,spec,tmp_path/"out")
    assert not (tmp_path/"out").exists()


def test_atlas_patch_and_canvas(tmp_path):
    from studio_runtime.godot_retarget import run
    project,src,spec=fixture(tmp_path)
    scene=project/"tiles.tres"
    scene.write_text('[gd_resource type="TileSet" format=3]\n[ext_resource type="Texture2D" path="res://unit.png" id="a"]\n'
        '[sub_resource type="TileSetAtlasSource" id="t"]\ntexture = ExtResource("a")\ntexture_region_size = Vector2i(8, 8)\n'
        '1:0/0 = 0\n1:0/0/terrain = 2\n1:0/0/physics_layer_0/polygon_0/points = PackedVector2Array(0,0,1,0,1,1)\n'
        '[resource]\nsources/17 = SubResource("t")\n')
    before=scene.read_bytes()
    for name in ("frame","diffuse","normal","glow"):
        Image.new("RGBA",(24,8),"white").save(project/(name+".png"))
    Image.new("RGBA",(8,8),"red").save(src/"red.png")
    spec=dict(resources=["tiles.tres"],targets=[
        dict(kind="atlas",path="unit.png",source_id=17,regions=[dict(coord=[1,0],source="red.png")]),
        dict(kind="patch",path="frame.png",source="red.png",margins=[2,2,2,2],
             draw_center=False,preview=[40,12],text_color="#FF0000"),
        dict(kind="light",path="diffuse.png",normal_path="normal.png",emissive_path="glow.png",
             cell=[8,8],grid=[3,1],frames=[0,0,0],source="walk.png",normal="red.png",emissive="walk.png")])
    out=tmp_path/"out"
    r=run(project,src,spec,out)
    assert before==scene.read_bytes() and not list(out.rglob("*.tres"))
    atlas,patch,light=r["targets"]
    assert atlas["source_id"]==17 and "polygon" in str(r["resources"])
    with Image.open(out/"textures/unit.png") as im:
        assert im.getpixel((10,1))[0]==255 and im.getpixel((1,1))[0]==0
    assert patch["occluded_px"]==[0,0,0] and len(list((out/"previews").glob("*.png")))==3
    assert patch["contrast"]<4.5
    assert len(light["cells"])==3 and len(light["outputs"])==3
    spec["targets"][1]["draw_center"]=True
    assert run(project,src,spec,tmp_path/"check",dry_run=True)["targets"][1]["occluded_px"][2]>0
    spec["targets"][0]["regions"][0]["coord"]=[0,0]
    with pytest.raises(ValueError,match="coordinate"):
        run(project,src,spec,tmp_path/"invalid")


def test_mcp_retarget(monkeypatch):
    from studio_mcp import server
    tool=next(t for t in server.TOOLS if t["name"]=="export_pack")
    assert "godot_layout" in tool["inputSchema"]["properties"]
    monkeypatch.setattr(server,"_http_json",lambda path,method,body:(path,body))
    endpoint,body=server._handle_tool_call("export_pack",dict(job_id="test",godot_layout={"target_id":"hero"}))
    assert endpoint=="/api/packs/retarget" and body["job_id"]=="test" and body["dry_run"]


def test_staged_api(tmp_path, monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock
    from aiohttp.test_utils import make_mocked_request
    from studio_ui import server
    project, src, spec = fixture(tmp_path)
    output = tmp_path/"output"
    staged = output/"retarget_inputs"/"example"
    staged.parent.mkdir(parents=True)
    project.rename(staged)
    packs = output/"packs"
    packs.mkdir()
    src.rename(packs/"exported")
    monkeypatch.setattr(server, "OUTPUT_ROOT", output)
    monkeypatch.setattr(server, "PACKS_ROOT", packs)
    spec.update(target_id="example",source_kind="pack")
    body = dict(layout=spec,job_id="exported")
    monkeypatch.setattr(server, "_read_json_dict", AsyncMock(return_value=body))

    async def check():
        api = "/api/packs/retarget"
        req = make_mocked_request("POST",api)
        route = await server.build_app(server.StudioState()).router.resolve(req)
        data = json.loads((await route.handler(req)).text)
        assert data["report"]["dry_run"]
        dest = tmp_path/data["folder"]
        assert (dest/"mapping.json").is_file() and not (dest/"textures").exists()
        body["dry_run"] = False
        packed = json.loads((await route.handler(req)).text)
        assert (tmp_path/packed["folder"]/"textures/unit.png").exists()
        body["job_id"] = "../example"
        with pytest.raises(server.web.HTTPBadRequest):
            await route.handler(req)

    asyncio.run(check())


def test_declarative_bindings(tmp_path):
    from studio_runtime.godot_retarget import run
    project, src, spec = fixture(tmp_path)
    spec["resources"] = ["unit.tscn"]
    scene = project/"unit.tscn"
    scene.write_text('[gd_scene format=3]\n[ext_resource path="res://unit.png" id="a"]\n'
        '[sub_resource type="Animation" id="walk"]\nresource_name = "walk"\n'
        'tracks/0/path = NodePath("Sprite2D:frame")\ntracks/0/keys = {\n"values": [0, 1, 0]\n}\n'
        '[node name="Sprite2D" type="Sprite2D"]\ntexture = ExtResource("a")\nhframes = 3\n')
    r = run(project,src,spec,tmp_path/"report",dry_run=True)
    assert r["resources"][0]["frame_tracks"] == [dict(animation="walk",node="Sprite2D",values=[0,1,0])]
    scene.write_text(scene.read_text().replace("hframes = 3","hframes = 2"))
    with pytest.raises(ValueError,match="Sprite2D grid"):
        run(project,src,spec,tmp_path/"fail",dry_run=True)


def test_outfit_must_match_body_pose(tmp_path):
    from studio_runtime.godot_retarget import run
    from copy import deepcopy
    project, src, spec = fixture(tmp_path)
    outfit = deepcopy(spec["targets"][0])
    outfit.update(body="unit.png",path="outfit.png")
    (project/"outfit.png").write_bytes((project/"unit.png").read_bytes())
    spec["targets"].append(outfit)
    outfit["entries"][0]["mirror"] = True
    with pytest.raises(ValueError,match="Outfit timing"):
        run(project,src,spec,tmp_path/"invalid")
    outfit["entries"][0]["mirror"] = False
    assert len(run(project,src,spec,tmp_path/"valid")["targets"]) == 3


def test_short_loop_warns_without_retiming(tmp_path):
    from studio_runtime.godot_retarget import run
    project, src, _ = fixture(tmp_path)
    scene = project/"light.tscn"
    scene.write_text('[gd_scene format=3]\n[sub_resource type="Animation" id="glow"]\n'
        'resource_name = "glow"\nlength = 0.5333\nloop_mode = 1\n'
        'tracks/1/path = NodePath("Emissive:frame")\ntracks/1/keys = {\n'
        '"times": PackedFloat32Array(0, 0.25, 0.533333),\n"values": [0, 1, 2]\n}\n')
    original = scene.read_bytes()
    spec = dict(resources=["light.tscn"],targets=[])
    report = run(project,src,spec,tmp_path/"check",dry_run=True)
    assert any("Emissive" in w and "0.533333" in w and "0.5333" in w for w in report["warnings"])
    assert scene.read_bytes()==original
    scene.write_text(scene.read_text().replace("length = 0.5333","length = 0.65"))
    assert not run(project,src,spec,tmp_path/"again",dry_run=True)["warnings"]


@pytest.mark.parametrize("name,angle,phrase,bans", [
    ("topdown_34_prop_sprite","rpg_40","front-on 0-degree yaw, 40-degree downward RPG view, strictly two visible planes only",
     "3 visible faces, left side wall, right side wall, corner view"),
    ("overhead_90_character","overhead","90-degree straight-down bird's-eye view showing top of head or hat crown",
     "visible face, eyes, nose, mouth, chest, front torso, standing front view")
])
def test_camera_geometry(name, angle, phrase, bans):
    p=json.loads((Path(__file__).resolve().parents[1]/"profiles"/(name+".json")).read_bytes())
    assert p["stylePrefix"].startswith(phrase)
    assert p["noLightning"] and p["steps"]==20 and p["pixelArtGrid"]==0
    for choice in ("auto",angle):
        lock=camera.resolve(p,dict(camera_angle=choice))
        assert camera.protect("subject",p,lock).startswith(phrase)
        for ban in bans.split(", "):
            assert ban in p["cameraNegatives"] and ban in camera.negatives(p,lock).split(", ")
            assert ban not in camera.negatives(p,camera.resolve(p,{"camera_angle":"side"})).split(", ")


@pytest.mark.parametrize("doc",["SKILL.md","references/workflows.md","references/profiles_and_enums.md"])
def test_production_guide(doc):
    text=(Path(__file__).resolve().parents[1]/"skills/game-asset-studio"/doc).read_text(encoding="utf8")
    assert "Hard 2-retry cap" not in text
    for token in ("pbr20","768","pixel_art_grid=0","high20","keyframe_sprites","regenerate_direction",
                  "lightning8","fast8","fast_procedural","draft","reroll"):
        assert token in text, token
