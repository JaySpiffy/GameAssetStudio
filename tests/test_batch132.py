"""Offline regressions for the second 1.3.1 dogfood review."""
import json
import hashlib

import numpy as np
from PIL import Image, ImageDraw
import pytest

from scripts import generate_audio_kit, generate_vfx_kit, studio
from studio_runtime import (audio_post, audio_qa, birefnet_cutout, directional_character,
                            export_formats, material_maps, model_ledger, pack_spritesheet,
                            style_guide, vfx_kit, visual_review, world_kit_exporters)


def sprite(colour="orange"):
    im = Image.new("RGBA", (96, 96))
    ImageDraw.Draw(im).rectangle((12, 4, 46, 92), fill=colour)
    ImageDraw.Draw(im).rectangle((47, 5, 64, 23), fill=colour)
    return im


def codes(review):
    assert all(f["reason"] and f["frame"] >= 0 for f in review["findings"])
    return {f["code"] for f in review["findings"]}


def test_technical_score_is_not_a_review():
    result = visual_review.attach(dict(qa_score=100, qa_flags=[], qa_grade="A"),
                                  visual_review.still(sprite(), "character"))
    assert result["technical_checks"]["score"] == 100 and result["qa_score"] is None
    assert result["visual_review"]["status"] == "pending"


def test_requested_view_and_material():
    ref = sprite()
    ref.info["source"] = "actor_r_original.png"
    assert "facing_mismatch" in codes(visual_review.still(ref, "left view", ref))
    assert "facing_mismatch" not in codes(visual_review.still(ref.transpose(Image.Transpose.FLIP_LEFT_RIGHT), "left view", ref))
    issues = codes(visual_review.still(sprite("purple"), "portrait", ref))
    assert {"portrait_framing", "colour_drift"} <= issues


def test_cutout_and_background():
    im = Image.new("RGBA", (96, 96), "white")
    ImageDraw.Draw(im).rectangle((5, 5, 90, 90), fill="black")
    assert "background_rectangle" in codes(visual_review.still(im, "actor"))
    assert not codes(visual_review.still(im, "poster", full_bleed=True))
    sticker = sprite("white")
    ImageDraw.Draw(sticker).rectangle((14, 6, 43, 90), fill="black")
    assert "white_outline" in codes(visual_review.still(sticker, "actor"))


def test_anchor_local_colour_and_revision(tmp_path):
    p = tmp_path / "source.png"
    sprite().save(p)
    fn = style_guide.reference_edit_prompt
    assert "orange" in fn("same front view", p, "human")
    assert "boots" not in fn("portrait, large boots", p)
    assert "only the requested" in fn("repaint belt", p)
    assert "components" in fn("rotate", p, "creature")


@pytest.mark.parametrize("name", ["tap", "lift", "press", "hurt", "land"])
def test_frozen_action(name):
    assert "weak_action" in codes(visual_review.motion([sprite()]*7, name))
    assert not codes(visual_review.motion([sprite()]*7, "idle"))


def test_pose_constraints_and_contact():
    change = directional_character.action_endpoint
    assert change("transition_one_way", "feet touch down", True)[1]
    assert not change("attack", "reach", True, True)[1]
    assert pack_spritesheet.contact_samples(list(range(25)), 8, 2)[2] == 12
    f = sprite()
    moved = Image.new("RGBA", f.size)
    moved.paste(f, (2, 1))
    pinned, shifts = pack_spritesheet.pin_planted_feet([f, moved])
    assert shifts[-1] == [-2, -1] and pinned[1].tobytes() == f.tobytes()


def test_literal_objects():
    assert "cap" not in style_guide.surface_brief("terracotta clay cap")
    assert "pool" not in style_guide.surface_brief("ripples in pool")
    assert "teapot" not in style_guide.construction_brief("beetle automaton, domed teapot shell")
    assert style_guide.construction_brief("teapot") == "teapot"


def test_vfx_failure(tmp_path, monkeypatch):
    kits = {k: {"id": k, "status": "queued", "project_id": "demo"} for k in ["a", "b", "c"]}
    kits["c"]["status"] = "ready"
    specs = [{"kit_id": k, "seed": 19} for k in kits]
    monkeypatch.setattr(vfx_kit, "get_vfx_kit", lambda _, k: kits[k])
    monkeypatch.setattr(vfx_kit, "save_vfx_kit_raw", lambda _, k: k)
    monkeypatch.setenv("STUDIO_BIREFNET_DEVICE", "cpu")
    def low():
        raise RuntimeError("8 GiB")
    monkeypatch.setattr(birefnet_cutout, "_check_cpu_headroom", low)
    with pytest.raises(RuntimeError, match="8 GiB"):
        generate_vfx_kit.run_batch_generation(specs)
    assert [k["status"] for k in kits.values()] == ["failed", "failed", "ready"]
    assert list(vfx_kit.retry_specs(tmp_path, specs[1:], "demo")) == ["b"]
    assert kits["b"]["retry_settings"]["seed"] == 19
    with pytest.raises(ValueError):
        vfx_kit.retry_specs(tmp_path, specs, "other")


def test_stable_sfx_and_warning(tmp_path):
    fn = generate_audio_kit.effect_seed
    assert fn(4201, "S_jump") == fn(4201, "s_jump") != fn(4201, "s_hit")
    a = audio_post.synthesize_procedural_sfx("cloth swoosh jump", duration_s=.28, seed=4401)
    b = audio_post.synthesize_procedural_sfx("crack hit", duration_s=.26, seed=4401)
    p = audio_post.write_wav(tmp_path/"a.wav", a)
    q = audio_post.write_wav(tmp_path/"b.wav", b)
    assert not audio_qa.duplicate_warnings([("jump", p), ("hit", q)])
    assert audio_qa.duplicate_warnings([("jump", p), ("copy", p)])


def test_blob(tmp_path):
    atlas = Image.new("RGBA", (128*8, 128*6), "black")
    x, y = world_kit_exporters.world_kit.BLOB_47_COORDS[124]
    atlas.paste((0,0,0,0), (128*x, 128*y, 128*x+128, 128*y+13))
    atlas.save(tmp_path/"tiles.png")
    bounds = world_kit_exporters.blob_bounds(tmp_path/"tiles.png", 128)
    assert len(bounds) == 47 and bounds[124][1] == 13
    tres = world_kit_exporters.build_godot_tileset_tres("res://demo", 128, perspective="side_scroller", has_blob=True, painted_bounds=bounds)
    assert f"{x}:{y}/0/physics_layer_0/polygon_0/points = PackedVector2Array(-64, -51," in tres


def test_timebase():
    fr = dict(duration=.85, duration_ms=48)
    assert export_formats.resolve_frame_duration_ms(fr, 18) == pytest.approx(850/18)
    assert export_formats.resolve_godot_frame_duration(fr, 18) == pytest.approx(.85)
    assert sum(pack_spritesheet.gif_delays([1000/12]*16)) == 1330


def test_light_and_shadow():
    for noun in ["straw", "unlit plinth", "wicker basket"]:
        assert material_maps.non_emissive_brief(noun)
    assert not material_maps.non_emissive_brief("luminous plinth")
    im = Image.new("RGBA", (16, 16), "white")
    ImageDraw.Draw(im).rectangle((3, 6, 12, 9), fill="black")
    assert studio.neutralize_shadow_matte(im).getbbox() == (3, 6, 13, 10)


def test_ledger_does_not_list_unused_or_fake_hashes(tmp_path):
    graph = {"1": {"inputs": {"unet_name": "used.gguf"}}, "2": {"inputs": {"vae_name": "unused.pt"}},
             "3": {"inputs": {"model": ["1", 0]}}}
    with model_ledger.collecting():
        model_ledger.capture({"outputs": {"3": {}}, "prompt": [1, "id", graph]}, "id")
        models = model_ledger.report(tmp_path)["models"]
        assert len(models) == 1 and models[0]["sha256"] is None
        (tmp_path/"diffusion_models").mkdir()
        (tmp_path/"diffusion_models/used.gguf").write_bytes(b"fixture")
        data = model_ledger.report(tmp_path)
        assert data["models"][0]["sha256"] == hashlib.sha256(b"fixture").hexdigest()
        (tmp_path/"batch_summary.json").write_text(json.dumps(dict(model_ledger=data)))
        assert model_ledger.for_export(tmp_path) == data
    assert not model_ledger.report(tmp_path)["models"]


def test_pigment_revision_preserves_shape():
    orig = Image.new("RGBA", (100, 100), "black")
    orig.paste("red", (30, 10, 72, 40))
    orig.paste("red", (75, 70, 85, 80))
    suggested = orig.copy()
    suggested.paste("cyan", (30, 10, 72, 40))
    suggested.paste("white", (0, 65, 30, 77))
    result = style_guide.limit_colour_revision(orig, suggested)
    assert result.getpixel((1, 66)) == orig.getpixel((1, 66))
    assert result.getpixel((42, 17))[1] > 180
    assert result.getpixel((80, 75)) == orig.getpixel((80, 75))
    assert result.getchannel("A").tobytes() == orig.getchannel("A").tobytes()


@pytest.mark.asyncio
async def test_export_override_and_counter(monkeypatch, tmp_path):
    from aiohttp.test_utils import TestClient, TestServer
    from studio_ui import server
    jobs = tmp_path/"jobs"
    jobs.mkdir()
    monkeypatch.setattr(server, "JOBS_ROOT", jobs)
    monkeypatch.setattr(server, "QUEUE_FILE", jobs/"_queue.json")
    state = server.StudioState()
    state.queue_paused = True

    async def record_only(**kwargs):
        return {"queue_status": "queued", "queue_position": 1}

    monkeypatch.setattr(state, "enqueue_batch_job", record_only)
    async with TestClient(TestServer(server.build_app(state))) as client:
        body = dict(promptsText="shards: pottery\ncrate: wood",
                    profile="arcade_fighter_sprite.json", export_sizes={"shards":256})
        result = await client.post("/api/run/stills", json=body)
        assert result.status == 200, await result.text()
        manifest = json.loads(next(jobs.glob("*/manifest.json")).read_text())
        assert manifest["stills"][0]["exportSize"] == 256
        assert "exportSize" not in manifest["stills"][1]
    state.job.update(kind="audio_kit", items_total=14, items_done=0, started_at=1, running=True)
    async def ignore(*args):
        pass
    monkeypatch.setattr(state, "broadcast", ignore)
    monkeypatch.setattr(server, "_scan_job_assets_sync", lambda _: {"assets":[]})
    monkeypatch.setattr(server, "_list_jobs_sync", lambda: [])
    monkeypatch.setattr(server.audio_kit, "list_audio_kits", lambda *_: [])
    await state._finalize_monitored_job("dev_131_test", 0, [])
    assert state.job["items_done"] == 14


def test_no_drift_for_more_of_same_coat():
    front, back = sprite("black"), sprite("black")
    front.paste("orange", (12, 30, 47, 49))
    back.paste("orange", (12, 30, 47, 87))
    assert "colour_drift" not in codes(visual_review.still(back, "rear view", front))


def test_sky_export_checked(tmp_path, monkeypatch):
    from studio_ui import server
    sky = tmp_path / "sky.png"
    im = Image.new("RGB", (256, 128), "navy")
    im.paste("orange", (175, 0, 256, 128))
    im.save(sky)
    monkeypatch.setattr(server, "_safe_job_file", lambda *args: sky)
    asset = dict(id="still:bg_sky", kind="still", name="bg_sky", asset_category="world_backdrop", file=sky.name)
    exported = server._populate_pack_items([("dev_131", tmp_path, asset)], tmp_path/"test",
                                          "res://test", False, False, pixel_crisp=False)[0][0]
    assert not exported["seamless_horizontal"]
    assert exported["model_ledger"]["source"] == "unavailable"


def test_rigid_anchor_inventory(tmp_path):
    p = tmp_path / "source.png"
    sprite().save(p)
    pr = style_guide.reference_edit_prompt("Rotate same character to front view.", p, "environment",
         "Facing right. Walking furnace with two feet and three vents. White background.")
    assert "two feet and three vents" in pr
    assert "Facing right" not in pr and "character" not in pr


def test_moving_landing_can_still_lack_compression():
    a = sprite()
    b = a.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    b.paste("orange", (60, 80, 78, 96))
    result = visual_review.motion([a, b, a], "landing")
    assert {"landing_compression", "landing_floor_edge"} <= codes(result)
    assert "landing_floor_edge" not in codes(visual_review.motion([a, b, a], "idle"))


def test_window_glow_excludes_broad_plinth():
    emission = Image.new("RGB", (96, 96))
    emission.paste("orange", (40, 24, 56, 69))
    emission.paste("orange", (7, 76, 90, 91))
    result = material_maps.remove_base_reflection(emission, Image.new("RGBA", emission.size, "white"))
    assert result.getbbox() == (40, 24, 56, 69)


def test_all_catalog_entries_have_readme_family_declarations(tmp_path):
    from studio_runtime.model_integrity import _MODEL_PINS
    assert len(model_ledger._PINS) == len(_MODEL_PINS)
    for name, (url, _, _) in model_ledger._PINS.items():
        expected = ("MiniMax H3 Community License" if "/MiniMax-H3/" in url else
                    "MIT" if name == "BiRefNet-general-epoch_244.onnx" else "Apache-2.0")
        record = model_ledger.describe(tmp_path, "unet_name", name, [])
        assert record["declared_license"] == expected, name
        assert record["license_source"] == "Studio README"
        assert record["license_scope"] == "model family"
    assert model_ledger.describe(tmp_path, "unet_name", "qwen_image_unknown.pt", [])["declared_license"] is None
    model = tmp_path / "vae" / "flux2-vae.safetensors"
    model.parent.mkdir()
    model.write_bytes(b"wrong")
    assert model_ledger.describe(tmp_path, "vae_name", model.name, [])["declared_license"] is None


@pytest.mark.parametrize("issue", [None, "weak_action", "colour_drift", "facing_mismatch"])
@pytest.mark.parametrize("score", [0, 95, 100])
def test_unapproved_visual_results_never_expose_combined_score(issue, score):
    review = visual_review.review([], [(1, issue, "review needed")] if issue else [])
    result = visual_review.attach(dict(qa_score=score, qa_flags=[], qa_grade="pass"), review)
    assert result["qa_score"] is None
    assert result["technical_checks"]["score"] == score


def test_windows_guard_in_packaged_tree(tmp_path):
    import os
    import shutil
    import subprocess
    from pathlib import Path
    if os.name != "nt":
        pytest.skip("Windows entry points")
    guard = Path(__file__).resolve().parents[1] / "scripts/check-studio-owner.cmd"
    root = tmp_path / "Mixed CASE studio"
    root.mkdir()
    shutil.copy2(guard, root)
    (root/"docker.cmd").write_text(
        "@echo off\nif defined FAIL_OWNER exit /b 1\n"
        "echo game-asset-studio-ui:%FOLDER%\nexit /b 0\n")
    for folder, failure, expected in [(str(root).swapcase(), "", 0), ("", "", 1),
                                      (str(root.parent), "", 1), (str(root), "yes", 1)]:
        env = dict(os.environ, PATH=str(root)+os.pathsep+os.environ["SystemRoot"]+r"\System32",
                   FOLDER=folder, FAIL_OWNER=failure, DOCKER_HOST="tcp://127.0.0.1:1")
        proc = subprocess.run(["cmd.exe", "/d", "/c", "check-studio-owner.cmd"],
                              cwd=root, env=env, capture_output=True, text=True, timeout=10)
        assert proc.returncode == expected, (folder, proc.stdout, proc.stderr)


def test_godot_first_sync_reimports_new_files(tmp_path):
    """Run immediately after writing a new texture, before the editor indexes it."""
    import os
    from pathlib import Path
    import shutil
    import subprocess

    exe = os.environ.get("GODOT_BIN") or shutil.which("godot")
    if not exe:
        pytest.skip("Set GODOT_BIN for the headless editor smoke test")
    addon = tmp_path / "addons/smoke"
    addon.mkdir(parents=True)
    src = Path(__file__).resolve().parents[1] / "integrations/godot4/addons/game_asset_studio_sync"
    shutil.copyfile(src / "studio_sync_dock.gd", addon / "dock.gd")
    (tmp_path / "project.godot").write_text(
        'config_version=5\n[editor_plugins]\nenabled=PackedStringArray("res://addons/smoke/plugin.cfg")\n')
    (addon / "plugin.cfg").write_text(
        '[plugin]\nname="Smoke"\ndescription="Test"\nauthor="Test"\nversion="1"\nscript="run.gd"\n')
    (addon / "run.gd").write_text("""@tool
extends EditorPlugin
func _enter_tree():
    call_deferred("check")
func check():
    var dock = preload("dock.gd").new()
    dock.setup(get_editor_interface())
    add_child(dock)
    dock._url_edit.text = "http://127.0.0.1:9"
    await get_tree().create_timer(1.0).timeout
    var img = Image.create(32, 32, false, Image.FORMAT_RGBA8)
    img.fill(Color.ORANGE)
    img.save_png("res://valid.png")
    var good = await dock._trigger_rescan(["res://valid.png"])
    var f = FileAccess.open("res://broken.png", FileAccess.WRITE)
    f.store_string("corrupt")
    f.close()
    var bad = await dock._trigger_rescan(["res://broken.png"])
    print("SYNC_ERRORS valid=", good, " broken=", bad)
    get_tree().quit()
""")
    env = dict(os.environ, APPDATA=str(tmp_path / ".data"), LOCALAPPDATA=str(tmp_path / ".local"))
    run = subprocess.run([exe, "--headless", "--editor", "--path", str(tmp_path),
                          "--audio-driver", "Dummy", "--quit-after", "1800"],
                         env=env, capture_output=True, text=True, timeout=80)
    assert run.returncode == 0 and "SYNC_ERRORS valid=0 broken=1" in run.stdout, run.stdout + run.stderr


def test_cached_pose_penalty_stays_technical(tmp_path):
    from studio_runtime.asset_qa import run_job_qa_sync

    assets = []
    for name in ("hero_punch", "hero_kick"):
        sprite().save(tmp_path / (name + ".png"))
        assets.append(dict(name=name, id=name, kind="still", status="ready", file=name + ".png"))
    first = run_job_qa_sync(tmp_path, assets[1:])["assets"]["hero_kick"]
    score = first["technical_checks"]["score"]
    for _ in range(2):
        result = run_job_qa_sync(tmp_path, assets)["assets"]["hero_kick"]
        assert "pose_duplicate_collapse" in result["technical_checks"]["flags"]
        assert result["technical_checks"]["score"] == max(score - 24, 0)
        assert result["qa_score"] is None
