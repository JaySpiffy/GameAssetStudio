#!/usr/bin/env python3
"""Generate 2/4/8-direction character turnarounds (Qwen-Image-Edit) and batched directional animations (Two-Phase Wan 2.2)."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
from statistics import median
import sys
import time
from typing import Any

from PIL import Image

STUDIO_ROOT = Path(__file__).resolve().parent.parent
if str(STUDIO_ROOT) not in sys.path:
    sys.path.insert(0, str(STUDIO_ROOT))

from scripts import studio as studio_cli  # noqa: E402
from studio_runtime import character_identity, directional_character, projects, refinement, style_guide  # noqa: E402

OUTPUT_ROOT = STUDIO_ROOT / "output"
PROJECTS_ROOT = OUTPUT_ROOT / "projects"
DIR_ROOT = OUTPUT_ROOT / "directional_characters"
JOBS_ROOT = OUTPUT_ROOT / "studio_jobs"
CHARS_ROOT = OUTPUT_ROOT / "characters"
WORLDS_ROOT = OUTPUT_ROOT / "world_kits"
VFX_ROOT = OUTPUT_ROOT / "vfx_kits"
UI_KITS_ROOT = OUTPUT_ROOT / "ui_kits"
STUDIO_PY = STUDIO_ROOT / "scripts" / "studio.py"


def _run_studio_batch(cli_args: list[str]) -> None:
    rc = studio_cli.main(["batch", *cli_args])
    sys.stdout.flush()
    if rc != 0:
        raise RuntimeError(f"studio batch failed with exit code {rc}")

_FACING_LABEL = {
    "s": "facing straight toward camera (0 deg front view)",
    "se": "facing diagonally down-right (45 deg 3/4 front)",
    "e": "facing strictly right in full 90 deg side profile",
    "ne": "facing diagonally away upper-right (135 deg 3/4 rear)",
    "n": "facing straight away from camera (180 deg full back)",
    "nw": "facing diagonally away upper-left (135 deg 3/4 rear)",
    "w": "facing strictly left in full 90 deg side profile",
    "sw": "facing diagonally down-left (45 deg 3/4 front)",
}

_ACTION_MOTION_TEMPLATES_BY_ARCHETYPE: dict[str, dict[str, str]] = {
    "humanoid": {
        "idle": "calm steady breathing combat stance {facing}, subtle chest rise and tiny cape sway while feet remain firmly planted",
        "walk": "vigorous rhythmic 2D game walk stride {facing}, distinct alternating left and right leg stepping forward and back, opposite arm swing, clear knee lift with zero foot skating",
        "run": "fast athletic sprinting stride {facing}, deep forward torso lean, strong knee drive, forceful alternating arm pump and billowing cape",
        "attack": "decisive forceful melee weapon strike lunge {facing}, clear wind-up pullback into sweeping forward weapon thrust and clean stance recovery, strictly preserving the exact weapon type, blade shape, and garment colors from the reference sprite without morphing weapons or turning sideways",
        "hurt": "sharp combat impact recoil {facing}, head and torso snapping backward from hit staggering slightly then recovering upright",
        "jump": "explosive 2D platformer jump cycle {facing}, knee crouch push-off ascending into tucked mid-air leap and sturdy two-foot landing",
    },
    "quadruped": {
        "idle": "steady grounded breathing stance on all four legs {facing}, subtle chest heave and slight ear or tail flick",
        "walk": "strong four-legged walking gait {facing}, clear alternating front and hind feet lifting and striding forward across ground with weight shift",
        "run": "explosive four-legged charging gallop {facing}, bounding front and hind legs kicking dirt cleanly forward",
        "attack": "fierce low-head lunge attack {facing}, coiling hind legs into an explosive forward strike with head and jaws or horns thrust forward, then recovery",
        "hurt": "sharp recoil stagger back on four legs {facing}, snapping head upward and bracing all four feet then steadying",
        "jump": "powerful four-legged leap {facing}, crouching haunches into arching mid-air bound and heavy landing",
    },
    "creature": {
        "idle": "steady breathing creature idle {facing}, subtle body pulse and small shifting of legs or appendages while staying in place",
        "walk": "rhythmic creature walking locomotion {facing}, legs or body segments moving in a clear repeating pattern as it travels forward",
        "run": "fast scuttling creature rush {facing}, legs or body segments moving rapidly in a clear repeating pattern as it surges forward",
        "attack": "aggressive creature lunge strike {facing}, rearing back then snapping forward with jaws, claws or appendages, then recovery",
        "hurt": "sharp creature recoil {facing}, body jolting backward from impact then steadying",
        "jump": "springing creature leap {facing}, compressing low then launching into an arcing jump and landing",
    },
    "flying": {
        "idle": "continuous aerodynamic wing-flapping hover cycle {facing}, full upstroke and powerful downstroke wingbeats keeping body buoyant mid-air",
        "walk": "forward gliding wingbeat propulsion {facing}, sweeping rhythmic wing strokes with talons tucked rearward",
        "run": "rapid high-speed aerial dive-dash wingbeats {facing}, tight aerodynamic posture surging forward",
        "attack": "diving talon-strike swoosh {facing}, folding wings briefly then snapping both wings open while lunging claws forward",
        "hurt": "mid-air buffeted wing-flail recoil {facing}, banking backward from impact then leveling out wings",
        "jump": "upward gust flap burst {facing}, deep downward wing sweep surging higher then stabilizing",
    },
}


def _motion_template(archetype: str, action: str) -> str:
    arch = _ACTION_MOTION_TEMPLATES_BY_ARCHETYPE.get(archetype, _ACTION_MOTION_TEMPLATES_BY_ARCHETYPE["humanoid"])
    act_key = str(action or "").strip().lower()
    if act_key in arch:
        return arch[act_key]
    _TRANSITION_TEMPLATES: dict[str, str] = {
        "attack_to_idle": "smooth post-strike recovery settle {facing}, drawing weapon back smoothly from extended strike lunge into calm balanced idle ready stance",
        "hurt_to_idle": "steady stagger recovery {facing}, regaining balance from impact recoil and settling torso and feet back into grounded idle stance",
        "jump_to_idle": "cushioned landing settle {facing}, absorbing landing bend in knees and straightening smoothly back into upright idle stance",
        "walk_to_idle": "decelerating stride halt {facing}, bringing stepping feet together cleanly and settling weight evenly into calm idle stance",
        "run_to_idle": "braking sprint stop {facing}, leaning back smoothly as feet plant firmly and breathing settles into balanced idle stance",
    }
    if act_key in _TRANSITION_TEMPLATES:
        return _TRANSITION_TEMPLATES[act_key]
    if "_to_" in act_key:
        src_act, dst_act = act_key.split("_to_", 1)
        return (
            f"smooth seamless pose transition {facing_placeholder} from {src_act} posture directly into balanced {dst_act} stance"
        ).replace("{facing_placeholder}", "{facing}")
    return arch["idle"]


def _save_gif_from_sheet(sheet_path: Path, anim_json: dict[str, Any], dest_gif: Path) -> None:
    frames_in = anim_json.get("frames") or []
    fps = max(1, int(anim_json.get("fps") or 12))
    loop = bool(anim_json.get("loop", True))
    gif_frames: list[Image.Image] = []
    with Image.open(sheet_path) as sim:
        rgba = sim.convert("RGBA")
        for fr in frames_in:
            x, y, w, h = int(fr["x"]), int(fr["y"]), int(fr["w"]), int(fr["h"])
            bg = Image.new("RGBA", (w, h), (27, 30, 36, 255))
            bg.alpha_composite(rgba.crop((x, y, x + w, y + h)))
            gif_frames.append(bg.convert("P", palette=Image.Palette.ADAPTIVE))
    if gif_frames:
        gif_frames[0].save(
            dest_gif,
            save_all=True,
            append_images=gif_frames[1:] if len(gif_frames) > 1 else [],
            duration=max(30, int(round(1000.0 / fps))),
            loop=0 if loop else 1,
        )


def _resolve_directional_stage_settings(
    *,
    pixel_crisp: bool,
    cell_size: int,
    tier: str,
    action: str = "walk",
    quality_tier: str = "",
) -> dict[str, Any]:
    """Compute Stage A (turnaround) and Stage B (Wan 2.2) resolutions and frame budgets."""
    is_pbr = (str(tier or "fast8").strip().lower() == "pbr20")
    act = str(action or "walk").strip().lower()
    if pixel_crisp:
        stage_a_size = 512
        wan_size = 480
        wan_frames = 9 if act == "idle" else 13
        wan_shift = 3.0
        px_grid = 64
    else:
        stage_a_size = 768
        wan_size = 512
        wan_frames = 17 if act == "idle" else 25
        wan_shift = 5.0
        px_grid = 0
    # Older kits coupled Wan to the turnaround tier and pixel checkbox.
    high_motion = quality_tier == "high20" if quality_tier else is_pbr
    if quality_tier:
        wan_size = 640 if high_motion else 480
        wan_shift = 8.0 if high_motion else wan_shift
    return {
        "stage_a_size": stage_a_size,
        "wan_size": wan_size,
        "wan_frames": wan_frames,
        "wan_shift": wan_shift,
        "pixel_art_grid": px_grid,
        "steps": 20 if is_pbr else 8,
        "cfg": 3.5 if is_pbr else 1.0,
        "no_lightning": is_pbr,
        "easy_cache": 0.15 if is_pbr else 0.0,
        "wan_steps": 20 if high_motion else 4,
        "wan_cfg": 3.5 if high_motion else 1.0,
        "wan_no_lightning": high_motion,
        "wan_easy_cache": 0.15 if high_motion else 0.0,
    }


def run_generation(
    kit_id: str,
    *,
    only_directions: list[str] | None = None,
    seed: int = 21101,
    tier: str = "fast8",
    anim_mode: str = "auto",
    procedural_idle: bool = False,
    stage_only: str = "all",
    resume_digest: str = "",
    job_id: str = "",
    summary_out: Path | None = None,
) -> dict[str, Any]:
    st_mode = str(stage_only or "all").strip().lower()
    if st_mode not in {"all", "a", "b"}:
        raise ValueError(f"Unsupported stage_only {stage_only!r}; expected 'all', 'a', or 'b'")
    kit = directional_character.get_directional_kit(DIR_ROOT, kit_id)
    if kit is None:
        raise FileNotFoundError(f"Unknown directional character kit: {kit_id}")
    kdir = directional_character.safe_dir_kit_dir(DIR_ROOT, kit_id)

    directions = tuple(kit["directions_list"])
    only_dir_set = {str(x).strip().lower() for x in (only_directions or []) if str(x).strip()}
    if only_dir_set and not (only_dir_set & set(directions)):
        raise ValueError(f"No matching directions in {sorted(only_dir_set)} for kit {kit_id} ({directions})")

    csz = int(kit.get("cell_size") or 256)
    fps_val = int(kit.get("fps") or 12)
    is_px = bool(kit.get("pixel_crisp", False))
    auto_mirror = bool(kit.get("auto_mirror", True))
    reuse_hero = bool(kit.get("reuse_hero_for_dir", True))
    hf = str(kit.get("hero_facing") or "e")
    identity = kit.get("identity")

    req_anim_mode = str(anim_mode or "auto").strip().lower()
    eff_anim_mode = str(kit.get("anim_mode") or "fast_procedural") if req_anim_mode == "auto" else req_anim_mode
    if eff_anim_mode not in directional_character.ALLOWED_ANIM_MODES:
        raise ValueError(f"Unsupported anim_mode {eff_anim_mode!r}; no procedural fallback is permitted")
    eff_procedural_idle = bool(procedural_idle or kit.get("procedural_idle", False))
    target_frames = int(kit.get("target_frames") or 8)
    # Qwen edits the turnaround even when Wan will animate the result.
    if kit.get("quality_tier") == "high20" or kit.get("turnaround_tier") == "pbr20":
        tier = "pbr20"
    if eff_anim_mode == "keyframe_sprites" and tier == "pbr20":
        kit["quality_tier"] = "high20"
    stage_args = dict(pixel_crisp=is_px, cell_size=csz, tier=tier, quality_tier=kit.get("quality_tier", ""))
    stage_cfg = _resolve_directional_stage_settings(**stage_args)
    ref_dim = int(stage_cfg["stage_a_size"])
    ref_inner = int(round(ref_dim * 0.73))

    # Resolve best high-res hero source file for conditioning
    src_hero_path = kdir / "assets" / "hero_ref.png"
    if kit.get("source_job_id") and kit.get("source_file"):
        cand = (JOBS_ROOT / str(kit["source_job_id"]) / str(kit["source_file"])).resolve()
        if cand.is_file():
            src_hero_path = cand

    ts_utc = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    eff_job_id = job_id.strip() or f"{ts_utc}_dirchar_{kit['id']}"
    jdir = (JOBS_ROOT / eff_job_id).resolve()
    jdir.mkdir(parents=True, exist_ok=True)

    if kit.get("source_job_id") and src_hero_path.parent.resolve().parent == JOBS_ROOT.resolve():
        from studio_runtime import model_ledger
        model_ledger.record_anchor(jdir, JOBS_ROOT / kit["source_job_id"], src_hero_path)

    # Prepare #1B1E24 matte ref matching Stage A dimensions for Qwen-Image-Edit conditioning
    ref_matte_path = jdir / "_ref_hero_matte.png"
    matte_canvas = Image.new("RGBA", (ref_dim, ref_dim), (27, 30, 36, 255))
    with Image.open(src_hero_path) as im:
        spr = im.convert("RGBA")
        scale = min(ref_inner / max(1, spr.width), ref_inner / max(1, spr.height))
        nw, nh = max(1, int(round(spr.width * scale))), max(1, int(round(spr.height * scale)))
        resized = spr.resize((nw, nh), Image.Resampling.NEAREST if is_px else Image.Resampling.LANCZOS)
        matte_canvas.alpha_composite(resized, ((ref_dim - nw) // 2, (ref_dim - nh) // 2))
    matte_canvas.convert("RGB").save(ref_matte_path, "PNG")

    all_gen_dirs, mirror_map = directional_character.compute_unique_directions(
        directions, auto_mirror=auto_mirror, reuse_hero_for_dir=reuse_hero, hero_facing=hf
    )
    previous = {rec.get("direction"): rec for rec in kit.get("directions", [])}
    if only_dir_set:
        # A manually replaced mirror is now independent. Only refresh an existing
        # linked mirror when its source was explicitly requested.
        mirror_map = {
            dst: src for dst, src in mirror_map.items()
            if dst not in only_dir_set and src in only_dir_set
            and previous.get(dst, {}).get("source_kind") == f"mirrored_{src}"
        }
        gen_dirs = [d for d in directions if d in only_dir_set]
    else:
        gen_dirs = all_gen_dirs
    affected_dirs = only_dir_set | set(mirror_map) if only_dir_set else set(directions)
    lock = kit.get("camera_lock","")
    overhead = "straight-down" in lock or lock in ("overhead","overhead_90_character")
    lateral = {"e":"w","w":"e"}.get(hf)
    if overhead:
        gen_dirs, mirror_map = [], {}
        affected_dirs = only_dir_set or set(directions)
    elif kit.get("symmetric") and lateral in directions and hf in directions:
        gen_dirs = [d for d in gen_dirs if d != lateral]
        mirror_map[lateral] = hf

    def view_reference(d):
        if d != lateral:
            return ref_matte_path
        file = jdir / f"_mirror_reference_{d}.png"
        matte_canvas.transpose(Image.Transpose.FLIP_LEFT_RIGHT).convert("RGB").save(file)
        return file

    dir_prompts, neg_prompt = directional_character.build_directional_turnaround_prompts(
        identity, gen_dirs, text_hint=str(kit.get("description") or ""), camera_lock=lock
    )

    proj = projects.get_project(PROJECTS_ROOT, str(kit.get("project_id") or "")) if kit.get("project_id") else None
    sg_roots = {
        "projects_root": PROJECTS_ROOT,
        "jobs_root": JOBS_ROOT,
        "chars_root": CHARS_ROOT,
        "worlds_root": WORLDS_ROOT,
        "vfx_root": VFX_ROOT,
        "ui_kits_root": UI_KITS_ROOT,
        "dir_kits_root": DIR_ROOT,
    }
    d_dir = style_guide.compile_style_directives(proj, asset_category="directional", roots=sg_roots,
                                                 camera_override=lock)
    if lock and not d_dir["active"]:
        dir_prompts = {d: lock + ". " + prompt for d, prompt in dir_prompts.items()}
    if d_dir["active"] and not overhead:
        for kd in list(dir_prompts.keys()):
            dir_prompts[kd], neg_prompt = style_guide.inject_style_into_prompt(
                dir_prompts[kd], neg_prompt, d_dir, using_style_refs=False
            )

    if lateral in gen_dirs:
        side = "left" if lateral=="w" else "right"
        dir_prompts[lateral] = (f"Strict lateral profile facing screen {side}, exactly as image 1 already faces. "
                                "Preserve silhouette, headgear, visor, head colours and body proportions. "
                                "Refine only asymmetric costume details and screen upper-left light. "
                                "Single isolated sprite on flat #1B1E24 matte. "+str(kit.get("description") or ""))
    t0 = time.perf_counter()
    turnaround_wall_s = float((kit.get("gpu_timings") or {}).get("turnaround_wall_s") or 0.0)
    if st_mode == "b":
        dir_imgs = {}
        for d in directions:
            dp = kdir / f"assets/directions/dir_{d}.png"
            if not dp.is_file():
                raise FileNotFoundError(f"stage_only='b' requires existing directional sprite: {dp}")
            with Image.open(dp) as dim:
                dir_imgs[d] = dim.convert("RGBA")
        from studio_runtime import visual_review
        review = visual_review.turnaround(dir_imgs,overhead=overhead,hero=hf)
        if resume_digest and resume_digest != review["digest"]:
            raise ValueError("Views changed since review. Review the current turnaround.")
        # Coalesced requests always have a persisted Stage A. Existing pre-gate
        # kits can still run an explicitly requested animation-only pass.
        if kit.get("turnaround_review") and (review["hold"] or kit["turnaround_review"].get("hold")) and not resume_digest:
            if summary_out is not None:
                summary_out.write_text(json.dumps(dict(stage="review", turnaround_review=review)))
            return kit
        kit["turnaround_review"] = dict(review, hold=False, reviewed=bool(resume_digest))
        updated_dirs = list(kit.get("directions") or [])
        if not updated_dirs:
            updated_dirs = [
                {
                    "direction": d,
                    "file": f"assets/directions/dir_{d}.png",
                    "source_kind": f"mirrored_{mirror_map[d]}" if d in mirror_map else ("hero" if (reuse_hero and d == hf) else "gpu_edit"),
                    "width": csz,
                    "height": csz,
                    "status": "ready",
                }
                for d in directions
            ]
        strip_rel = str(kit.get("turnaround_sheet_file") or "assets/turnaround_sheet.png")
    else:
        turnaround_wall_s = 0.0
        if gen_dirs:
            is_pbr = (tier == "pbr20")
            fusions = [
                {
                    "name": f"{kit['id']}_dir_{d}",
                    "out": str(jdir),
                    "seed": seed + idx * 101,
                    "ref1": str(view_reference(d)),
                    "heroRef": str(src_hero_path),
                    "poseRole": d,
                    "prompt": dir_prompts[d],
                }
                for idx, d in enumerate(gen_dirs)
            ]
            manifest_a = {
                "directionalKitId": kit["id"],
                "projectId": kit.get("project_id"),
                "characterId": kit.get("character_id"),
                "defaults": {
                    "mode": "style",
                    "quant": studio_cli.resolve_edit_quant_default(),
                    "clipDevice": "default",
                    "noLightning": stage_cfg["no_lightning"],
                    "steps": stage_cfg["steps"],
                    "cfg": stage_cfg["cfg"],
                    "easyCache": stage_cfg["easy_cache"],
                    "width": stage_cfg["stage_a_size"],
                    "height": stage_cfg["stage_a_size"],
                    "cutout": "birefnet",
                    "exportSize": 384,
                    "padMargin": 16,
                    "pixelArt": stage_cfg["pixel_art_grid"],
                    "pixelColors": 48,
                    "negative": neg_prompt,
                },
                "fusions": fusions,
            }
            # Outlines are applied uniformly ONCE across all final normalized directions (Stage A, hero, reroll, mirrored)
            # below so GPU-edited views are never double-outlined relative to hero/reroll views.
            if d_dir["active"] and d_dir.get("palette_lock_ops"):
                manifest_a["defaults"]["paletteLockOps"] = d_dir["palette_lock_ops"]
            if d_dir["active"] and d_dir.get("style_lora"):
                manifest_a["defaults"]["styleLora"] = d_dir["style_lora"]
            manifest_a_path = jdir / "manifest.json"
            summary_a_path = jdir / "summary_turnaround.json"
            manifest_a_path.write_text(json.dumps(manifest_a, indent=2), encoding="utf-8")

            print(f"[DirChar] Stage A: Generating {len(gen_dirs)} unique directional views {gen_dirs} ({tier})...", flush=True)
            t_ta = time.perf_counter()
            _run_studio_batch([
                str(manifest_a_path),
                "--two-phase-cond",
                "--auto-reroll",
                "1",
                "--summary-out",
                str(summary_a_path),
            ])
            turnaround_wall_s = round(time.perf_counter() - t_ta, 2)
            summary_a = json.loads(summary_a_path.read_text(encoding="utf-8"))
            fus_by_name = {str(r.get("name")): r for r in summary_a.get("fusions", [])}
        else:
            fus_by_name = {}

        # Normalize & assemble all 2/4/8 directional sprites with locked canonical torso height
        raw_dir_imgs: dict[str, Image.Image] = {}
        for d in directions:
            if d in mirror_map:
                continue
            existing_p = kdir / f"assets/directions/dir_{d}.png"
            if d not in affected_dirs:
                with Image.open(existing_p) as ex_im:
                    raw_dir_imgs[d] = ex_im.convert("RGBA")
            elif overhead:
                raw_dir_imgs[d] = spr
            elif reuse_hero and d == hf and d not in only_dir_set:
                with Image.open(src_hero_path) as him:
                    raw_dir_imgs[d] = him.convert("RGBA")
            elif reuse_hero and d == hf and d not in gen_dirs:
                with Image.open(src_hero_path) as him:
                    raw_dir_imgs[d] = him.convert("RGBA")
            else:
                rec = fus_by_name.get(f"{kit['id']}_dir_{d}", {})
                src_str = rec.get("cutout_png") or rec.get("raw_png")
                if src_str and Path(src_str).is_file():
                    with Image.open(src_str) as dim:
                        raw_dir_imgs[d] = dim.convert("RGBA")
                elif only_dir_set:
                    raise RuntimeError(f"Missing replacement image for direction {d}")
                elif existing_p.is_file():
                    with Image.open(existing_p) as ex_im:
                        raw_dir_imgs[d] = ex_im.convert("RGBA")
                else:
                    raise RuntimeError(f"Missing generated directional image for direction `{d}`")

        # Creature views sometimes come back facing the opposite diagonal (head on the wrong side); flip those.
        _kept = {d for d in raw_dir_imgs if only_dir_set and d not in only_dir_set}
        _ref_dir = hf if (reuse_hero and hf in raw_dir_imgs) else None
        _flipped = [] if overhead else directional_character.correct_creature_facing(
            raw_dir_imgs,
            directional_character.infer_body_archetype(identity, str(kit.get("description") or "")),
            reference_dir=_ref_dir,
            skip=_kept,
        )
        if _flipped:
            print(f"[DirChar] Facing auto-corrected (mirrored) for {_flipped}", flush=True)
        if overhead:
            dir_imgs = directional_character.planar_views(spr,hf,directions,csz)
            dir_imgs.update({d:raw_dir_imgs[d] for d in _kept})
            _norm_meta = {}
        elif only_dir_set and _kept:
            # Match the already published scale. Repacking existing cells changes
            # their alpha edges, foot position and sometimes even the outline.
            heights = [directional_character.measure_core_body_box(raw_dir_imgs[d])["core_h"] for d in _kept]
            valid_heights = [h for h in heights if h > 0]
            _norm_meta = {"common_core_h": median(valid_heights) if valid_heights else csz * 0.78}
            dir_imgs = dict(raw_dir_imgs)
            for d in gen_dirs:
                dir_imgs[d] = directional_character.normalize_direction_sprite(
                    raw_dir_imgs[d], csz, pixel_crisp=is_px, target_core_height_px=_norm_meta["common_core_h"],
                    max_width_ratio=0.94,
                )
        else:
            dir_imgs, _norm_meta = directional_character.normalize_direction_set(raw_dir_imgs, csz, pixel_crisp=is_px)
        for d_mir, d_src in mirror_map.items():
            if d_src in dir_imgs:
                dir_imgs[d_mir] = directional_character.mirror_sprite_horizontal(dir_imgs[d_src])

        # Auto-reroll adjacent non-hero directions if Qwen-Edit collapsed them onto an adjacent/hero angle
        dir_assets_root = kdir / "assets" / "directions"
        dir_assets_root.mkdir(parents=True, exist_ok=True)
        # Score candidates in the job directory. Do not overwrite the kit before
        # generation and retries have completed successfully.
        comparison_root = jdir / "direction_candidates"
        comparison_root.mkdir(exist_ok=True)
        for d in directions:
            dir_imgs[d].save(comparison_root / f"dir_{d}.png", "PNG")

        hero_replaced = False
        if gen_dirs and len(directions) >= 4 and not overhead:
            adj_pairs = list(zip(directions, directions[1:]))
            adj_pairs.append((directions[-1], directions[0]))
            neighbors_of: dict[str, list[str]] = {d: [] for d in directions}
            for da, db in adj_pairs:
                if db not in neighbors_of[da]:
                    neighbors_of[da].append(db)
                if da not in neighbors_of[db]:
                    neighbors_of[db].append(da)
            reroll_candidates: dict[str, tuple[str, float]] = {}
            # The reused hero can itself be at the wrong angle (e.g. a three-quarter source used as E), so a
            # collapsed pair next to the hero also tries a strict regenerated view for the hero slot.
            hero_alt: dict[str, Any] = {}
            for da, db in adj_pairs:
                if da in mirror_map or db in mirror_map:
                    continue
                sim = directional_character.measure_direction_pair_similarity(
                    comparison_root / f"dir_{da}.png",
                    comparison_root / f"dir_{db}.png",
                )
                if sim["mask_iou"] > 0.84 and sim["rgb_mad"] < 24.0:
                    target_d = db if (db in gen_dirs) else (da if da in gen_dirs else "")
                    other_d = da if target_d == db else db
                    if target_d:
                        prev_worst = reroll_candidates.get(target_d, ("", 999.0))[1]
                        if sim["rgb_mad"] < prev_worst:
                            reroll_candidates[target_d] = (other_d, sim["rgb_mad"])
                    if not only_dir_set and reuse_hero and hf in (da, db) and hf not in gen_dirs:
                        h_other = db if da == hf else da
                        if sim["rgb_mad"] < float(hero_alt.get("mad", 999.0)):
                            hero_alt = {"other": h_other, "mad": sim["rgb_mad"]}

            if reroll_candidates or hero_alt:
                print(f"[DirChar] Stage A Reroll: Detected collapsed angle(s) {sorted(reroll_candidates.keys())}; retrying with strict camera rotation...", flush=True)
                is_pbr = (tier == "pbr20")
                reroll_fusions = [
                    {
                        "name": f"{kit['id']}_dir_{d}_reroll",
                        "out": str(jdir),
                        "seed": seed + 777 + idx * 131,
                        "ref1": str(ref_matte_path),
                        "heroRef": str(src_hero_path),
                        "poseRole": d,
                        "prompt": f"STRICT CAMERA ROTATION (must look unmistakably different from {other_d.upper()} view angle in silhouette and torso orientation): {dir_prompts[d]}",
                    }
                    for idx, (d, (other_d, _)) in enumerate(sorted(reroll_candidates.items()))
                ]
                if hero_alt:
                    _hero_prompts, _ = directional_character.build_directional_turnaround_prompts(
                        identity, [hf], text_hint=str(kit.get("description") or "")
                    )
                    hero_prompt = _hero_prompts[hf]
                    if d_dir["active"]:
                        hero_prompt, _ = style_guide.inject_style_into_prompt(hero_prompt, neg_prompt, d_dir, using_style_refs=False)
                    reroll_fusions.append({
                        "name": f"{kit['id']}_dir_{hf}_heroalt",
                        "out": str(jdir),
                        "seed": seed + 991,
                        "ref1": str(ref_matte_path),
                        "heroRef": str(src_hero_path),
                        "poseRole": hf,
                        "prompt": (
                            f"STRICT CAMERA ROTATION (true {hf.upper()} view, must look unmistakably different from the "
                            f"{str(hero_alt['other']).upper()} three-quarter view in silhouette and torso orientation): {hero_prompt}"
                        ),
                    })
                manifest_rr_path = jdir / "manifest_reroll.json"
                summary_rr_path = jdir / "summary_reroll.json"
                manifest_rr = {
                    "directionalKitId": kit["id"],
                    "projectId": kit.get("project_id"),
                    "characterId": kit.get("character_id"),
                    "defaults": {
                        "mode": "style",
                        "quant": studio_cli.resolve_edit_quant_default(),
                        "clipDevice": "default",
                        "noLightning": stage_cfg["no_lightning"],
                        "steps": stage_cfg["steps"],
                        "cfg": stage_cfg["cfg"],
                        "easyCache": stage_cfg["easy_cache"],
                        "width": stage_cfg["stage_a_size"],
                        "height": stage_cfg["stage_a_size"],
                        "cutout": "birefnet",
                        "exportSize": 384,
                        "padMargin": 16,
                        "pixelArt": stage_cfg["pixel_art_grid"],
                        "pixelColors": 48,
                        "negative": neg_prompt,
                    },
                    "fusions": reroll_fusions,
                }
                if d_dir["active"] and d_dir.get("palette_lock_ops"):
                    manifest_rr["defaults"]["paletteLockOps"] = d_dir["palette_lock_ops"]
                if d_dir["active"] and d_dir.get("style_lora"):
                    manifest_rr["defaults"]["styleLora"] = d_dir["style_lora"]
                manifest_rr_path.write_text(json.dumps(manifest_rr, indent=2), encoding="utf-8")
                t_rr0 = time.perf_counter()
                _run_studio_batch([
                    str(manifest_rr_path),
                    "--two-phase-cond",
                    "--auto-reroll",
                    "1",
                    "--summary-out",
                    str(summary_rr_path),
                ])
                turnaround_wall_s = round(turnaround_wall_s + (time.perf_counter() - t_rr0), 2)
                sum_rr = json.loads(summary_rr_path.read_text(encoding="utf-8"))
                rr_by_name = {str(r.get("name")): r for r in sum_rr.get("fusions", [])}
                accepted_raw: dict[str, Image.Image] = {}
                for d, (other_d, orig_mad) in reroll_candidates.items():
                    rrec = rr_by_name.get(f"{kit['id']}_dir_{d}_reroll", {})
                    cand_str = rrec.get("cutout_png") or rrec.get("raw_png")
                    if cand_str and Path(cand_str).is_file():
                        with Image.open(cand_str) as cim:
                            raw_candidate = cim.convert("RGBA")
                            cand_norm = directional_character.normalize_direction_sprite(
                                raw_candidate, csz, pixel_crisp=is_px, target_core_height_px=_norm_meta["common_core_h"], max_width_ratio=0.94
                            )
                        tmp_cand = jdir / f"_reroll_{d}.png"
                        cand_norm.save(tmp_cand, "PNG")
                        new_sim = directional_character.measure_direction_pair_similarity(
                            tmp_cand, comparison_root / f"dir_{other_d}.png"
                        )
                        other_collapsed = False
                        for nb in neighbors_of.get(d, []):
                            if nb == other_d or nb in mirror_map:
                                continue
                            nb_sim = directional_character.measure_direction_pair_similarity(
                                tmp_cand, comparison_root / f"dir_{nb}.png"
                            )
                            if nb_sim["mask_iou"] > 0.84 and nb_sim["rgb_mad"] < 24.0:
                                other_collapsed = True
                                break
                        if new_sim["rgb_mad"] > orig_mad + 2.0 and not other_collapsed:
                            print(f"[DirChar] Reroll accepted for {d.upper()} vs {other_d.upper()}: rgb_mad {orig_mad} -> {new_sim['rgb_mad']}", flush=True)
                            dir_imgs[d] = cand_norm
                            accepted_raw[d] = raw_candidate
                if hero_alt:
                    hero_replaced = _try_replace_hero_view(
                        hero_alt=hero_alt, hf=hf, rr_by_name=rr_by_name, kit_id=str(kit["id"]), jdir=jdir,
                        dir_imgs=dir_imgs, neighbors_of=neighbors_of, mirror_map=mirror_map, csz=csz, is_px=is_px,
                        core_h=_norm_meta["common_core_h"], accepted_raw=accepted_raw,
                        archetype=directional_character.infer_body_archetype(identity, str(kit.get("description") or "")),
                    )
                # A wider replacement can lower the shared scale. Use the originals
                # to avoid a second resample, then mirror the final, aligned views.
                # A single-direction edit must not rescale the other clips.
                if accepted_raw and not only_dir_set:
                    dir_imgs, _norm_meta = directional_character.normalize_direction_set(
                        {**raw_dir_imgs, **accepted_raw}, csz, pixel_crisp=is_px
                    )
                for d_mir, d_src in mirror_map.items():
                    dir_imgs[d_mir] = directional_character.mirror_sprite_horizontal(dir_imgs[d_src])

        from studio_runtime import visual_review
        import hashlib
        rejected = {}
        if lateral in gen_dirs and visual_review.lost_head_identity(spr,dir_imgs[lateral]):
            candidate = jdir / f"rejected_head_{lateral}.png"
            dir_imgs[lateral].save(candidate)
            rejected[lateral] = {"reason":"head_identity_drift","candidate":candidate.name,"retained_previous":False}
            prior = kdir / f"assets/directions/dir_{lateral}.png"
            # An explicit request to break a linked mirror must not restore the mirror.
            if prior.is_file() and only_dir_set and not previous.get(lateral,{}).get("source_kind","").startswith("mirrored_"):
                with Image.open(prior) as original:
                    good = original.convert("RGBA")
                if not visual_review.lost_head_identity(spr,good):
                    dir_imgs[lateral] = good
                    rejected[lateral]["retained_previous"] = True
                    affected_dirs.discard(lateral)
        operation = ("planar_overhead_relight" if overhead else
                     "pure_mirror" if lateral in mirror_map else
                     "mirror_conditioned" if lateral in gen_dirs else "")
        updated_dirs = []
        outline_ops_dir = d_dir.get("outline_ops") or {}
        opx_dir = int(outline_ops_dir.get("outline_px") or 0)
        for d in directions:
            rel = f"assets/directions/dir_{d}.png"
            if d not in affected_dirs:
                updated_dirs.append(previous.get(d) or {"direction": d, "file": rel, "width": csz,
                                                        "height": csz, "status": "ready"})
                continue
            if opx_dir > 0 and not overhead:
                import numpy as _np  # noqa: PLC0415
                arr_d = _np.asarray(dir_imgs[d].convert("RGBA"), dtype=_np.uint8)
                arr_d = refinement._apply_outline_rgba(
                    arr_d,
                    opx_dir,
                    str(outline_ops_dir.get("outline_mode") or "outer"),
                    str(outline_ops_dir.get("outline_color") or "#141820"),
                )
                dir_imgs[d] = Image.fromarray(arr_d, "RGBA")
            directional_character._save_png_atomic(dir_imgs[d], kdir / rel)
            updated_dirs.append({
                "direction": d,
                "file": rel,
                "source_kind": operation if overhead else f"mirrored_{mirror_map[d]}" if d in mirror_map else ("gpu_edit_from_hero" if (hero_replaced and d == hf) else ("hero" if (reuse_hero and d == hf and d not in gen_dirs) else "gpu_edit")),
                "width": csz,
                "height": csz,
                "status": "ready",
            })

        if operation:
            receipt = dict(operation=operation, source_facing=hf, rejected=rejected,
                           anchor_sha256=hashlib.sha256(src_hero_path.read_bytes()).hexdigest(),
                           directions={d:hashlib.sha256((kdir/f"assets/directions/dir_{d}.png").read_bytes()).hexdigest()
                                       for d in directions})
            (jdir/"view_operation.json").write_text(json.dumps(receipt,indent=2), encoding="utf8")
        strip = directional_character.build_turnaround_sheet(dir_imgs, directions, csz)
        strip_rel = "assets/turnaround_sheet.png"
        directional_character._save_png_atomic(strip, kdir / strip_rel)

        from studio_runtime import visual_review
        review = visual_review.turnaround(dir_imgs,overhead=overhead,hero=hf)
        if rejected:
            review["rejected_candidates"] = rejected
            if not rejected[lateral]["retained_previous"]:
                review["flags"].setdefault(lateral,["head_identity_drift"])
                review["hold"] = True
        if affected_dirs:
            kit.update(review_state="pending", approval_source=None, review_updated_by=None, review_updated_at=None)
        if kit.get("review_before_motion"):
            review["hold"] = True
        review["hold"] |= bool(kit.get("turnaround_review", {}).get("hold"))
        kit["turnaround_review"] = review
        if review["hold"]:
            kit["clips"] = [c for c in kit.get("clips",[]) if c.get("direction") not in affected_dirs]
            kit["qa_summary"] = None
        if st_mode == "a" or review["hold"]:
            if summary_out is not None:
                summary_out.write_text(
                    json.dumps({"ok": True, "stage": "a", "turnaround_review": review, "kit_id": kit["id"], "turnaround_wall_s": turnaround_wall_s}, indent=2),
                    encoding="utf-8",
                )
            kit["anim_mode"] = eff_anim_mode
            kit["directions"] = updated_dirs
            kit["turnaround_sheet_file"] = strip_rel
            kit["status"] = "turnaround_review" if review["hold"] else "stage_a_ready"
            gen_jobs = list(kit.get("generation_jobs") or [])
            if eff_job_id not in gen_jobs:
                gen_jobs.append(eff_job_id)
            kit["generation_jobs"] = gen_jobs
            kit["gpu_timings"] = {
                **(kit.get("gpu_timings") or {}),
                "job_id": eff_job_id,
                "tier": tier,
                "anim_mode": eff_anim_mode,
                "unique_dirs_generated": len(gen_dirs),
                "mirrored_dirs": len(mirror_map),
                "turnaround_wall_s": turnaround_wall_s,
                "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            updated = directional_character.save_directional_kit_raw(DIR_ROOT, kit)
            print(f"[DirChar] Stage A complete for {kit['id']} ({len(updated_dirs)} dirs) in {turnaround_wall_s}s", flush=True)
            return updated

    # Stage B: Directional Animations (Two-Phase Wan 2.2 or Fast Procedural)
    acts = list(kit.get("actions") or [])
    prev_dir_kinds = {str(rec.get("direction")): str(rec.get("source_kind") or "") for rec in kit.get("directions", [])}
    prev_clips_by_name = {str(rec.get("clip_name")): rec for rec in kit.get("clips", [])}
    for idx_u, ud in enumerate(updated_dirs):
        d = ud["direction"]
        if only_dir_set and d not in only_dir_set and mirror_map.get(d) not in only_dir_set and prev_dir_kinds.get(d):
            ud["source_kind"] = prev_dir_kinds[d]
    clips_records: list[dict[str, Any]] = []
    anims_dir = kdir / "assets" / "animations"
    anims_dir.mkdir(parents=True, exist_ok=True)
    anim_wall_s = 0.0

    key_mode = eff_anim_mode == "keyframe_sprites"
    gpu_acts = [a for a in acts if key_mode or (eff_anim_mode == "gpu_wan" and not (eff_procedural_idle and a == "idle"))]
    proc_acts = [a for a in acts if a not in gpu_acts]

    if gpu_acts:
        base_url = os.environ.get("COMFYUI_URL", studio_cli.DEFAULT_URL).rstrip("/")
        studio_cli.free_comfy_memory(base_url, unload_models=True)

        unique_anim_dirs = [d for d in directions if d not in mirror_map and d in affected_dirs]
        mirror_subset = {d_mir: d_src for d_mir, d_src in mirror_map.items() if d_mir in affected_dirs}
        pos_suffix, neg_suffix = character_identity.build_identity_anim_prompt_suffix(identity)
        from studio_runtime.animation_motion_review import NON_STRIDING
        motion_body = directional_character.resolve_motion_body(
            identity, str(kit.get("description") or ""), str(kit.get("name") or ""),
            kit.get("motion_body") or "auto"
        )
        body_archetype = motion_body if motion_body in ("quadruped", "flying", "humanoid") else "creature"
        anim_jobs: list[dict[str, Any]] = []
        jdir_anim = jdir / "anims_wan"
        jdir_anim.mkdir(parents=True, exist_ok=True)

        idx_counter = 0
        for act in gpu_acts:
            if key_mode:
                motion_tpl = "{facing}, " + act
            elif motion_body == "humanoid" or (motion_body == "quadruped" and not act.endswith("_to_idle")):
                motion_tpl = _motion_template(body_archetype, act)
            else:
                motion_tpl = "{facing}, " + directional_character.motion_action(motion_body, "walk_cycle" if act == "walk" else act)
            loop_flag = act in ("idle", "walk", "run")
            pingpong_flag = act == "idle"
            oneshot = act in ("attack", "hurt", "jump") or ("_to_" in act)
            act_stage = _resolve_directional_stage_settings(**stage_args, action=act)
            wan_frames = int(act_stage["wan_frames"])
            for d in unique_anim_dirs:
                cname = f"{act}_{d}"
                facing_phrase = directional_character.overhead_prompt(d) if overhead else _FACING_LABEL.get(d, f"facing {d}")
                prompt_txt = (
                    f"Locked static camera on uniform solid #1B1E24 matte background, "
                    f"2D game {body_archetype} sprite executing {motion_tpl.format(facing=facing_phrase)}{pos_suffix}"
                )
                neg_txt = (
                    "camera pan, camera zoom, camera rotation, camera shake, morphing anatomy, extra limbs, "
                    "background texture change, bright flash, whiteout, cropped frame" + neg_suffix
                )
                if d_dir["active"]:
                    prompt_txt, neg_txt = style_guide.inject_style_into_prompt(
                        prompt_txt, neg_txt, d_dir, using_style_refs=False
                    )
                anim_jobs.append({
                    "name": cname,
                    "action": act,
                    "start": str(kdir / f"assets/directions/dir_{d}.png"),
                    "out": str(jdir_anim),
                    "seed": seed + 2000 + idx_counter * 41,
                    "animMode": "keyframe_sprites" if key_mode else "i2v",
                    "keyBrief": f"{facing_phrase}. Maintain this facing in every pose.",
                    "facing": d, "overhead": overhead,
                    "frames": wan_frames,
                    "targetFrames": target_frames,
                    "cols": 4,
                    "cellSize": csz,
                    "fps": fps_val,
                    "loop": loop_flag,
                    "pingpong": pingpong_flag,
                    "returnToStart": False,
                    "trimStatic": oneshot,
                    "canonicalScale": True,
                    "fixedFootY": csz - int(round(csz * 0.08)),
                    "referenceFrame": str(kdir / f"assets/directions/dir_{d}.png"),
                    "closeCyclicLoop": act in ("walk", "run"),
                    # The shared Wan worker checks the backend and explicit controls.
                    "anchorWalkLoop": act == "walk" and motion_body == "humanoid",
                    "motionControl": "auto" if motion_body in ("humanoid","quadruped","multi_legged") else "none",
                    "bodyType": motion_body,
                    "prompt": prompt_txt,
                    "negative": neg_txt,
                })
                idx_counter += 1

        manifest_b_path = jdir / "manifest_anims.json"
        summary_b_path = summary_out or (jdir / "batch_summary.json")
        manifest_b = {
            "directionalKitId": kit["id"],
            "projectId": kit.get("project_id"),
            "animDefaults": {
                "width": stage_cfg["wan_size"],
                "height": stage_cfg["wan_size"],
                "targetFrames": target_frames,
                "anchor": "bottom-center",
                "cellSize": csz,
                "cols": 4,
                "fps": fps_val,
                "padMargin": int(round(csz * 0.08)),
                "pixelArt": stage_cfg["pixel_art_grid"],
                "pixelColors": 48,
                "bgHex": "#1B1E24",
                "canonicalScale": True,
                "noLightning": stage_cfg["wan_no_lightning"],
                "steps": stage_cfg["wan_steps"],
                "cfg": stage_cfg["wan_cfg"],
                "shift": stage_cfg["wan_shift"],
                "easyCache": stage_cfg["wan_easy_cache"],
            },
            "animations": anim_jobs,
        }
        manifest_b_path.write_text(json.dumps(manifest_b, indent=2), encoding="utf-8")

        if anim_jobs:
            print(f"[DirChar] Stage B: {eff_anim_mode} across {len(anim_jobs)} unique directional clips...", flush=True)
            t_anim = time.perf_counter()
            _run_studio_batch([
                str(manifest_b_path),
                "--two-phase-cond",
                "--two-phase-wan",
                "--no-async-cutout",
                "--summary-out",
                str(summary_b_path),
            ])
            anim_wall_s = round(time.perf_counter() - t_anim, 2)
        elif summary_out is not None:
            summary_out.write_text(json.dumps({"ok": True, "animations": [], "stills": []}, indent=2), encoding="utf-8")

        for act in gpu_acts:
            for d in unique_anim_dirs:
                cname = f"{act}_{d}"
                src_sheet = jdir_anim / f"{cname}_sheet.png"
                src_gif = jdir_anim / f"{cname}_preview.gif"
                src_json = jdir_anim / f"{cname}_animation.json"
                if not src_sheet.is_file() or not src_json.is_file():
                    raise RuntimeError(f"Animation worker failed to produce clip `{cname}`")
                shutil.copy2(src_sheet, anims_dir / f"{cname}_sheet.png")
                if src_gif.is_file():
                    shutil.copy2(src_gif, anims_dir / f"{cname}_preview.gif")
                shutil.copy2(src_json, anims_dir / f"{cname}_animation.json")
                aj = json.loads(src_json.read_text(encoding="utf-8"))
                clips_records.append({
                    "clip_name": cname,
                    "action": act,
                    "direction": d,
                    "sheet_file": f"assets/animations/{cname}_sheet.png",
                    "gif_file": f"assets/animations/{cname}_preview.gif",
                    "anim_json_file": f"assets/animations/{cname}_animation.json",
                    "frame_count": int(aj.get("frameCount") or target_frames),
                    "fps": int(aj.get("fps") or fps_val),
                    "loop": bool(aj.get("loop", act in ("idle", "walk"))),
                    "cell_width": int(aj.get("cellWidth") or csz),
                    "cell_height": int(aj.get("cellHeight") or csz),
                    "source_kind": "keyframe_sprites" if key_mode else "wan2.2_14b_i2v",
                    "body_type": motion_body,
                    "motion_contract": ("articulated_aerial" if motion_body in ("flying", "floating") else
                                        "articulated_locomotion" if act in ("walk", "run") and motion_body not in NON_STRIDING else
                                        "subtle_idle" if act == "idle" else ""),
                })

            for d_mir, d_src in mirror_subset.items():
                src_cname = f"{act}_{d_src}"
                mir_cname = f"{act}_{d_mir}"
                src_sheet_p = anims_dir / f"{src_cname}_sheet.png"
                src_aj = json.loads((anims_dir / f"{src_cname}_animation.json").read_text(encoding="utf-8"))
                with Image.open(src_sheet_p) as sim:
                    mir_sheet = directional_character.mirror_spritesheet_horizontal(sim, src_aj)
                mir_sheet_p = anims_dir / f"{mir_cname}_sheet.png"
                mir_sheet.save(mir_sheet_p, "PNG")
                mir_aj = {
                    **src_aj,
                    "name": mir_cname,
                    "spriteSheet": f"{mir_cname}_sheet.png",
                    "previewGif": f"{mir_cname}_preview.gif",
                }
                (anims_dir / f"{mir_cname}_animation.json").write_text(json.dumps(mir_aj, indent=2), encoding="utf-8")
                _save_gif_from_sheet(mir_sheet_p, mir_aj, anims_dir / f"{mir_cname}_preview.gif")
                clips_records.append({
                    "clip_name": mir_cname,
                    "action": act,
                    "direction": d_mir,
                    "sheet_file": f"assets/animations/{mir_cname}_sheet.png",
                    "gif_file": f"assets/animations/{mir_cname}_preview.gif",
                    "anim_json_file": f"assets/animations/{mir_cname}_animation.json",
                    "frame_count": int(mir_aj.get("frameCount") or target_frames),
                    "fps": int(mir_aj.get("fps") or fps_val),
                    "loop": bool(mir_aj.get("loop", act in ("idle", "walk"))),
                    "cell_width": int(mir_aj.get("cellWidth") or csz),
                    "cell_height": int(mir_aj.get("cellHeight") or csz),
                    "source_kind": f"mirrored_{src_cname}",
                    "body_type": motion_body,
                    "motion_contract": ("articulated_aerial" if motion_body in ("flying", "floating") else
                                        "articulated_locomotion" if act in ("walk", "run") and motion_body not in NON_STRIDING else
                                        "subtle_idle" if act == "idle" else ""),
                })

            for d in directions:
                cname = f"{act}_{d}"
                if d not in affected_dirs and cname in prev_clips_by_name:
                    clips_records.append(prev_clips_by_name[cname])
    if proc_acts:
        for act in proc_acts:
            for d in directions:
                cname = f"{act}_{d}"
                if d not in affected_dirs and cname in prev_clips_by_name:
                    clips_records.append(prev_clips_by_name[cname])
                    continue
                crec = directional_character.synthesize_procedural_directional_clip(
                    dir_imgs[d],
                    anims_dir,
                    clip_name=cname,
                    action=act,
                    direction=d,
                    frame_count=target_frames,
                    cell_size=csz,
                    fps=fps_val,
                    pixel_crisp=is_px,
                )
                crec["source_kind"] = f"mirrored_{mirror_map[d]}" if d in mirror_map else "fast_procedural"
                clips_records.append(crec)

    if not gpu_acts and summary_out is not None:
        summary_out.write_text(json.dumps({"ok": True, "animations": [], "stills": []}, indent=2), encoding="utf-8")

    total_wall = round(time.perf_counter() - t0, 2)
    kit["anim_mode"] = eff_anim_mode
    kit["directions"] = updated_dirs
    kit["turnaround_sheet_file"] = strip_rel
    kit["clips"] = clips_records
    kit["status"] = "ready"
    gen_jobs = list(kit.get("generation_jobs") or [])
    if eff_job_id not in gen_jobs:
        gen_jobs.append(eff_job_id)
    kit["generation_jobs"] = gen_jobs
    kit["gpu_timings"] = {
        "job_id": eff_job_id,
        "tier": tier,
        "anim_mode": eff_anim_mode,
        "unique_dirs_generated": len(gen_dirs),
        "mirrored_dirs": len(mirror_map),
        "clips_total": len(clips_records),
        "turnaround_wall_s": turnaround_wall_s,
        "anim_wall_s": anim_wall_s,
        "wall_total_s": total_wall,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    directional_character.run_directional_character_qa(kdir, kit)
    updated = directional_character.save_directional_kit_raw(DIR_ROOT, kit)
    print(f"[DirChar] Complete for {kit['id']} ({len(updated_dirs)} dirs, {len(clips_records)} clips) in {total_wall}s", flush=True)
    return updated



def _try_replace_hero_view(
    *, hero_alt: dict[str, Any], hf: str, rr_by_name: dict[str, Any], kit_id: str, jdir: Path,
    dir_imgs: dict[str, Image.Image], neighbors_of: dict[str, list[str]], mirror_map: dict[str, str],
    csz: int, is_px: bool, core_h: Any, archetype: str,
    accepted_raw: dict[str, Image.Image] | None = None,
) -> bool:
    """Swap the reused hero for its strict regenerated view only if that un-collapses the pair.

    The user's own hero image is kept whenever it is already distinct from its neighbours.
    """
    h_other = str(hero_alt["other"])
    rec = rr_by_name.get(f"{kit_id}_dir_{hf}_heroalt", {})
    cand_str = rec.get("cutout_png") or rec.get("raw_png")
    if not (cand_str and Path(cand_str).is_file()):
        return False
    with Image.open(cand_str) as cim:
        raw_candidate = cim.convert("RGBA")
        cand = directional_character.normalize_direction_sprite(
            raw_candidate, csz, pixel_crisp=is_px, target_core_height_px=core_h, max_width_ratio=0.94
        )
    cand, flipped = directional_character.align_to_reference_facing(cand, dir_imgs[hf], archetype)
    paths: dict[str, Path] = {}
    for key in {hf, h_other, *neighbors_of.get(hf, [])}:
        if key in dir_imgs:
            paths[key] = jdir / f"_heroalt_current_{key}.png"
            dir_imgs[key].save(paths[key], "PNG")
    cand_path = jdir / f"_heroalt_{hf}.png"
    cand.save(cand_path, "PNG")
    measure = directional_character.measure_direction_pair_similarity
    collapsed = directional_character.angle_pair_collapsed
    before = measure(paths[hf], paths[h_other])
    if not collapsed(before):
        print(f"[DirChar] Hero {hf.upper()} kept: {h_other.upper()} reroll already separated the pair", flush=True)
        return False
    after = measure(cand_path, paths[h_other])
    blocked = [nb for nb in neighbors_of.get(hf, [])
               if nb != h_other and nb not in mirror_map and nb in paths and collapsed(measure(cand_path, paths[nb]))]
    if collapsed(after) or blocked:
        print(f"[DirChar] Hero {hf.upper()} kept: strict view did not separate it (vs {h_other.upper()} "
              f"rgb_mad {before['rgb_mad']} -> {after['rgb_mad']}, collapsed with {blocked or 'none'})", flush=True)
        return False
    print(f"[DirChar] Hero {hf.upper()} replaced by strict {hf.upper()} view (it duplicated {h_other.upper()}): "
          f"rgb_mad {before['rgb_mad']} -> {after['rgb_mad']}{', mirrored to match hero facing' if flipped else ''}", flush=True)
    dir_imgs[hf] = cand
    if accepted_raw is not None:
        accepted_raw[hf] = directional_character.mirror_sprite_horizontal(raw_candidate) if flipped else raw_candidate
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate 2/4/8-direction character turnaround & animations")
    ap.add_argument("kit_id")
    ap.add_argument("--only-directions", default="", help="Comma-separated directions to regenerate (e.g. n,nw)")
    ap.add_argument("--seed", type=int, default=21101)
    ap.add_argument("--tier", choices=["fast8", "pbr20"], default="fast8")
    ap.add_argument("--anim-mode", choices=["auto", "gpu_wan", "fast_procedural", "keyframe_sprites"], default="auto")
    ap.add_argument("--procedural-idle", action="store_true", help="Keep idle animations procedural even when anim-mode is gpu_wan")
    ap.add_argument("--resume-digest", default="")
    ap.add_argument("--stage-only", choices=["all", "a", "b"], default="all", help="Run full kit (all), Stage A turnarounds only (a), or Stage B animations only (b)")
    ap.add_argument("--job-id", default="")
    ap.add_argument("--summary-out", type=Path, default=None)
    args = ap.parse_args()
    only_dirs = [x.strip() for x in str(args.only_directions or "").split(",") if x.strip()] or None
    run_generation(
        args.kit_id,
        only_directions=only_dirs,
        seed=args.seed,
        tier=args.tier,
        anim_mode=args.anim_mode,
        procedural_idle=bool(args.procedural_idle),
        stage_only=args.stage_only,
        resume_digest=args.resume_digest,
        job_id=args.job_id,
        summary_out=args.summary_out,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
