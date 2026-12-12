"""Regression coverage for isolated rerolls and native walk endpoints."""
import json
from pathlib import Path

from PIL import Image, ImageDraw
import pytest

from scripts import generate_directional_character as gen, studio
from studio_runtime import directional_character as dc


def walk():
    return dict(start_path=Path("fox.png"), anim_mode="i2v", video_backend="wan2.2",
                motion_control="auto", loop=True, pingpong=False, anchor_walk_loop=True)


def test_recovery_only_flags_a_strongly_mirrored_asymmetric_pose():
    from studio_runtime.asset_qa import _recovery_review

    sprite = Image.new("RGBA", (64, 64))
    draw = ImageDraw.Draw(sprite)
    draw.rectangle((8, 8, 21, 56), fill="green")
    draw.rectangle((8, 8, 58, 18), fill="green")
    assert _recovery_review(sprite, sprite.transpose(Image.Transpose.FLIP_LEFT_RIGHT)) == "recovery_facing_review"
    assert not _recovery_review(sprite, sprite)
    symmetric = Image.new("RGBA", (64, 64), "blue")
    assert _recovery_review(sprite, symmetric) == "recovery_pose_review"
    assert not _recovery_review(symmetric, symmetric)
    assert not _recovery_review(sprite, Image.new("RGBA", sprite.size))


def test_defeat_review_distinguishes_return_from_collapse():
    from studio_runtime.asset_qa import _collapse_needs_review

    upright = Image.new("RGBA", (64, 64))
    flat = upright.copy()
    ImageDraw.Draw(upright).ellipse((12, 6, 52, 60), fill="orange")
    ImageDraw.Draw(flat).ellipse((4, 46, 60, 60), fill="orange")
    assert _collapse_needs_review([upright, flat, upright, upright])
    assert not _collapse_needs_review([upright, upright, flat, flat])


@pytest.mark.parametrize("last_x,keep", [(10, False), (12, True), (34, False)])
def test_stride_endpoint_compares_poses_despite_matte_shift(tmp_path, last_x, keep):
    from studio_runtime import pack_spritesheet as pack

    files = []
    for index, x in enumerate((10, 18, 30, last_x)):
        bg = 30 + index * 3
        frame = Image.new("RGB", (96, 96), (bg, bg, bg))
        ImageDraw.Draw(frame).rectangle((x, 20, x + 30, 85), fill=(bg + 130, bg + 50, bg))
        path = tmp_path / f"frame_{index}.png"
        frame.save(path)
        files.append(path)
    assert pack._keep_walk_endpoint(files, {}) is keep


def test_walk_anchor():
    run = walk()
    studio._anchor_wan_walk(run)
    assert run["anim_mode"] == "flf2v" and run["end_path"] == run["start_path"]
    assert not run["pingpong"] and run["loop"]


@pytest.mark.parametrize("override", [
    {"motion_control": "fun_control"}, {"motion_control": "none"}, {"loop": False},
    {"video_backend": "online_api"}, {"custom_pose_keyframes": [{"frame": 1}]},
    {"pingpong": True}, {"end_path": Path("alt.png")}, {"anchor_walk_loop": False},
    {"anim_mode": "flf2v"}, {"keyframe_chain": ["key"]}, {"return_to_start": True},
])
def test_preserve_explicit_animation_options(override):
    run = {**walk(), **override}
    expected = run.copy()
    studio._anchor_wan_walk(run)
    assert run == expected


def test_reroll_keeps_custom_mirror_and_unrelated_directions(tmp_path, monkeypatch):
    root = tmp_path / "kits"
    jobs = tmp_path / "jobs"
    monkeypatch.setattr(gen, "DIR_ROOT", root)
    monkeypatch.setattr(gen, "JOBS_ROOT", jobs)
    monkeypatch.setattr(gen.studio_cli, "free_comfy_memory", lambda *a, **kw: None)
    kit = dc.create_directional_kit(root, jobs, tmp_path / "chars", name="Pine", kit_id="pine",
                                    cell_size=128, generate_gpu=False, direction_mode="8dir",
                                    actions=[], auto_mirror=True, hero_facing="e")
    folder = root / "pine" / "assets" / "directions"
    def hashes():
        return {p.stem: p.read_bytes() for p in folder.glob("dir_*.png")}
    img = Image.new("RGBA", (128, 128))
    ImageDraw.Draw(img).ellipse((35, 6, 76, 116), fill="red")
    img.save(folder / "dir_n.png")
    original = hashes()
    def fake_batch(args):
        manifest = json.loads(Path(args[0]).read_text())
        output = Path(args[args.index("--summary-out") + 1])
        pixels = output.parent / "candidate.png"
        img.save(pixels)
        output.write_text(json.dumps({"fusions": [
            {"name": asset["name"], "cutout_png": str(pixels)} for asset in manifest["fusions"]
        ]}))
    monkeypatch.setattr(gen, "_run_studio_batch", fake_batch)
    gen.run_generation(kit["id"], only_directions=["w"], stage_only="a")
    first = hashes()
    assert {k for k in original if first[k] != original[k]} == {"dir_w"}
    img = Image.new("RGBA", (128, 128))
    ImageDraw.Draw(img).ellipse((12, 25, 96, 110), fill="green")
    gen.run_generation(kit["id"], only_directions=["e"], stage_only="a")
    second = hashes()
    assert {k for k in first if second[k] != first[k]} == {"dir_e"}
    records = {r["direction"]: r for r in dc.get_directional_kit(root, "pine")["directions"]}
    assert records["w"]["source_kind"] == records["e"]["source_kind"] == "gpu_edit"
    # An existing mirror still follows its source, unlike the custom W pose.
    gen.run_generation(kit["id"], only_directions=["se"], stage_only="a")
    third = hashes()
    assert {k for k in second if third[k] != second[k]} == {"dir_se", "dir_sw"}

    def missing(args):
        Path(args[args.index("--summary-out") + 1]).write_text('{"fusions": []}')
    monkeypatch.setattr(gen, "_run_studio_batch", missing)
    with pytest.raises(RuntimeError, match="Missing replacement"):
        gen.run_generation(kit["id"], only_directions=["se"], stage_only="a")
    assert hashes() == third


def test_quadruped_diagonals_use_camera_yaw_not_head_pitch():
    prompts, _ = dc.build_directional_turnaround_prompts(None, ["se", "sw"], text_hint="timber wolf")
    for key, side in (("se", "right"), ("sw", "left")):
        assert "screen " + side in prompts[key]
        assert "muzzle level" in prompts[key]
        assert "lower-" not in prompts[key]


def test_video_pockets_respect_dark_foreground_colour_and_real_gaps():
    import numpy as np
    from studio_runtime.birefnet_cutout import punch_interior_matte_pockets

    bg = np.array([27, 30, 38], dtype=np.float32)
    rgb = np.full((72, 96, 3), bg, dtype=np.uint8)
    alpha = np.zeros(rgb.shape[:2], dtype=np.uint8)
    rgb[4:-4, 4:-4] = (125, 92, 67)
    alpha[4:-4, 4:-4] = 255
    rgb[25:42, 12:32] = (46, 31, 23)  # Dark pigment, inside each channel's tolerance.
    rgb[25:42, 40:58] = bg             # An actual gap.
    rgb[25:42, 66:84] = bg + 14        # Matte under a brightness change.
    result = punch_interior_matte_pockets(rgb, alpha, bg, tol=22)
    assert np.all(result[25:42, 12:32] == 255)
    assert not result[25:42, 40:58].any()
    assert not result[25:42, 66:84].any()
    assert np.array_equal(result[:4], alpha[:4])


def test_worker_respects_resolved_anatomy_instead_of_reclassifying_the_action():
    assert not studio._is_non_humanoid_creature("a wolf", "humanoid", "humanoid")
    assert studio._is_non_humanoid_creature("human runs", "", "multi_legged")
    for subject in ("six-legged alien", "swimming eel", "floating jellyfish", "a slime", "a human ranger"):
        body = dc.resolve_motion_body(None, subject, "walk")
        assert studio._is_non_humanoid_creature(subject) == (body != "humanoid")


@pytest.mark.parametrize("grid", [0, 64])
def test_canonical_fit_preserves_vertical_extremes(tmp_path, grid):
    from studio_runtime.pack_spritesheet import pack_animation

    raw = tmp_path / "rise"
    raw.mkdir()
    for i, y in enumerate((160, 20, 250, 160)):
        frame = Image.new("RGBA", (320, 380))
        ImageDraw.Draw(frame).rectangle((130, y, 190, y + 90), fill="blue")
        frame.save(raw / f"{i}.png")
    info = pack_animation(raw, tmp_path, "leap", cell_size=256, cols=4, loop=False, cutout="none",
                          canonical_scale=True, pixel_art_grid=grid, action="jump", body_type="humanoid")
    assert "floorOffsetsY" not in info
    with Image.open(tmp_path / "leap_sheet.png") as sheet:
        boxes = [sheet.crop((256*i, 0, 256*i+256, 256)).getbbox() for i in range(4)]
    assert all(b and 0 < b[1] < b[3] < 256 for b in boxes)
    assert boxes[2][3] - boxes[1][3] > 100
    assert max(b[3]-b[1] for b in boxes) - min(b[3]-b[1] for b in boxes) <= 5


def test_grounding_is_bounded_and_preserves_seam_and_pixel_lattice():
    from studio_runtime.pack_spritesheet import _steady_walk_floor

    def cells(offsets):
        frames = []
        for dy in offsets:
            f = Image.new("RGBA", (256, 256))
            ImageDraw.Draw(f).rectangle((100, 90 + dy, 140, 220 + dy), fill="red")
            frames.append(f)
        return frames
    frames = cells([0, 2, -1, 1])
    moved, offsets = _steady_walk_floor(frames, 0, True)
    assert offsets[0] == offsets[-1]
    assert len(set(im.getbbox()[3] for im in moved[1:-1])) == 1
    assert not _steady_walk_floor(frames, 64, True)[1]
    assert not _steady_walk_floor(cells([0, 0, -22, 0]), 0, True)[1]
    assert _steady_walk_floor(cells([0, 4, 4, 0]), 64, True)[1] == [4, 0, 0, 4]


def test_contact_pose_fit_survives_return_and_respects_custom_sizing(tmp_path):
    start, end = tmp_path / "start.png", tmp_path / "end.png"
    for name, width, height in [(start, 80, 80), (end, 80, 45)]:
        frame = Image.new("RGBA", (128, 128))
        ImageDraw.Draw(frame).rectangle((10, 10, 9 + width, 9 + height), fill="gold")
        frame.save(name)
    job = dict(pack_action="attack", video_backend="wan2.2", canonical_scale=True, width=512, height=512,
               segments=[dict(start_path=start, end_path=end), dict(start_path=end, end_path=start)])
    factors = studio._pose_fit_factors(job)
    assert factors == {start: .75, end: 1.0}
    for override in (dict(pack_action="death"), dict(fixed_scale=.5), dict(canonical_scale=False),
                     dict(video_backend="custom_workflow")):
        assert not studio._pose_fit_factors({**job, **override})


def test_temporal_recovery_leaves_new_matte_clear_between_moving_shapes():
    import numpy as np
    from studio_runtime.temporal_matting import refine_sequence_temporal_matting

    frames, probs = [], []
    for i, bg in enumerate((27, 150, 27)):
        rgb = np.full((128, 128, 3), bg, dtype=np.uint8)
        alpha = np.zeros((128, 128), dtype=np.float32)
        rgb[35:110, 40:90] = [180, 140, 40]
        alpha[35:110, 40:90] = 1
        if i != 1:
            rgb[12:35, 40:90] = [30, 150, 190]
            alpha[12:35, 40:90] = 1
        frames.append(rgb)
        probs.append(alpha)
    _, result, stats = refine_sequence_temporal_matting(frames, probs, bg_rgb=(27,)*3)
    assert stats["adjusted_matte_frames"] == 1
    assert not result[1][12:35].any()
    assert result[1][50:90, 45:80].min() == 255


@pytest.mark.parametrize("facing", ["left", "right"])
def test_flight_review_follows_leading_head_below_wings(facing):
    import numpy as np
    from studio_runtime.sprite_sheet_ingest import _resolve_face_crop_box
    f = Image.new("RGBA", (200, 200))
    draw = ImageDraw.Draw(f)
    draw.ellipse((35, 10, 115, 132), fill="green")
    draw.ellipse((112, 118, 166, 172), fill="orange")
    draw.line((146, 120, 182, 82), fill="gold", width=2)
    if facing == "left":
        f = f.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    box = _resolve_face_crop_box(np.array(f), body_type="flying", facing=facing)
    assert box[0] < (139 if facing == "right" else 60) < box[2]
    assert box[1] < 145 < box[3] and box[1] > 70
    assert _resolve_face_crop_box(np.array(f), body_type="flying", face_focus=[.25, .25, .25]) == (25,25,75,75)


def test_explicit_flight_and_manual_body_take_precedence():
    for source in ("a beetle in flight", "six-legged alien soaring above a lake", "flying insect"):
        assert dc.resolve_motion_body(None, source, "rest") == "flying"
        assert dc.resolve_motion_body(None, source, "rest", "multi_legged") == "multi_legged"
    assert dc.resolve_motion_body(None, "beetle with folded wings", "") == "multi_legged"
    assert dc.resolve_motion_body(None, "four-legged dragon with wings folded", "") == "quadruped"


def test_native_animation_qa_flags_cropped_poses_without_grounding_jumps(tmp_path):
    from studio_runtime import asset_qa
    sheet = Image.new("RGBA", (512, 128))
    frames = []
    for i, y in enumerate([60, 30, 0, 60]):
        ImageDraw.Draw(sheet).rectangle((128*i+45, y, 128*i+85, y+50), fill="orange")
        frames.append(dict(x=i*128, y=0, w=128, h=128))
    path = tmp_path / "jump.png"
    sheet.save(path)
    info = dict(frames=frames, action="jump", bodyType="humanoid", loop=False)
    qa = asset_qa.analyze_animation_qa(path, info)
    assert "silhouette_edge_review" in qa["qa_flags"]
    assert "foot_slide" not in qa["qa_flags"]
    assert qa["qa_grade"] != "pass"
    info["trimmedAtlas"] = True
    assert "silhouette_edge_review" not in asset_qa.analyze_animation_qa(path, info)["qa_flags"]


def test_side_view_profile_does_not_force_creatures_to_stand():
    profile = json.loads((Path(__file__).resolve().parents[1] / "profiles/sideview_2d_sprite.json").read_bytes())
    for prompt in ("floating alien spirit", "swimming reef fish", "six-legged alien", "beetle",
                   "flying insect", "four-legged dragon", "serpent", "green slime"):
        assert studio._still_prefix(profile, prompt) == profile["creatureStylePrefix"]
    for prompt in ("human ranger", "knight with a wolf emblem", "desert nomad"):
        assert studio._still_prefix(profile, prompt) == profile["stylePrefix"]
    assert studio._still_prefix(profile, "alien", "floating") == profile["creatureStylePrefix"]
    assert studio._still_prefix({"stylePrefix": "custom"}, "floating alien") == "custom"
