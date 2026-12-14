"""Run with GODOT_463 pointing to a Godot 4.6.3 console build. No project imports in place."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import wave
import zipfile

from PIL import Image
import pytest

from studio_runtime import animation_timeline as tl, export_formats as fmt, export_validator, world_kit_exporters as world
from studio_ui import server


def checked(command, cwd, marker=None):
    run = subprocess.run(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         encoding="utf8", errors="replace", timeout=90)
    if marker or "--import" in command:
        print(run.stdout)
    assert run.returncode == 0 and not re.search(r"(?im)\b(?:error|warning|failed)\b", run.stdout), run.stdout
    if marker:
        assert marker in run.stdout, run.stdout


def test_zero_exit_cannot_hide_errors(tmp_path):
    import sys
    with pytest.raises(AssertionError):
        checked([sys.executable, "-c", "print('SCRIPT ERROR: invalid call')"], tmp_path)


def godot(root, script):
    exe = os.environ.get("GODOT_463") or os.environ.get("GODOT_BIN") or shutil.which("godot")
    if not exe:
        pytest.skip("Set GODOT_463 for the engine integration suite")
    assert subprocess.check_output([exe, "--version"]).startswith(b"4.6.3.")
    (root / "project.godot").write_text('config_version=5\n[application]\nconfig/name="Animation checks"\n')
    (root / "probe.gd").write_text("""extends SceneTree
func _initialize():
    call_deferred("run")
func run():
""" + script + '    print("PROBE_COMPLETE")\n    quit(0)\n')
    args = [exe, "--headless", "--audio-driver", "Dummy", "--path", str(root)]
    checked(args + ["--import"], root)
    checked(args + ["--script", "res://probe.gd", "--quit-after", "200"], root, "PROBE_COMPLETE")


def test_four_sync_packs(tmp_path, monkeypatch):
    kit = tmp_path / "audio_kits" / "test"
    kit.mkdir(parents=True)
    with wave.open(str(kit / "zero.wav"), "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", ""))
        w.writeframes(bytes(8000))
    monkeypatch.setattr(tl.audio_kit, "get_audio_kit", lambda *a: dict(id="test", takes=[
        dict(take_id="t", wav_rel="zero.wav", engine="procedural", license_tier="cc0")]))
    monkeypatch.setattr(tl, "resolve_timeline_path", lambda *a: (None, dict(
        target_type="job_animation", source_id="job", item_id="clip", label="clip")))
    monkeypatch.setattr(tl, "get_timeline", lambda *a: dict(fps=10, loop=False, frame_durations={"0":1.5},
        boxes=[dict(frame_index=0, kind="hurtbox")], audio_cues=[dict(frame_index=0, audio_kit_id="test", take_id="t")]))
    root = tmp_path / "project"
    root.mkdir()
    for n in range(4):
        rec = tl.export_godot4_timeline_pack({}, {}, kit.parent, tmp_path/"packs",
                                            pack_name=f"sync{n}", godot_res_root=f"res://sync{n}")
        with zipfile.ZipFile(tmp_path/"packs"/(rec["pack_id"]+".zip")) as bundle:
            bundle.extractall(root/f"sync{n}")
            ledger = json.loads(bundle.read("animation_events.json"))["model_ledger"]
            assert ledger["source_jobs"] == ["job"] and ledger["audio_sources"][0]["take_id"] == "t"
    godot(root, '''    for i in range(4):
        var sp = AnimatedSprite2D.new()
        root.add_child(sp)
        sp.sprite_frames = SpriteFrames.new()
        var tex = GradientTexture2D.new()
        sp.sprite_frames.add_frame("default", tex)
        sp.sprite_frames.add_frame("default", tex)
        sp.play()
        var audio = AudioStreamPlayer2D.new()
        root.add_child(audio)
        var sync = load("res://sync%d/scripts/animation_audio_sync.gd" % i).new()
        sync.sprite_path = sp.get_path()
        sync.audio_player_path = audio.get_path()
        sync.max_polyphony = 1
        var hits = []
        sync.active_boxes_changed.connect(func(f, boxes): hits.append([f,boxes.size()]))
        root.add_child(sync)
        assert(hits == [[0,1]] and audio.playing and audio.stream != null)
        assert(sp.sprite_frames.get_frame_texture("default", 0) == tex)
        assert(sp.sprite_frames.get_frame_duration("default",0) == 1.5)
        sp.frame = 1
        assert(hits == [[0,1],[1,0]])
        sp.frame = 0
        assert(hits == [[0,1],[1,0],[0,1]])
        sp.sprite_frames.add_animation("switch")
        sp.sprite_frames.add_frame("switch", tex)
        sp.play("switch")
        await process_frame
        assert(hits == [[0,1],[1,0],[0,1],[0,1]])
        audio.stop()
        sync.queue_free()
        audio.queue_free()
        sp.queue_free()
        await process_frame
        print("sync ", i, " frame zero audio + boxes and duration OK")
    await create_timer(0.15).timeout
''')


def test_validator_matches_clip(tmp_path):
    p = tmp_path/"a.zip"
    with zipfile.ZipFile(p,"w") as z:
        z.writestr("a.tres", '[gd_resource type="SpriteFrames" format=3]\n[resource]\nanimations = [{"name": &"attack"}]\n')
        z.writestr("a.tscn", fmt.build_godot_animated_scene_tscn("tap","res://a.tres","kit_tap_attack",64,"center"))
    assert any("kit_tap_attack" in e for e in export_validator.validate_export_pack(p)["errors"])


def test_native_scenes(tmp_path, monkeypatch):
    native = os.environ.get("NATIVE_FIXTURE")
    jobs = tmp_path/"jobs"
    src = jobs/"hero"
    src.mkdir(parents=True)
    monkeypatch.setattr(server,"JOBS_ROOT",jobs)
    project = tmp_path/"project"
    pack = project/"cw"
    pack.mkdir(parents=True)
    if native:
        # Every distinct named take, including the rejected revisions.
        for collection in sorted(Path(native).glob("*/animations")):
            for f in collection.iterdir():
                if f.suffix in (".png",".json") and not (src/f.name).exists():
                    shutil.copyfile(f,src/f.name)
    for name in ("kit_tap_attack","kit_hurt","kit_idle_r2_idle") if not native else ():
        image = Image.new("RGBA",(128,64))
        for x in (0,64):
            bottom = (50 if x else 51) if name=="kit_idle_r2_idle" else 55
            image.paste("red",(x+5,12,x+45,bottom))
        image.save(src/f"{name}_sheet.png")
        meta=dict(name=name,anchor="rear-foot",fps=8,loop=True,cellWidth=64,cellHeight=64,
                  frames=[dict(index=i,x=i*64,y=0,w=64,h=64) for i in range(2)])
        (src/f"{name}_animation.json").write_text(json.dumps(meta))
    names = sorted(f.name[:-10] for f in src.glob("*_sheet.png"))
    assert len(names)>=2
    monkeypatch.setattr(server, "PACKS_ROOT", tmp_path/"packs")
    monkeypatch.setattr(server, "_scan_job_assets_sync", lambda jid: {"assets":[
        dict(id=n,name=n,kind="animation",status="ready") for n in names]})
    result = server._export_character_pack_sync("combined", [{"job_id":"hero"}],
        approved_only=False, godot_res_root="res://cw", include_aseprite=False, pixel_crisp=False)
    archive = server.PACKS_ROOT/(result["pack_id"]+".zip")
    validation = export_validator.validate_export_pack(archive)
    assert validation["valid"], validation["errors"]
    assert result["clip_names"] == names
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(pack)
    scenes=["res://"+s.relative_to(project).as_posix() for s in sorted(pack.rglob("*.tscn"))]
    assert len(scenes)==len(names)+1
    godot(project, '''    var live = []
    var moved = {}
    for path in %s:
        var sp = load(path).instantiate()
        root.add_child(sp)
        assert(sp.animation == StringName(sp.autoplay) and sp.sprite_frames.has_animation(sp.animation))
        assert(sp.is_playing())
        if sp.sprite_frames.has_animation("kit_idle_r2_idle"):
            var idle = "kit_idle_r2_idle"
            var gaps = []
            for i in range(sp.sprite_frames.get_frame_count(idle)):
                var atlas = sp.sprite_frames.get_frame_texture(idle, i)
                var image = atlas.get_image()
                var base = 0
                for y in range(image.get_height()-1,-1,-1):
                    for x in range(image.get_width()):
                        if image.get_pixel(x,y).a >= 0.5:
                            base = y + 1
                            break
                    if base > 0:
                        break
                assert(base > 0)
                gaps.append(atlas.get_height()*0.5 - sp.offset.y - base - atlas.margin.position.y)
            print("Idle painted boot gaps ",path," ",gaps)
            assert(gaps.min() == 0 and gaps.max() == 0)
        live.append(sp)
        sp.frame_changed.connect(func(): moved[path] = true)
        print("autoplay ",path," ",sp.animation)
    for i in range(140):
        await process_frame
        if moved.size() == live.size():
            break
    assert(moved.size() == live.size())
    print("advanced ",moved.size()," of ",live.size())
''' % json.dumps(scenes))
    if not native:
        for path in pack.rglob("*.tscn"):
            expected = -19 if path.stem == "kit_idle_r2_idle" else -23
            assert f"offset = Vector2(0, {expected})" in path.read_text()


def test_painted_contact(tmp_path,monkeypatch):
    native = os.environ.get("NATIVE_FIXTURE")
    src = tmp_path/"jobs"/"hero"
    src.mkdir(parents=True)
    monkeypatch.setattr(server,"JOBS_ROOT",src.parent)
    project = tmp_path/"project"
    tiles = project/"textures/tiles"
    tiles.mkdir(parents=True)
    if native:
        shutil.copyfile(Path(native)/"anchor_pack/sprites/kit_right.png",src/"hero.png")
        for f in (Path(native)/"spillway_pack/textures/tiles").glob("*.png"):
            shutil.copyfile(f,tiles/f.name)
    else:
        im = Image.new("RGBA",(512,512))
        im.paste("red",(180,26,328,486))
        im.save(src/"hero.png")
        for file,n in [("atlas_autotile",4),("tile_primary",1),("tile_secondary",1)]:
            Image.new("RGBA",(128*n,128*n),"black").save(tiles/(file+".png"))
        im = Image.new("RGBA",(1024,768),"black")
        im.paste((0,0,0,28),(256,128,384,144))
        im.save(tiles/"atlas_blob.png")
    server._populate_pack_items([("hero",src,dict(name="hero",kind="still",id="hero",file="hero.png"))],
        project/"actor","res://actor",True,False,pixel_crisp=False)
    bounds=world.blob_bounds(tiles/"atlas_blob.png",128)
    (project/"tiles.tres").write_text(world.build_godot_tileset_tres("res:/",128,has_blob=True,
        perspective="side_scroller",painted_bounds=bounds))
    godot(project, '''    var ts = load("res://tiles.tres")
    var sp = load("res://actor/godot/scenes/hero.tscn").instantiate()
    root.add_child(sp)
    var hero = sp.texture.get_image()
    var bottom = 0
    for y in range(hero.get_height()):
        for x in range(hero.get_width()):
            if hero.get_pixel(x,y).a >= 0.5:
                bottom = y+1
                break
    var tex = ts.get_source(2).texture.get_image()
    for uv in [Vector2i(2,1), Vector2i(7,3), Vector2i(3,3)]:
        var painted = 128
        for y in range(128):
            for x in [64]:
                if tex.get_pixel(uv.x*128+x,uv.y*128+y).a >= 0.5:
                    painted = min(painted,y)
                    break
        var data = ts.get_source(2).get_tile_data(uv,0)
        var top = 128.0
        for point in data.get_collision_polygon_points(0,0):
            top = min(top,64+point.y)
        var gap = painted-top-(bottom+sp.offset.y-hero.get_height()*0.5)
        print("tile ",uv," paint ",painted," top ",top," boot ",bottom," offset ",sp.offset.y," gap ",gap)
        assert(gap == 0)

        var layer = TileMapLayer.new()
        layer.tile_set = ts
        root.add_child(layer)
        for n in range(5):
            layer.set_cell(Vector2i(n,6), 2, uv, 0)
        var body = CharacterBody2D.new()
        var col = CollisionShape2D.new()
        var shape = RectangleShape2D.new()
        shape.size = Vector2(24, 80)
        col.shape = shape
        col.position = Vector2(0, -40)
        body.add_child(col)
        root.add_child(body)
        sp.reparent(body, false)
        body.position = Vector2(192,730)
        await physics_frame
        for step in range(24):
            await physics_frame
            body.velocity = Vector2(0, 500)
            body.move_and_slide()
            if body.is_on_floor():
                break
        assert(body.is_on_floor())
        var world_boot = sp.global_position.y + sp.offset.y - 256 + bottom
        var world_paint = layer.map_to_local(Vector2i(1,6)).y - 64 + painted
        var measured = world_paint - world_boot
        print("collision ",uv," grounded ",body.is_on_floor()," paint_y ",world_paint," boot_y ", world_boot," subpixel_gap ",measured," visible_gap_px ", roundi(measured))
        assert(abs(measured)<0.1)
        sp.reparent(root,false)
        layer.queue_free()
        body.queue_free()
        await physics_frame
''')
