#!/usr/bin/env python3
"""Engine-ready export format generators (Godot 4 .tres/.tscn and Aseprite JSON)."""
from __future__ import annotations

from pathlib import Path
import os
import json
import re
import struct
from typing import Any
import zipfile
import zlib

STORED_ZIP_SUFFIXES = frozenset({".png", ".gif", ".webp", ".jpg", ".jpeg", ".mp4", ".webm", ".ogg"})


def pack_directory(path: Path) -> Path:
    """Allow nested Unity and Godot files to exceed MAX_PATH on native Windows."""
    absolute = path.resolve()
    if os.name != "nt":
        return absolute
    name = str(absolute)
    if name.startswith("\\\\?\\"):
        return absolute
    if name.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + name[2:])
    return Path("\\\\?\\" + name)


def zip_compression_for(name_or_path: str | Path) -> int:
    """Use ZIP_STORED for already-compressed media assets and ZIP_DEFLATED for metadata/code."""
    return zipfile.ZIP_STORED if Path(name_or_path).suffix.lower() in STORED_ZIP_SUFFIXES else zipfile.ZIP_DEFLATED

KNOWN_CLIP_SUFFIXES = (
    "transition_one_way",
    "walk_around",
    "turn180",
    "attack",
    "idle",
    "walk",
    "run",
    "hurt",
    "jump",
    "death",
)
_CLIP_SUFFIX_ALIASES: dict[str, str] = {
    "walk_cycle": "walk",
}
COMPASS_DIRS = ("n", "ne", "e", "se", "s", "sw", "w", "nw")


def normalize_godot_res_root(raw_root: str, pack_slug: str) -> str:
    """Normalize a Godot 4 resource root path into `res://<subpath>` without trailing slash."""
    cleaned = str(raw_root or "").strip().replace("\\", "/")
    if cleaned.startswith("res://"):
        cleaned = cleaned[len("res://"):]
    parts = [seg for seg in cleaned.split("/") if seg and seg not in (".", "..")]
    if not parts:
        safe_slug = re.sub(r"[^A-Za-z0-9_-]+", "_", str(pack_slug or "pack")).strip("_") or "pack"
        return f"res://assets/{safe_slug}"
    return "res://" + "/".join(parts)


def character_resource_root(root: str, character_id: str, name: str) -> str:
    # Display names and pack versions can change independently of the character ID.
    return normalize_godot_res_root(root, f"{character_id or name}_pack")


def infer_anim_clip_name(name: str) -> str:
    """Extract canonical clip name from `<asset>_<clip>[_<dir>]` when recognized, else `default`."""
    lower = str(name or "").strip().lower()
    for alias_suf, target_clip in _CLIP_SUFFIX_ALIASES.items():
        if lower == alias_suf or lower.endswith(f"_{alias_suf}"):
            return target_clip
    for suffix in KNOWN_CLIP_SUFFIXES:
        if lower == suffix or lower.endswith(f"_{suffix}"):
            return suffix
    for d in COMPASS_DIRS:
        tail = f"_{d}"
        if lower.endswith(tail):
            stem = lower[:-len(tail)]
            for alias_suf, target_clip in _CLIP_SUFFIX_ALIASES.items():
                if stem == alias_suf or stem.endswith(f"_{alias_suf}"):
                    return f"{target_clip}_{d}"
            for suffix in KNOWN_CLIP_SUFFIXES:
                if stem == suffix or stem.endswith(f"_{suffix}"):
                    return f"{suffix}_{d}"
    return "default"


def to_pascal_node_name(name: str) -> str:
    """Convert snake/kebab identifier into a valid PascalCase Godot node name."""
    tokens = [tok for tok in re.split(r"[^A-Za-z0-9]+", str(name or "")) if tok]
    if not tokens:
        return "SpriteAsset"
    joined = "".join(tok[0].upper() + tok[1:] for tok in tokens)
    if joined[0].isdigit():
        return f"Sprite{joined}"
    return joined


def _format_half_offset(height: int) -> str:
    half = height / 2.0
    if half.is_integer():
        return str(-int(half))
    return f"{-half:.1f}"


def _grid_from_sheet_size(sheet_size: tuple[int, int]) -> tuple[int, int, list[dict[str, int]]]:
    sw, sh = int(sheet_size[0]), int(sheet_size[1])
    cols = 4 if sw >= 512 and sw % 4 == 0 else 1
    cell_w = max(1, sw // cols)
    rows = max(1, sh // cell_w) if sh % cell_w == 0 else 1
    cell_h = max(1, sh // rows)
    frames = [
        {"index": r * cols + c, "x": c * cell_w, "y": r * cell_h, "w": cell_w, "h": cell_h}
        for r in range(rows)
        for c in range(cols)
    ]
    return cell_w, cell_h, frames


def ensure_anim_metadata(
    name: str,
    sheet_path: Path,
    anim_json_path: Path | None,
    fallback_meta: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], tuple[int, int]]:
    """Load `<name>_animation.json` or synthesize equivalent grid metadata from the PNG sheet."""
    import json
    from PIL import Image

    with Image.open(sheet_path) as im:
        sheet_size = (int(im.width), int(im.height))

    if anim_json_path and anim_json_path.is_file():
        data = json.loads(anim_json_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("frames"):
            return data, sheet_size

    cell_w, cell_h, frames = _grid_from_sheet_size(sheet_size)
    fb = fallback_meta or {}
    return {
        "formatVersion": 1,
        "name": name,
        "spriteSheet": sheet_path.name,
        "cellWidth": cell_w,
        "cellHeight": cell_h,
        "columns": max(1, sheet_size[0] // cell_w),
        "rows": max(1, sheet_size[1] // cell_h),
        "frameCount": len(frames),
        "fps": int(fb.get("fps") or 12),
        "loop": bool(fb.get("loop", True)),
        "anchor": str(fb.get("anchor") or "bottom-center"),
        "frames": frames,
    }, sheet_size


def _read_pivot_xy(data: dict[str, Any] | None) -> tuple[float | None, float | None]:
    if not isinstance(data, dict):
        return None, None
    raw_px = data.get("pivot_x") if data.get("pivot_x") is not None else data.get("pivotX")
    raw_py = data.get("pivot_y") if data.get("pivot_y") is not None else data.get("pivotY")
    try:
        px = float(raw_px) if raw_px is not None else None
        py = float(raw_py) if raw_py is not None else None
        return px, py
    except (TypeError, ValueError):
        return None, None


def resolve_frame_duration_ms(fr: dict[str, Any], fps: float, tick_rate: int = 60) -> float:
    """Resolve an individual frame's millisecond duration from durationTicks/durationMs/duration."""
    eff_fps = max(1.0, float(fps or 12.0))
    default_ms = 1000.0 / eff_fps
    raw_ticks = fr.get("durationTicks") if fr.get("durationTicks") is not None else fr.get("duration_ticks")
    if raw_ticks is not None:
        try:
            eff_tr = max(12, int(tick_rate or 60))
            return max(1.0, float(raw_ticks) * 1000.0 / float(eff_tr))
        except (TypeError, ValueError):
            pass
    raw_ms = fr.get("duration_ms") if fr.get("duration_ms") is not None else fr.get("durationMs")
    if raw_ms is not None:
        try:
            if fr.get("duration") is not None:
                # Older sheets serialized round(round(1000/fps) * multiplier).
                rel = float(fr["duration"])
                if float(raw_ms) == max(20, round(round(default_ms) * rel)):
                    return max(1.0, default_ms * rel)
            return max(1.0, float(raw_ms))
        except (TypeError, ValueError):
            pass
    if fr.get("duration") is not None:
        try:
            return max(1.0, float(fr["duration"]) * default_ms)
        except (TypeError, ValueError):
            pass
    return max(1.0, default_ms)


def resolve_godot_frame_duration(fr: dict[str, Any], fps: float, tick_rate: int = 60) -> float:
    """Resolve Godot 4 SpriteFrames per-frame relative `duration` multiplier."""
    eff_fps = max(1.0, float(fps or 12.0))
    return max(0.05, resolve_frame_duration_ms(fr, eff_fps, tick_rate) * eff_fps / 1000.0)


def build_aseprite_json(anim_json: dict[str, Any], sheet_size: tuple[int, int]) -> dict[str, Any]:
    """Emit standard Aseprite JSON array format compatible with importers, trimmed atlases & frame tags."""
    frames_in = anim_json.get("frames") or []
    fps = max(1, int(anim_json.get("fps") or 12))
    tick_rate = max(12, int(anim_json.get("tickRate") or 60))
    name = str(anim_json.get("name") or "animation")
    clip_name = infer_anim_clip_name(name)
    if anim_json.get("sourceKind") == "imported_sheet" and clip_name == "default" and name:
        clip_name = re.sub(r"[^A-Za-z0-9_]+", "_", name.strip().lower()).strip("_") or "default"
    sheet_image = str(anim_json.get("spriteSheet") or f"{name}_sheet.png")

    frames_out: list[dict[str, Any]] = []
    cw_ref = int(anim_json.get("cellWidth") or 256)
    ch_ref = int(anim_json.get("cellHeight") or 256)
    pivot_w = cw_ref
    pivot_h = ch_ref
    for idx, fr in enumerate(frames_in):
        x = int(fr.get("x", 0))
        y = int(fr.get("y", 0))
        w = int(fr.get("w", cw_ref))
        h = int(fr.get("h", ch_ref))
        src_w = int(fr.get("sourceWidth") or (cw_ref if fr.get("trimmed") else w))
        src_h = int(fr.get("sourceHeight") or (ch_ref if fr.get("trimmed") else h))
        trim_x = int(fr.get("trimX", fr.get("marginLeft", 0)))
        trim_y = int(fr.get("trimY", fr.get("marginTop", 0)))
        is_trimmed = bool(
            fr.get("trimmed")
            or trim_x > 0
            or trim_y > 0
            or src_w != w
            or src_h != h
        )
        pivot_w, pivot_h = src_w, src_h
        fr_dur = max(1, int(round(resolve_frame_duration_ms(fr, float(fps), tick_rate))))
        frames_out.append({
            "filename": f"{name}_{idx:04d}.png",
            "frame": {"x": x, "y": y, "w": w, "h": h},
            "rotated": False,
            "trimmed": is_trimmed,
            "spriteSourceSize": {"x": trim_x, "y": trim_y, "w": w, "h": h},
            "sourceSize": {"w": src_w, "h": src_h},
            "duration": max(1, fr_dur),
        })

    tag_dir = "pingpong" if bool(anim_json.get("pingpong", False)) else "forward"
    frame_tags = (
        [{"name": clip_name, "from": 0, "to": len(frames_out) - 1, "direction": tag_dir}]
        if frames_out
        else []
    )
    anchor_str = str(anim_json.get("anchor") or "bottom-center").strip().lower()
    pad_margin = int(anim_json.get("padMargin") or 0)
    raw_px, raw_py = _read_pivot_xy(anim_json)
    piv_x = int(round((raw_px if raw_px is not None else 0.5) * pivot_w))
    if raw_py is not None:
        piv_y = int(round(raw_py * pivot_h))
    elif anchor_str == "bottom-center":
        piv_y = max(0, pivot_h - pad_margin)
    else:
        piv_y = pivot_h // 2
    slices = (
        [{"name": "pivot", "color": "#0000ffff", "keys": [{"frame": 0, "bounds": {"x": 0, "y": 0, "w": pivot_w, "h": pivot_h}, "pivot": {"x": piv_x, "y": piv_y}}]}]
        if frames_out
        else []
    )
    return {
        "frames": frames_out,
        "meta": {
            "app": "GameAssetStudio",
            "version": "1.0",
            "image": sheet_image,
            "format": "RGBA8888",
            "size": {"w": int(sheet_size[0]), "h": int(sheet_size[1])},
            "scale": "1",
            "frameTags": frame_tags,
            "slices": slices,
        },
    }


def _append_clip_atlas_entries(
    anim_json: dict[str, Any],
    ext_res_id: str,
    sub_prefix: str,
    sub_lines: list[str],
    clip_name: str,
) -> dict[str, Any]:
    frames_in = anim_json.get("frames") or []
    fps = float(anim_json.get("fps") or 12)
    loop_str = "true" if bool(anim_json.get("loop", True)) else "false"
    frame_entries: list[str] = []
    for idx, fr in enumerate(frames_in):
        sub_id = f"{sub_prefix}_{idx}" if sub_prefix else f"AtlasTexture_{idx}"
        x = int(fr.get("x", 0))
        y = int(fr.get("y", 0))
        w = int(fr.get("w", anim_json.get("cellWidth", 256)))
        h = int(fr.get("h", anim_json.get("cellHeight", 256)))

        margin_line: str | None = None
        gm = fr.get("godotMargin")
        if isinstance(gm, (list, tuple)) and len(gm) == 4:
            mx, my, mw, mh = int(gm[0]), int(gm[1]), int(gm[2]), int(gm[3])
            if mx > 0 or my > 0 or mw > 0 or mh > 0:
                margin_line = f"margin = Rect2({mx}, {my}, {mw}, {mh})"
        elif fr.get("trimmed") or fr.get("sourceWidth") or fr.get("sourceHeight"):
            mx = int(fr.get("trimX", fr.get("marginLeft", 0)))
            my = int(fr.get("trimY", fr.get("marginTop", 0)))
            src_w = int(fr.get("sourceWidth", w))
            src_h = int(fr.get("sourceHeight", h))
            mw = max(0, src_w - w)
            mh = max(0, src_h - h)
            if mx > 0 or my > 0 or mw > 0 or mh > 0:
                margin_line = f"margin = Rect2({mx}, {my}, {mw}, {mh})"

        sub_lines.extend([
            f'[sub_resource type="AtlasTexture" id="{sub_id}"]',
            f'atlas = ExtResource("{ext_res_id}")',
            f"region = Rect2({x}, {y}, {w}, {h})",
        ])
        if margin_line is not None:
            sub_lines.append(margin_line)
            sub_lines.append("filter_clip = true")
        sub_lines.append("")
        tick_rate = max(12, int(anim_json.get("tickRate") or 60))
        dur = resolve_godot_frame_duration(fr, fps, tick_rate)
        if abs(dur - 1.0) < 1e-6:
            dur_str = "1.0"
        elif abs(dur * 100.0 - round(dur * 100.0)) < 1e-4:
            dur_str = f"{dur:.2f}"
        else:
            dur_str = f"{dur:.6f}".rstrip("0").rstrip(".") or "0.05"
        frame_entries.append(
            "{\n"
            f'"duration": {dur_str},\n'
            f'"texture": SubResource("{sub_id}")\n'
            "}"
        )
    return {
        "clip_name": clip_name,
        "frames_block": ", ".join(frame_entries),
        "loop_str": loop_str,
        "fps": fps,
        "frame_count": len(frames_in),
    }


def build_godot_spriteframes_tres(
    anim_json: dict[str, Any],
    sheet_rel_path: str,
    godot_res_root: str,
) -> tuple[str, str]:
    """Build Godot 4 SpriteFrames `.tres` resource text referencing AtlasTexture slices."""
    name = str(anim_json.get("name") or "animation")
    clip_name = str(anim_json.get("clip_name") or name)
    text, _ = build_godot_combined_spriteframes_tres(
        [{"clip_name": clip_name, "sheet_rel_path": sheet_rel_path, "anim_json": anim_json}],
        godot_res_root,
    )
    return text, clip_name


def build_godot_combined_spriteframes_tres(
    clips: list[dict[str, Any]],
    godot_res_root: str,
) -> tuple[str, list[str]]:
    """Build a single Godot 4 SpriteFrames `.tres` combining multiple named animation clips."""
    if not clips:
        raise ValueError("At least one animation clip is required to build combined SpriteFrames")

    ext_lines: list[str] = []
    sub_lines: list[str] = []
    anim_blocks: list[str] = []
    clip_names: list[str] = []
    total_frames = 0
    used_names: set[str] = set()
    used_resources: set[str] = set()

    for idx, clip in enumerate(clips):
        anim_json = clip["anim_json"]
        raw_clip = str(clip.get("clip_name") or anim_json.get("name") or "default")
        safe_clip = re.sub(r"[^A-Za-z0-9_]+", "_", raw_clip).strip("_") or f"clip_{idx}"
        cand_clip = raw_clip
        suffix = 2
        while cand_clip in used_names:
            cand_clip = f"{raw_clip}_{suffix}"
            suffix += 1
        used_names.add(cand_clip)
        clip_names.append(cand_clip)

        ext_id = f"{idx + 1}_sheet_{safe_clip}"
        sheet_res = f"{godot_res_root.rstrip('/')}/{str(clip['sheet_rel_path']).lstrip('/')}"
        ext_lines.append(f'[ext_resource type="Texture2D" path="{sheet_res}" id="{ext_id}"]')

        resource_id = safe_clip
        suffix = 2
        while resource_id in used_resources:
            resource_id = f"{safe_clip}_{suffix}"
            suffix += 1
        used_resources.add(resource_id)
        sub_prefix = f"AtlasTexture_{resource_id}"
        entry = _append_clip_atlas_entries(anim_json, ext_id, sub_prefix, sub_lines, cand_clip)
        total_frames += entry["frame_count"]
        anim_blocks.append(
            "{\n"
            f'"frames": [{entry["frames_block"]}],\n'
            f'"loop": {entry["loop_str"]},\n'
            f'"name": &{json.dumps(entry["clip_name"], ensure_ascii=False)},\n'
            f'"speed": {entry["fps"]:.1f}\n'
            "}"
        )

    load_steps = len(clips) + total_frames + 1
    lines = [
        f'[gd_resource type="SpriteFrames" load_steps={load_steps} format=3]',
        "",
        *ext_lines,
        "",
        *sub_lines,
        "[resource]",
        f"animations = [{', '.join(anim_blocks)}]",
        "",
    ]
    return "\n".join(lines), clip_names


def _format_coord(val: float) -> str:
    if abs(val - round(val)) < 1e-6:
        return str(int(round(val)))
    return f"{val:.1f}"


def _painted_rows(path: Path, metadata=None):
    """Exclusive bottom of the half-opaque silhouette in untrimmed cell coordinates."""
    from PIL import Image
    with Image.open(path) as im:
        alpha = im.convert("RGBA").getchannel("A").point(lambda v: 255 if v >= 128 else 0)
    bottoms = []
    for frame in (metadata or {}).get("frames") or [{}]:
        x, y = int(frame.get("x", 0)), int(frame.get("y", 0))
        box = alpha.crop((x, y, x+int(frame.get("w", alpha.width)), y+int(frame.get("h", alpha.height)))).getbbox()
        bottoms.append(box[3] + int(frame.get("trimY", frame.get("marginTop", 0))) if box else None)
    return bottoms


def painted_bottom(path: Path, metadata=None):
    return max(filter(None, _painted_rows(path, metadata)), default=None)


def godot_grounded_clip(path: Path, metadata, shared_origin=None):
    """Place AtlasTextures against one scene origin without changing source art."""
    rows = _painted_rows(path, metadata)
    contact = max(filter(None, rows), default=None)
    if (contact is None or metadata.get("anchor", "bottom-center") not in ("bottom-center", "rear-foot")
            or any(metadata.get(k) is not None for k in ("pivot_x", "pivot_y", "pivotX", "pivotY"))):
        return metadata, None
    height = int(metadata.get("cellHeight", 256))
    origin = contact - height / 2
    shift = round(shared_origin - origin) if shared_origin is not None else 0
    # Preserve intentional lifts, jumps and strides. Correct small planted-action jitter only.
    idle = re.search(r"(?i)(?:^|[_ -])(?:idle|stand)(?:$|[_ -])", str(metadata.get("clip_name") or metadata.get("name")))
    floor = metadata.get("canonicalFootY")
    tolerance = max(1, round(height * .012))
    planted = (metadata.get("action") in ("attack", "ram", "tap")
               and isinstance(floor, (int, float)) and all(rows)
               and max(abs(row-floor) for row in rows) <= tolerance
               and contact - min(rows) <= tolerance)
    snap = planted or (idle and all(rows) and contact - min(rows) <= 2)
    frames = []
    for frame, row in zip(metadata.get("frames", []), rows):
        dy = shift + (contact - row if snap else 0)
        if dy:
            width = int(frame.get("w", metadata.get("cellWidth", 256)))
            h = int(frame.get("h", height))
            margin = frame.get("godotMargin") or [
                int(frame.get("trimX", 0)), int(frame.get("trimY", 0)),
                max(0, int(frame.get("sourceWidth", width)) - width),
                max(0, int(frame.get("sourceHeight", h)) - h),
            ]
            top = margin[1] + dy
            # Expand equally on both sides if an untrimmed frame has no spare
            # padding. Centering cancels the expansion, leaving only dy.
            pad = max(0, -top, top - margin[3])
            frame = dict(frame, godotMargin=[margin[0], top + pad, margin[2], margin[3] + 2 * pad])
        frames.append(frame)
    return dict(metadata, frames=frames), contact


def _resolve_pivot_offset(
    width: int,
    height: int,
    anchor: str,
    pivot_x: float | None = None,
    pivot_y: float | None = None,
    pad_margin: int = 0,
    contact_y: int | None = None,
) -> tuple[str, str] | None:
    if pivot_x is not None and pivot_y is not None:
        ox = (0.5 - float(pivot_x)) * float(width)
        oy = (0.5 - float(pivot_y)) * float(height)
        return _format_coord(ox), _format_coord(oy)
    if str(anchor or "").strip().lower() in ("bottom-center", "rear-foot"):
        contact = height - max(0, int(pad_margin)) if contact_y is None else contact_y
        oy = height * 0.5 - contact
        return "0", _format_coord(oy)
    return None


def build_godot_character_scene_tscn(
    character_name: str,
    frames_res_path: str,
    default_clip: str,
    cell_height: int,
    anchor: str,
    *,
    cell_width: int | None = None,
    pivot_x: float | None = None,
    pivot_y: float | None = None,
    pixel_crisp: bool = False,
    pad_margin: int = 0,
    contact_y: int | None = None,
) -> str:
    """Build Godot 4 AnimatedSprite2D `.tscn` referencing a combined character SpriteFrames resource."""
    return build_godot_animated_scene_tscn(
        character_name,
        frames_res_path,
        default_clip,
        cell_height,
        anchor,
        cell_width=cell_width,
        pivot_x=pivot_x,
        pivot_y=pivot_y,
        pixel_crisp=pixel_crisp,
        pad_margin=pad_margin, contact_y=contact_y,
    )


def build_godot_animated_scene_tscn(
    name: str,
    frames_res_path: str,
    clip_name: str,
    cell_height: int,
    anchor: str,
    *,
    cell_width: int | None = None,
    pivot_x: float | None = None,
    pivot_y: float | None = None,
    pixel_crisp: bool = False,
    pad_margin: int = 0,
    contact_y: int | None = None,
) -> str:
    """Build Godot 4 AnimatedSprite2D `.tscn` scene referencing a SpriteFrames `.tres` resource."""
    node_name = to_pascal_node_name(name)
    lines = [
        '[gd_scene load_steps=2 format=3]',
        "",
        f'[ext_resource type="SpriteFrames" path="{frames_res_path}" id="1_frames"]',
        "",
        f'[node name="{node_name}" type="AnimatedSprite2D"]',
        *(["texture_filter = 1"] if pixel_crisp else []),
        'sprite_frames = ExtResource("1_frames")',
        f'animation = &{json.dumps(clip_name, ensure_ascii=False)}',
        f'autoplay = {json.dumps(clip_name, ensure_ascii=False)}',
    ]
    w_eff = int(cell_width) if cell_width else int(cell_height)
    off = _resolve_pivot_offset(w_eff, int(cell_height), anchor, pivot_x=pivot_x, pivot_y=pivot_y, pad_margin=pad_margin, contact_y=contact_y)
    if off is not None:
        lines.append(f"offset = Vector2({off[0]}, {off[1]})")
    lines.append("")
    return "\n".join(lines)


def build_godot_still_scene_tscn(
    name: str,
    sprite_rel_path: str,
    godot_res_root: str,
    height: int,
    *,
    width: int | None = None,
    material_maps: dict[str, str] | None = None,
    pivot_x: float | None = None,
    pivot_y: float | None = None,
    pixel_crisp: bool = False,
    contact_y: int | None = None,
) -> str:
    """Build Godot 4 Sprite2D `.tscn` scene with normalized pivot or bottom-centered offset."""
    node_name = to_pascal_node_name(name)
    root_clean = godot_res_root if godot_res_root.endswith("://") else godot_res_root.rstrip("/")
    sep = "" if root_clean.endswith("://") else "/"
    tex_res = f"{root_clean}{sep}{sprite_rel_path.lstrip('/')}"
    w_eff = int(width) if width else int(height)
    off = _resolve_pivot_offset(w_eff, int(height), "bottom-center", pivot_x=pivot_x, pivot_y=pivot_y, contact_y=contact_y)
    assert off is not None
    lines = [
        '[gd_scene load_steps=2 format=3]',
        "",
        f'[ext_resource type="Texture2D" path="{tex_res}" id="1_tex"]',
        "",
        f'[node name="{node_name}" type="Sprite2D"]',
        *(["texture_filter = 1"] if pixel_crisp else []),
        'texture = ExtResource("1_tex")',
        f"offset = Vector2({off[0]}, {off[1]})",
        "",
    ]
    if material_maps:
        extra = [f'[ext_resource type="Texture2D" path="{root_clean}{sep}{material_maps["normal"]}" id="2_normal"]']
        glow = material_maps.get("emissive")
        if glow:
            extra.append(f'[ext_resource type="Texture2D" path="{root_clean}{sep}{glow}" id="3_glow"]')
        extra.extend(["", '[sub_resource type="CanvasTexture" id="canvas"]',
                      'diffuse_texture = ExtResource("1_tex")', 'normal_texture = ExtResource("2_normal")'])
        if glow:
            extra.extend(["", '[sub_resource type="CanvasItemMaterial" id="light"]',
                          "blend_mode = 1", "light_mode = 1"])
        lines[0] = f'[gd_scene load_steps={6 if glow else 4} format=3]'
        lines[lines.index('texture = ExtResource("1_tex")')] = 'texture = SubResource("canvas")'
        lines[3:3] = extra
        if glow:
            lines.extend(['[node name="Emission" type="Sprite2D" parent="."]',
                          'material = SubResource("light")', 'texture = ExtResource("3_glow")',
                          f"offset = Vector2({off[0]}, {off[1]})", ""])
    return "\n".join(lines)


def classify_godot_texture_role(rel_path: str) -> str:
    """Classify a PNG's Godot 4 import role (`normal`, `roughness`, `data_linear`, `emissive`, `tile`, `sprite`)."""
    norm = str(rel_path or "").strip().replace("\\", "/").lower()
    fname = norm.rsplit("/", 1)[-1]
    if fname.endswith("_normal.png") or "_normal." in fname:
        return "normal"
    if fname.endswith("_roughness.png"):
        return "roughness"
    if fname.endswith(("_specular.png", "_height.png", "_mask.png", "_depth.png", "_ao.png", "_metallic.png")):
        return "data_linear"
    if fname.endswith("_emissive.png"):
        return "emissive"
    if (
        fname.startswith(("tile_", "atlas_", "backdrop"))
        or "/tiles/" in f"/{norm}"
        or "/backdrops/" in f"/{norm}"
    ):
        return "tile"
    return "sprite"


def build_godot_texture_import_file(
    rel_res_path: str,
    *,
    role: str = "sprite",
    pixel_crisp: bool = False,
    mipmaps: bool = False,
) -> str:
    """Build a valid Godot 4 `.png.import` sidecar (`CompressedTexture2D`) with lossless 2D/PBR defaults.

    Omits local `.godot/imported/*.ctex` cache paths so Godot compiles `.ctex` on first scan while
    strictly honoring our lossless, normal-map, roughness, alpha-border, and 3D-detection flags.
    """
    src_res = str(rel_res_path or "").strip()
    if not src_res.startswith("res://"):
        src_res = "res://" + src_res.lstrip("/")

    r = str(role or "sprite").strip().lower()
    is_normal = r == "normal"
    is_roughness = r == "roughness"
    is_data = is_normal or is_roughness or r in ("data_linear", "emissive", "tile")

    normal_flag = 1 if is_normal else 0
    roughness_mode = 5 if is_roughness else 0  # 5 = Grayscale roughness, 0 = Disabled
    gen_mipmaps = bool(mipmaps) and not pixel_crisp and not is_data
    fix_alpha = (r == "sprite") and not pixel_crisp

    lines = [
        "[remap]",
        "",
        'importer="texture"',
        'type="CompressedTexture2D"',
        "",
        "[deps]",
        "",
        f'source_file="{src_res}"',
        "",
        "[params]",
        "",
        "compress/mode=0",
        "compress/high_quality=false",
        "compress/lossy_quality=0.7",
        "compress/hdr_compression=1",
        f"compress/normal_map={normal_flag}",
        "compress/channel_pack=0",
        f"mipmaps/generate={'true' if gen_mipmaps else 'false'}",
        "mipmaps/limit=-1",
        f"roughness/mode={roughness_mode}",
        'roughness/src_normal=""',
        f"process/fix_alpha_border={'true' if fix_alpha else 'false'}",
        "process/premult_alpha=false",
        "process/normal_map_invert_y=false",
        "process/hdr_as_srgb=false",
        "process/hdr_clamp_exposure=false",
        "process/size_limit=0",
        "detect_3d/compress_to=0",
        "",
    ]
    return "\n".join(lines)


def write_godot_import_sidecars_for_pack(
    pack_dir: Path,
    res_root: str,
    *,
    pixel_crisp: bool = False,
    skip_prefixes: tuple[str, ...] = ("unity/",),
    mipmaps: bool = False,
) -> list[str]:
    """Generate Godot 4 `.png.import` sidecar files next to every Godot PNG inside `pack_dir`."""
    root_clean = res_root if res_root.endswith("://") else res_root.rstrip("/")
    sep = "" if root_clean.endswith("://") else "/"
    written: list[str] = []
    for png_path in sorted(pack_dir.rglob("*.png")):
        if not png_path.is_file():
            continue
        rel = png_path.relative_to(pack_dir).as_posix()
        if any(rel.startswith(pref) for pref in skip_prefixes):
            continue
        role = classify_godot_texture_role(rel)
        res_path = f"{root_clean}{sep}{rel}"
        import_text = build_godot_texture_import_file(
            res_path,
            role=role,
            pixel_crisp=pixel_crisp,
            mipmaps=mipmaps,
        )
        sidecar_path = png_path.with_name(f"{png_path.name}.import")
        sidecar_path.write_text(import_text, encoding="utf-8")
        written.append(f"{rel}.import")
    return written


def build_godot_readme(
    pack_id: str,
    godot_res_root: str,
    godot_files: list[str],
    aseprite_files: list[str],
) -> str:
    """Generate concise drop-in setup instructions for importing the exported pack into Godot 4."""
    rel_folder = godot_res_root[len("res://"):] if godot_res_root.startswith("res://") else godot_res_root
    lines = [
        f"# Godot 4 Drop-In Pack (`{pack_id}`)",
        "",
        "## Quick Import (Manual or Live Sync)",
        f"1. **Automatic Sync (Recommended):** Enable the `Spiffy Asset Studio Sync` addon (`addons/game_asset_studio_sync`) in Godot 4 and click **Sync Changed Assets** — no manual unzipping or import scripts required.",
        f"2. **Manual Extract:** Or extract this ZIP into `{rel_folder}/` inside your Godot 4 project so resource paths resolve under `{godot_res_root}/`.",
        "3. Pre-configured `.png.import` sidecars are included for lossless 2D compression, normal/roughness flags, and zero 3D-reimport surprises.",
        "4. Open or drag any scene under `godot/scenes/*.tscn` (`Sprite2D` or `AnimatedSprite2D`) directly into your game level.",
        "5. Animated scenes already reference `godot/animations/*_frames.tres` (including `AtlasTexture.margin` when trimmed atlases are enabled) with `autoplay` configured.",
        "",
        "## Included Engine Files",
    ]
    for gf in godot_files:
        lines.append(f"- `{gf}`")
    if aseprite_files:
        lines.append("")
        lines.append("## Aseprite Metadata")
        for af in aseprite_files:
            lines.append(f"- `{af}`")
    lines.append("")
    return "\n".join(lines)


def build_unity_pack_files(
    pack_dir: Path,
    slug: str,
    sprites_meta: list[dict[str, Any]],
    combined_clips: list[dict[str, Any]],
    *,
    pixel_crisp: bool = False,
) -> list[str]:
    """Generate Unity .png.meta sprite slicing, .anim clips, and Editor importer C# script inside a pack."""
    import shutil
    from PIL import Image
    try:
        from studio_runtime import engine_integrations  # noqa: PLC0415
    except ImportError:
        import engine_integrations  # type: ignore[no-redef]

    u_root_rel = f"unity/Assets/GameAssetStudio/Packs/{slug}"
    u_tex_dir = pack_dir / u_root_rel / "Textures"
    u_anim_dir = pack_dir / u_root_rel / "Animations"
    u_ed_dir = pack_dir / "unity" / "Assets" / "Editor"
    u_tex_dir.mkdir(parents=True, exist_ok=True)
    u_anim_dir.mkdir(parents=True, exist_ok=True)
    u_ed_dir.mkdir(parents=True, exist_ok=True)

    unity_files: list[str] = []
    unity_clips: list[str] = []
    used_textures: set[str] = set()

    def texture_path(src: Path) -> Path:
        name = src.name
        number = 1
        while name.casefold() in used_textures:
            number += 1
            name = f"{src.stem}_{number}{src.suffix}"
        used_textures.add(name.casefold())
        return u_tex_dir / name

    for sp in sprites_meta:
        rel_src = str(sp.get("file") or "")
        src_p = (pack_dir / rel_src).resolve()
        if not rel_src or not src_p.is_file():
            continue
        dst_p = texture_path(src_p)
        shutil.copy2(src_p, dst_p)
        with Image.open(dst_p) as sim:
            sw, sh = sim.size
        sguid = engine_integrations.deterministic_guid(f"pack:{slug}:sprite:{sp.get('id') or src_p.stem}")
        secondary = []
        for channel, rel in sp.get("material_maps", {}).items():
            if channel not in ("normal", "emissive"):
                continue
            from studio_runtime import material_maps
            path = texture_path(pack_dir / rel)
            shutil.copyfile(pack_dir / rel, path)
            guid = engine_integrations.deterministic_guid(f"{sguid}:{channel}")
            normal = channel == "normal"
            path.with_suffix(".png.meta").write_text(material_maps._unity_tex_meta(
                guid, is_normal=normal, srgb=not normal, is_sprite=False), encoding="utf-8")
            secondary.append(("_NormalMap" if normal else "_EmissiveTex", guid))
            relative = path.relative_to(pack_dir).as_posix()
            unity_files.extend([relative, relative + ".meta"])
        sp_px, sp_py = _read_pivot_xy(sp)
        meta_txt, _ = engine_integrations.build_unity_sprite_meta(
            sguid,
            width=sw,
            height=sh,
            frames=[{"x": 0, "y": 0, "w": sw, "h": sh}],
            ppu=100,
            pivot_x=sp_px if sp_px is not None else 0.5,
            pivot_y=sp_py if sp_py is not None else (painted_bottom(dst_p) or sh*.9)/sh,
            pixel_crisp=pixel_crisp,
            sprite_prefix=str(sp.get("id") or src_p.stem),
        )
        if secondary:
            bindings = ["    secondaryTextures:"]
            for key, guid in secondary:
                bindings.extend([f"    - name: {key}", f"      texture: {{fileID: 2800000, guid: {guid}, type: 3}}"])
            meta_txt = meta_txt.replace("  secondarySpriteTextures: []", "\n".join(bindings))
        (u_tex_dir / f"{dst_p.name}.meta").write_text(meta_txt, encoding="utf-8")
        tex_rel = f"{u_root_rel}/Textures/{dst_p.name}"
        unity_files.extend([tex_rel, f"{tex_rel}.meta"])

    for clip in combined_clips:
        base = re.sub(r"[^A-Za-z0-9_-]+", "_", str(clip.get("clip_name") or "anim")).strip("_") or "anim"
        cname = base
        number = 1
        while cname.casefold() in {n.casefold() for n in unity_clips}:
            number += 1
            cname = f"{base}_{number}"
        srel = str(clip.get("sheet_rel_path") or "")
        src_p = (pack_dir / srel).resolve()
        if not srel or not src_p.is_file():
            continue
        dst_p = texture_path(src_p)
        shutil.copy2(src_p, dst_p)
        with Image.open(dst_p) as cim:
            sw, sh = cim.size
        aj = clip.get("anim_json") or {}
        frames = aj.get("frames") or []
        aj_px, aj_py = _read_pivot_xy(aj)
        if aj_py is None and frames and aj.get("anchor", "bottom-center") in ("bottom-center", "rear-foot"):
            contact = painted_bottom(dst_p, aj)
            if contact:
                aj_py = contact / int(aj.get("cellHeight") or frames[0].get("sourceHeight") or frames[0]["h"])
        sguid = engine_integrations.deterministic_guid(f"pack:{slug}:anim:{cname}")
        meta_txt, fids = engine_integrations.build_unity_sprite_meta(
            sguid,
            width=sw,
            height=sh,
            frames=frames,
            ppu=100,
            pivot_x=aj_px if aj_px is not None else 0.5,
            pivot_y=aj_py if aj_py is not None else 0.90,
            pixel_crisp=pixel_crisp,
            sprite_prefix=cname,
        )
        (u_tex_dir / f"{dst_p.name}.meta").write_text(meta_txt, encoding="utf-8")
        tex_rel = f"{u_root_rel}/Textures/{dst_p.name}"
        if tex_rel not in unity_files:
            unity_files.extend([tex_rel, f"{tex_rel}.meta"])
        anim_rel = f"{u_root_rel}/Animations/{cname}.anim"
        (pack_dir / anim_rel).write_text(
            engine_integrations.build_unity_anim_yaml(
                cname,
                sguid,
                fids,
                fps=int(aj.get("fps") or 12),
                loop=bool(aj.get("loop", True)),
            ),
            encoding="utf-8",
        )
        unity_files.append(anim_rel)
        unity_clips.append(cname)

    unity_files.extend(f"{u_root_rel}/Animations/{path}" for path in
                       engine_integrations.unity_controller(u_anim_dir, slug, unity_clips))
    pascal = engine_integrations.safe_cs_identifier(f"Import_{slug}", "ImportPack")
    cs_rel = f"unity/Assets/Editor/{pascal}.cs"
    (pack_dir / cs_rel).write_text(
        engine_integrations.build_unity_editor_importer_cs(
            pascal,
            f"Tools/GameAssetStudio/Packs/{pascal}",
            asset_root=f"Assets/GameAssetStudio/Packs/{slug}",
            clip_names=unity_clips,
        ),
        encoding="utf-8",
    )
    unity_files.append(cs_rel)
    return unity_files


def _ase_string(text: str) -> bytes:
    raw = str(text or "").encode("utf-8")[:65535]
    return struct.pack("<H", len(raw)) + raw


def _ase_chunk(chunk_type: int, payload: bytes) -> bytes:
    return struct.pack("<IH", 6 + len(payload), chunk_type) + payload


def build_aseprite_binary(
    frames: list[Any],
    *,
    durations_ms: list[int] | None = None,
    tags: list[dict[str, Any]] | None = None,
    palette_rgba: list[tuple[int, int, int, int]] | None = None,
    layer_name: str = "Sprite",
) -> bytes:
    """Serialize RGBA PIL Images into a compliant binary `.aseprite` (0xA5E0) multi-frame file."""
    from PIL import Image

    if not frames:
        raise ValueError("At least one frame is required to build .aseprite binary")
    rgba_frames = [im.convert("RGBA") for im in frames]
    w, h = rgba_frames[0].size
    norm_frames = [
        fr if fr.size == (w, h) else fr.resize((w, h), Image.Resampling.NEAREST)
        for fr in rgba_frames
    ]

    # Collect up to 256 palette entries if not explicitly supplied
    if palette_rgba is None:
        pal_set: list[tuple[int, int, int, int]] = [(0, 0, 0, 0)]
        seen_c = {(0, 0, 0, 0)}
        q = norm_frames[0].quantize(colors=255, method=Image.Quantize.FASTOCTREE).convert("RGBA")
        for _cnt, px in (q.getcolors(maxcolors=512) or []):
            rgba_px = (int(px[0]), int(px[1]), int(px[2]), int(px[3]))
            if rgba_px not in seen_c:
                seen_c.add(rgba_px)
                pal_set.append(rgba_px)
                if len(pal_set) >= 256:
                    break
        pal_entries = pal_set
    else:
        pal_entries = [(int(c[0]) & 255, int(c[1]) & 255, int(c[2]) & 255, int(c[3]) & 255) for c in palette_rgba[:256]]
        if not pal_entries:
            pal_entries = [(0, 0, 0, 0)]

    durs = list(durations_ms or [])
    while len(durs) < len(norm_frames):
        durs.append(100)

    # Build Frame chunks
    frame_blobs: list[bytes] = []
    for f_idx, fr in enumerate(norm_frames):
        chunks: list[bytes] = []
        if f_idx == 0:
            # 0x2019 New Palette Chunk
            p_head = struct.pack("<III8s", len(pal_entries), 0, len(pal_entries) - 1, b"\x00" * 8)
            p_body = b"".join(struct.pack("<HBBBB", 0, r, g, b, a) for r, g, b, a in pal_entries)
            chunks.append(_ase_chunk(0x2019, p_head + p_body))

            # 0x2004 Layer Chunk
            l_payload = struct.pack("<HHHHHHB3s", 3, 0, 0, 0, 0, 0, 255, b"\x00" * 3) + _ase_string(layer_name)
            chunks.append(_ase_chunk(0x2004, l_payload))

            # 0x2018 Tags Chunk
            clean_tags = [t for t in (tags or []) if isinstance(t, dict)]
            if clean_tags:
                dir_map = {"forward": 0, "reverse": 1, "pingpong": 2, "pingpong_reverse": 3}
                t_parts = [struct.pack("<H8s", len(clean_tags), b"\x00" * 8)]
                for tg in clean_tags:
                    f_from = max(0, min(len(norm_frames) - 1, int(tg.get("from", 0))))
                    f_to = max(f_from, min(len(norm_frames) - 1, int(tg.get("to", len(norm_frames) - 1))))
                    ldir = dir_map.get(str(tg.get("direction") or "forward").lower(), 0)
                    t_rgb = (240, 180, 75)
                    t_parts.append(
                        struct.pack(
                            "<HHBH6s3BB",
                            f_from, f_to, ldir, 0, b"\x00" * 6, t_rgb[0], t_rgb[1], t_rgb[2], 0
                        ) + _ase_string(str(tg.get("name") or "default"))
                    )
                chunks.append(_ase_chunk(0x2018, b"".join(t_parts)))

        # 0x2005 Compressed Image Cel Chunk (type = 2)
        compressed = zlib.compress(fr.tobytes("raw", "RGBA"), level=6)
        cel_payload = struct.pack("<HhhBHh5sHH", 0, 0, 0, 255, 2, 0, b"\x00" * 5, w, h) + compressed
        chunks.append(_ase_chunk(0x2005, cel_payload))

        chunks_bytes = b"".join(chunks)
        n_chunks = len(chunks)
        frame_hdr = struct.pack(
            "<IHHH2sI",
            16 + len(chunks_bytes),
            0xF1FA,
            n_chunks if n_chunks < 0xFFFF else 0xFFFF,
            max(1, int(durs[f_idx])),
            b"\x00\x00",
            n_chunks,
        )
        frame_blobs.append(frame_hdr + chunks_bytes)

    frames_data = b"".join(frame_blobs)
    total_size = 128 + len(frames_data)
    header = struct.pack(
        "<IHHHHHIHII B3s H BB hh HH 84s".replace(" ", ""),
        total_size,
        0xA5E0,
        len(norm_frames),
        w,
        h,
        32,
        1,
        max(1, int(durs[0])),
        0,
        0,
        0,
        b"\x00\x00\x00",
        len(pal_entries),
        1,
        1,
        0,
        0,
        16,
        16,
        b"\x00" * 84,
    )
    return header + frames_data
