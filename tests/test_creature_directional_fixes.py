"""Creature turnaround fixes: no garment wording for animals, left-facing heroes, wrong-facing diagonals."""
from PIL import Image, ImageDraw

from studio_runtime import directional_character as dc

DEER = {"species_archetype": "quadruped red deer stag", "display_name": "Red Deer", "anatomy_traits": ["antlers"]}
KNIGHT = {"species_archetype": "human knight", "display_name": "Knight", "anatomy_traits": ["plate armor"]}


def test_quadruped_turnaround_prompts_have_no_garment_words():
    prompts, _neg = dc.build_directional_turnaround_prompts(DEER, ["ne", "n", "nw"])
    for d, p in prompts.items():
        head = p.split(",")[0:6]
        text = " ".join(head).lower()
        for word in ("armor", "armour", "cape", "cloak", "garment", "shoulder pads"):
            assert word not in dc._CREATURE_DIR_DESCRIPTIONS[d].lower(), (d, word)
        assert "animal" in text


def test_humanoid_turnaround_prompts_unchanged():
    prompts, _neg = dc.build_directional_turnaround_prompts(KNIGHT, ["ne"])
    assert dc._DIR_DESCRIPTIONS["ne"] in prompts["ne"]


def test_left_facing_hero_is_not_mirrored_circularly():
    dirs = ("s", "se", "e", "ne", "n", "nw", "w", "sw")
    gen, mirror = dc.compute_unique_directions(dirs, auto_mirror=True, reuse_hero_for_dir=True, hero_facing="w")
    assert "w" not in mirror  # hero image is used as-is
    assert mirror.get("e") == "w"
    for d in dirs:  # every direction is either generated, the hero, or mirrored from something that exists
        assert d in gen or d == "w" or mirror.get(d) in set(gen) | {"w"}


def _side_sprite(head_right: bool) -> Image.Image:
    im = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    dr.rectangle((40, 90, 160, 140), fill=(150, 80, 40, 255))  # body
    hx = 150 if head_right else 30
    dr.rectangle((hx, 40, hx + 25, 95), fill=(150, 80, 40, 255))  # neck + head on one side
    return im


def test_wrong_facing_creature_diagonal_is_mirrored():
    imgs = {"ne": _side_sprite(head_right=False), "nw": _side_sprite(head_right=False), "e": _side_sprite(True)}
    flipped = dc.correct_creature_facing(imgs, "quadruped", reference_dir="e")
    assert flipped == ["ne"]
    assert dc.head_side_offset(imgs["ne"]) > 0


def test_facing_is_calibrated_to_hero_not_head_on_top():
    # Spider-like: the highest part (abdomen) is BEHIND the head. Hero faces se with its top band on the left.
    hero = _side_sprite(head_right=False)
    good_e = _side_sprite(head_right=False)   # same layout as hero -> correct for a right-facing view
    bad_ne = _side_sprite(head_right=True)    # opposite layout -> wrong way round
    imgs = {"se": hero, "e": good_e, "ne": bad_ne}
    flipped = dc.correct_creature_facing(imgs, "creature", reference_dir="se")
    assert flipped == ["ne"]


def test_raised_tail_does_not_reverse_valid_rear_views():
    # A large, high tail can contribute more top-band pixels than the ears.
    hero = Image.new("RGBA", (200, 200))
    draw = ImageDraw.Draw(hero)
    draw.rectangle((30, 90, 160, 160), fill="brown")
    draw.rectangle((10, 15, 58, 110), fill="orange")
    draw.rectangle((142, 40, 179, 100), fill="brown")
    ne, nw = _side_sprite(True), _side_sprite(False)
    images = {"e": hero, "ne": ne, "nw": nw}
    assert dc.head_side_offset(hero) == 0
    assert dc.correct_creature_facing(images, "quadruped", reference_dir="e") == []
    assert images["ne"] is ne and images["nw"] is nw
    assert not dc.align_to_reference_facing(ne, hero, "quadruped")[1]


def test_no_correction_without_a_side_facing_hero():
    imgs = {"s": _side_sprite(True), "ne": _side_sprite(False)}
    assert dc.correct_creature_facing(imgs, "quadruped", reference_dir="s") == []
    assert dc.correct_creature_facing(imgs, "quadruped", reference_dir=None) == []


def test_humanoid_views_are_never_auto_mirrored():
    imgs = {"e": _side_sprite(True), "ne": _side_sprite(head_right=False)}
    assert dc.correct_creature_facing(imgs, "humanoid", reference_dir="e") == []


def test_common_animals_and_monsters_are_not_humanoid():
    cases = {
        "African lion": "quadruped", "tiger": "quadruped", "house cat": "quadruped", "red fox": "quadruped",
        "rabbit": "quadruped", "goat": "quadruped", "elephant": "quadruped", "crocodile": "quadruped",
        "dragon": "quadruped", "giant cave spider": "creature", "slime monster": "creature", "sea serpent": "creature",
        "owl": "flying", "winged dragon": "flying", "knight": "humanoid", "wolf warrior": "humanoid",
        "elf ranger": "humanoid", "four-legged wolf warrior mount": "quadruped",
    }
    for species, want in cases.items():
        got = dc.infer_body_archetype({"species_archetype": species, "display_name": species})
        assert got == want, (species, got, want)


def test_kit_description_counts_when_identity_is_missing():
    assert dc.infer_body_archetype(None, "grey wolf, thick fur") == "quadruped"
    assert dc.infer_body_archetype(None, "") == "humanoid"


def test_monster_turnaround_wording_has_no_garments_or_tails():
    prompts, _neg = dc.build_directional_turnaround_prompts({"species_archetype": "giant cave spider"}, ["ne", "n"])
    for d in prompts:
        desc = dc._MONSTER_DIR_DESCRIPTIONS[d].lower()
        for word in ("armor", "cape", "cloak", "tail", "hindquarters"):
            assert word not in desc, (d, word)
        assert dc._MONSTER_DIR_DESCRIPTIONS[d] in prompts[d]


def test_kit_qa_uses_description_when_no_identity_is_saved(tmp_path):
    # Smoke test 12 Dec: a wolf kit built from a source still (no saved identity) was graded "humanoid".
    (tmp_path / "assets/directions").mkdir(parents=True)
    img = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    ImageDraw.Draw(img).ellipse((24, 40, 104, 100), fill=(110, 110, 115, 255))
    img.save(tmp_path / "assets/directions/dir_e.png")
    kit = {"description": "a grey timber wolf with thick fur and a bushy tail", "identity": None,
           "directions": [{"direction": "e", "file": "assets/directions/dir_e.png"}], "clips": []}
    assert dc.run_directional_character_qa(tmp_path, kit)["qa_summary"]["body_archetype"] == "quadruped"


def _beast(width: int, height: int, head_right: bool = True) -> Image.Image:
    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    x0 = (256 - width) // 2
    draw.rectangle((x0, 120, x0 + width, 120 + height), fill=(100, 100, 105, 255))  # body
    hx = x0 + width - 30 if head_right else x0
    draw.rectangle((hx, 80, hx + 30, 120), fill=(140, 120, 90, 255))  # raised head
    return img


def _run_hero_swap(tmp_path, candidate: Image.Image, se_image: Image.Image):
    from scripts import generate_directional_character as gen
    cand_path = tmp_path / "cand.png"
    candidate.save(cand_path)
    norm = lambda im: dc.normalize_direction_sprite(im, 256, pixel_crisp=False, target_core_height_px=None, max_width_ratio=0.94)
    dir_imgs = {"e": norm(_beast(120, 70)), "se": norm(se_image), "ne": norm(_beast(60, 110))}
    replaced = gen._try_replace_hero_view(
        hero_alt={"other": "se", "mad": 1.0}, hf="e", rr_by_name={"k_dir_e_heroalt": {"cutout_png": str(cand_path)}},
        kit_id="k", jdir=tmp_path, dir_imgs=dir_imgs, neighbors_of={"e": ["se", "ne"]}, mirror_map={},
        csz=256, is_px=False, core_h=None, archetype="quadruped",
    )
    return replaced, dir_imgs


def test_three_quarter_hero_slot_is_replaced_when_strict_view_separates_it(tmp_path):
    # Smoke test 12 Dec: a three-quarter wolf source reused as E duplicated SE (mask IoU 0.95).
    replaced, dir_imgs = _run_hero_swap(tmp_path, _beast(200, 50), se_image=_beast(120, 70))
    assert replaced and dc.angle_pair_collapsed({"mask_iou": 0.95, "rgb_mad": 15.4})


def test_distinct_hero_is_kept(tmp_path):
    replaced, dir_imgs = _run_hero_swap(tmp_path, _beast(200, 50), se_image=_beast(40, 140))
    assert not replaced


def test_hero_kept_when_strict_view_still_duplicates(tmp_path):
    replaced, _ = _run_hero_swap(tmp_path, _beast(120, 70), se_image=_beast(120, 70))
    assert not replaced


def test_regenerated_hero_is_mirrored_to_match_facing():
    hero = _beast(120, 70, head_right=True)
    flipped_img, flipped = dc.align_to_reference_facing(_beast(200, 50, head_right=False), hero, "quadruped")
    assert flipped and dc.head_side_offset(flipped_img) > 0
    _, flipped_h = dc.align_to_reference_facing(_beast(200, 50, head_right=False), hero, "humanoid")
    assert not flipped_h


def test_wider_strict_side_view_sets_scale_for_the_whole_turnaround(tmp_path, monkeypatch):
    import json
    from pathlib import Path
    from scripts import generate_directional_character as gen

    monkeypatch.setattr(gen, "DIR_ROOT", tmp_path / "kits")
    monkeypatch.setattr(gen, "JOBS_ROOT", tmp_path / "jobs")
    source = gen.JOBS_ROOT / "source"
    source.mkdir(parents=True)
    _beast(120, 70).save(source / "hero.png")
    kit = dc.create_directional_kit(
        gen.DIR_ROOT, gen.JOBS_ROOT, tmp_path / "chars", name="Wolf", kit_id="wolf",
        description="quadruped wolf", source_job_id="source", source_file="hero.png",
        direction_mode="8dir", actions=["idle"], auto_mirror=True, hero_facing="e",
    )

    def fake_batch(args):
        summary = Path(args[-1])
        items = json.loads(Path(args[0]).read_text(encoding="utf-8"))["fusions"]
        records = []
        for item in items:
            name = item["name"]
            # E and SE initially match. Only the alternative E is a wide side view.
            dims = {"se": (120, 70), "ne": (85, 90), "s": (50, 100), "n": (45, 115),
                    "e_heroalt": (200, 50), "se_reroll": (120, 70)}
            view = name.split("_dir_")[1]
            image = _beast(*dims.get(view, (120, 70)))
            path = tmp_path / (name + ".png")
            image.save(path)
            records.append({"name": name, "cutout_png": str(path)})
        summary.write_text(json.dumps({"fusions": records}), encoding="utf-8")

    monkeypatch.setattr(gen, "_run_studio_batch", fake_batch)
    gen.run_generation(kit["id"], stage_only="a")
    folder = gen.DIR_ROOT / "wolf" / "assets" / "directions"
    files = {d: folder / f"dir_{d}.png" for d in kit["directions_list"]}
    boxes = {}
    for d, path in files.items():
        with Image.open(path) as im:
            boxes[d] = dc.measure_core_body_box(im)
            assert all(0 < coord < 256 for coord in im.getbbox())
    heights = [box["crop_h"] for box in boxes.values()]
    assert max(heights) - min(heights) <= 1
    assert boxes["e"]["crop_w"] == boxes["w"]["crop_w"] > 230
    assert not dc.angle_pair_collapsed(dc.measure_direction_pair_similarity(files["e"], files["se"]))


def test_long_tail_keeps_transparent_side_padding_without_losing_scale():
    hero = Image.new("RGBA", (200, 120))
    draw = ImageDraw.Draw(hero)
    draw.rectangle((85, 5, 195, 110), fill="brown")
    draw.rectangle((3, 44, 110, 55), fill="orange")
    for image in (hero, dc.mirror_sprite_horizontal(hero)):
        cell = dc.normalize_direction_sprite(image, 128, pixel_crisp=True, target_core_height_px=100)
        left, _, right, _ = cell.getbbox()
        assert 0 < left and right < 128
        assert right - left == round(128 * 0.94)
