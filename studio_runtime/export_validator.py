"""Slice 17 — Multi-Engine Export Package Schema & Reference Validator (Godot 4, Unity 2D, LDtk, Tiled)."""

from __future__ import annotations

import io
import json
from pathlib import Path
import posixpath
import re
from typing import Any
import xml.etree.ElementTree as ET
import zipfile

from PIL import Image

try:
    from studio_runtime import export_formats
except ImportError:
    import export_formats  # type: ignore[no-redef]

_GODOT_ANIM_BLOCK_RE = re.compile(
    r'\{\s*"frames"\s*:\s*\[(.*?)\]\s*,\s*"loop"\s*:\s*(true|false)\s*,\s*"name"\s*:\s*&"([^"]+)"\s*,\s*"speed"\s*:\s*(-?\d+(?:\.\d+)?)\s*\}',
    re.DOTALL,
)
_GODOT_FRAME_ENTRY_RE = re.compile(
    r'"duration"\s*:\s*(-?\d+(?:\.\d+)?)\s*,\s*"texture"\s*:\s*SubResource\("([^"]+)"\)'
)

_EXT_RES_DEF_RE = re.compile(r'\[ext_resource\b[^\]]*?\bpath="([^"]+)"[^\]]*?\bid="([^"]+)"')
_SUB_RES_DEF_RE = re.compile(r'\[sub_resource\b[^\]]*?\bid="([^"]+)"')
_EXT_RES_USE_RE = re.compile(r'ExtResource\("([^"]+)"\)')
_SUB_RES_USE_RE = re.compile(r'SubResource\("([^"]+)"\)')
_LOAD_STEPS_RE = re.compile(r'load_steps=(\d+)')
_GUID_RE = re.compile(r'^\s*guid:\s*([0-9a-f]{32})\s*$', re.MULTILINE)
_SEC_GUID_RE = re.compile(r'guid:\s*([0-9a-f]{32})')
_MAT_SHADER_GUID_RE = re.compile(r'^\s*m_Shader:\s*\{[^}]*?\bguid:\s*([0-9a-f]{32})\b', re.MULTILINE)
_META_SEC_LINE_RE = re.compile(r'secondary(?:Sprite)?Textures:')
_UNITY_RECT_RE = re.compile(
    r'rect:\s*\{\s*x:\s*(-?\d+(?:\.\d+)?)\s*,\s*y:\s*(-?\d+(?:\.\d+)?)\s*,\s*width:\s*(-?\d+(?:\.\d+)?)\s*,\s*height:\s*(-?\d+(?:\.\d+)?)\s*\}'
)
_UNITY_RECT_MULTI_RE = re.compile(
    r'rect:\s*(?:\r?\n\s*serializedVersion:\s*\d+\s*)?\r?\n\s*x:\s*(-?\d+(?:\.\d+)?)\s*\r?\n\s*y:\s*(-?\d+(?:\.\d+)?)\s*\r?\n\s*width:\s*(-?\d+(?:\.\d+)?)\s*\r?\n\s*height:\s*(-?\d+(?:\.\d+)?)'
)
_GODOT_RECT2_RE = re.compile(
    r'region\s*=\s*Rect2\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\)'
)
_GODOT_MARGIN_RECT2_RE = re.compile(
    r'margin\s*=\s*Rect2\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\)'
)
_GODOT_IMPORT_SRC_RE = re.compile(r'^\s*source_file\s*=\s*"([^"]+)"\s*$', re.MULTILINE)
_GODOT_ATLAS_REF_RE = re.compile(r'atlas\s*=\s*ExtResource\("([^"]+)"\)')
_GODOT_TEX_REF_RE = re.compile(r'texture\s*=\s*ExtResource\("([^"]+)"\)')
_GODOT_NODE_NAME_RE = re.compile(r'\[node\b[^\]]*?\bname="([^"]+)"')
_GODOT_NODE_PARENT_RE = re.compile(r'\bparent="([^"]+)"')
_GODOT_SPEC_REF_RE = re.compile(r'specular_texture\s*=\s*ExtResource\("([^"]+)"\)')
_LINEAR_META_SUFFIXES = ("_normal.png.meta", "_mask.png.meta", "_height.png.meta", "_roughness.png.meta")
_BUILTIN_UNITY_SHADER_GUIDS = frozenset({
    "0406db5a14f94604a8c57ccfbc9f3b46",  # URP 17 Particles/Unlit, supplied by the package
    "933532a4fcc9baf4fa0491de14d08ed7",  # URP Lit / package shader (com.unity.render-pipelines.universal)
})


def _resolve_rel(base_file: str, rel_ref: str) -> str:
    clean_ref = str(rel_ref or "").strip().replace("\\", "/")
    base_dir = posixpath.dirname(base_file.replace("\\", "/"))
    return posixpath.normpath(posixpath.join(base_dir, clean_ref))


def _attested(ledger):
    if ledger.get("no_weights") is not True or ledger.get("models") != []:
        return False
    if ledger.get("scope") in ("ui_kit", "vfx_kit"):
        return (ledger.get("generator") == "studio_procedural" and bool(ledger.get("items"))
                and not ledger.get("source_jobs") and not ledger.get("component_jobs"))
    engines = ledger.get("engines")
    takes = ledger.get("takes")
    return (bool(engines) and engines == ledger.get("cc0_procedural")
            and set(engines) <= {"procedural_synth", "procedural_music"}
            and ledger.get("declared_license") == "CC0" and bool(takes)
            and all(t.get("engine") in engines and not t.get("weights") for t in takes))


def _review_blocks(doc, blocks, loop=None):
    if isinstance(doc, list):
        for value in doc:
            _review_blocks(value, blocks, loop)
    if not isinstance(doc, dict):
        return
    if doc.get("human_review_required"):
        blocks.add("human_review_required")
    loop = doc.get("loop", loop)
    if ((loop and doc.get("qa_ok") is False)
            or (loop is not False and doc.get("loop_seamless") is False)):
        blocks.add("loop_qa")
    if ("interior_alpha_holes" in (doc.get("qa_flags") or []) or
            isinstance(doc.get("interior_alpha_holes"), dict) and doc["interior_alpha_holes"].get("flagged")):
        blocks.add("interior_mask_hole")
    for flag in ("interior_mask_hole", "coverage_loss"):
        if flag in (doc.get("qa_flags") or []) or doc.get("code") == flag or doc.get(flag) is True:
            blocks.add(flag)
    for value in doc.values():
        if isinstance(value, (dict, list)):
            _review_blocks(value, blocks, loop)


def _sheet_blocks(zf, manifest, blocks):
    # Older clips may predate mask QA. Check shipped cells, not just cached flags.
    from studio_runtime.visual_review import mask_findings
    for anim in manifest.get("animations") or []:
        if not isinstance(anim, dict):
            continue
        files = anim.get("files") or {}
        if not isinstance(files, dict) or not files.get("animation_json"):
            continue
        try:
            frames = json.loads(zf.read(files["animation_json"]))["frames"]
            if not 1 <= len(frames) <= 96:
                raise ValueError("invalid frame count")
            cells = []
            with Image.open(io.BytesIO(zf.read(files["sheet"]))) as sheet:
                if sheet.width * sheet.height > 4096 ** 2:
                    raise ValueError("oversize sheet")
                for f in frames:
                    x, y, w, h = (int(f[k]) for k in ("x","y","w","h"))
                    if not (0 < w <= 1024 and 0 < h <= 1024 and
                            0 <= x <= sheet.width-w and 0 <= y <= sheet.height-h):
                        raise ValueError("invalid cell")
                    cells.append(sheet.crop((x,y,x+w,y+h)))
            blocks.update(code for _, code, _ in mask_findings(cells))
        except (KeyError, TypeError, ValueError, OSError, Image.DecompressionBombError):
            blocks.add("mask_qa_unavailable")


def _provenance(zf, blocks):
    """Check recorded evidence independently from the engine resource graph."""
    issues, conflicts, count = [], [], 0
    attested = False
    for name in zf.namelist():
        if "/" in name or not (name.endswith("_manifest.json") or name == "animation_events.json"):
            continue
        try:
            manifest = json.loads(zf.read(name))
        except (ValueError, OSError):
            continue
        if not isinstance(manifest, dict):
            continue
        # Legacy derived exports omitted the source hold. Silence cannot establish approval.
        if name == "materials_manifest.json" and (manifest.get("source_review") or {}).get("review_state") != "approved":
            blocks.add("human_review_required")
        if name in ("world_manifest.json", "ui_manifest.json"):
            components = manifest.get("components") or []
            if not components or any(not isinstance(c,dict) or c.get("review_state")!="approved" for c in components):
                blocks.add("human_review_required")
        _sheet_blocks(zf, manifest, blocks)
        _review_blocks(manifest, blocks)
        rows = [manifest] if "model_ledger" in manifest else [
            item for section in ("sprites", "animations", "stills")
            for item in (manifest.get(section) or []) if isinstance(item, dict)]
        for row in rows:
            ledger = row.get("model_ledger") or {}
            if not isinstance(ledger, dict):
                issues.append(name + ": unreadable ledger")
                continue
            if (ledger.get("scope") == "directional_character" and manifest.get("directions")
                    and not any(step.get("stage") in {"summary_turnaround", "summary_reroll", "clone", "batch_summary",
                                                     "pure_mirror", "planar_overhead_relight"}
                                for step in ledger.get("lineage", []) if isinstance(step, dict))):
                issues.append(name + ": no evidence for directional views beyond the anchor")
            if ledger.get("missing_receipts") or ledger.get("history_incomplete"):
                issues.append(name + ": missing parent receipts or edit history")
            if not isinstance(ledger.get("models"), list):
                issues.append(name + ": missing or invalid model list")
                continue
            if _attested(ledger):
                attested = True
                continue
            if not ledger.get("models"):
                issues.append(name + ": no model records")
            for model in ledger.get("models") or []:
                if not isinstance(model, dict):
                    issues.append(name + ": invalid model record")
                    continue
                count += 1
                file = str(model.get("file") or "unnamed model")
                actual, expected = model.get("sha256"), model.get("catalog_sha256")
                if model.get("matches_installation") is False or any(
                        h != actual for h in model.get("executed_sha256", [])):
                    conflicts.append(f"{name}: {file} execution/installation SHA-256 conflict")
                elif model.get("verification") in ("mismatch", "unstable") or (actual and expected and actual != expected):
                    conflicts.append(f"{name}: {file} SHA-256 conflict ({actual} vs {expected})")
                elif not (isinstance(actual, str) and re.fullmatch("[0-9a-fA-F]{64}", actual) and expected
                          and model.get("declared_license") and model.get("verification") == "matched"):
                    issues.append(name + ": incomplete verification for " + file)
    if not count and not attested:
        issues.append("No model hashes to verify. Check the source or procedural attestation.")
    return dict(status="conflict" if conflicts else "review" if issues else "matched",
                records=count, warnings=sorted(set(issues)), errors=sorted(set(conflicts)))


def validate_export_pack(zip_path: Path) -> dict[str, Any]:
    """Inspect a zipped export bundle for archive health, JSON/XML validity, asset refs, and engine schemas."""
    if not zip_path.is_file():
        raise FileNotFoundError(f"Export pack not found: {zip_path}")

    errors: list[str] = []
    warnings: list[str] = []
    checks_passed = 0
    detected: set[str] = set()

    with zipfile.ZipFile(zip_path, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            errors.append(f"Corrupt ZIP member: {bad}")
        else:
            checks_passed += 1

        names_list = zf.namelist()
        names = set(names_list)

        # 0. Decode & verify all PNG binaries first so downstream bounds checks have exact sizes
        png_sizes: dict[str, tuple[int, int]] = {}
        for fname in names_list:
            if not fname.lower().endswith(".png"):
                continue
            try:
                raw_png = zf.read(fname)
                with Image.open(io.BytesIO(raw_png)) as im_chk:
                    im_chk.verify()
                with Image.open(io.BytesIO(raw_png)) as im_sz:
                    pw, ph = im_sz.size
                if pw <= 0 or ph <= 0:
                    errors.append(f"{fname}: invalid PNG dimensions {pw}x{ph}")
                else:
                    png_sizes[fname] = (int(pw), int(ph))
                    checks_passed += 1
            except Exception as exc:
                errors.append(f"{fname}: corrupt or unreadable PNG: {exc}")

        # 1. Validate all JSON files
        manifests: list[dict[str, Any]] = []
        anim_jsons_by_zip_path: dict[str, dict[str, Any]] = {}
        for fname in names_list:
            if not fname.endswith(".json"):
                continue
            try:
                doc = json.loads(zf.read(fname).decode("utf-8"))
                checks_passed += 1
                if isinstance(doc, dict) and (fname.endswith("manifest.json") or fname=="animation_events.json"):
                    manifests.append(doc)
                    if doc.get("target_engine"):
                        detected.add(str(doc["target_engine"]))
                elif isinstance(doc, dict) and fname.endswith("_animation.json") and isinstance(doc.get("frames"), list):
                    anim_jsons_by_zip_path[fname] = doc
            except Exception as exc:
                errors.append(f"Invalid JSON `{fname}`: {exc}")

        def validate_cells(sheet, cells, expected=None):
            if sheet not in png_sizes:
                errors.append(f"{sheet}: missing or unreadable atlas")
                return
            with Image.open(io.BytesIO(zf.read(sheet))) as im:
                if expected and im.size != expected:
                    errors.append(f"{sheet}: wrong atlas size {im.size}, expected {expected}")
                    return
                alpha = im.convert("RGBA").getchannel("A")
                for index, (x, y, w, h) in enumerate(cells):
                    if min(x, y) < 0 or min(w, h) <= 0 or x+w > im.width or y+h > im.height:
                        errors.append(f"{sheet}: cell {index} outside atlas")
                    elif not alpha.crop((x, y, x+w, y+h)).getbbox():
                        errors.append(f"{sheet}: empty cell {index}")

        for src, doc in anim_jsons_by_zip_path.items():
            sheet = src[:-len("_animation.json")] + "_sheet.png"
            try:
                if sheet not in png_sizes and doc.get("spriteSheet"):
                    sheet = _resolve_rel(src, doc["spriteSheet"])
                frames = doc["frames"]
                if not frames or int(doc.get("frameCount", len(frames))) != len(frames):
                    errors.append(f"{sheet}: missing animation cells")
                dims = None
                if doc.get("trimmedAtlas"):
                    dims = int(doc["atlasWidth"]), int(doc["atlasHeight"])
                elif doc.get("cellWidth") and doc.get("cellHeight"):
                    cw, ch = int(doc["cellWidth"]), int(doc["cellHeight"])
                    if any((int(fr["w"]), int(fr["h"])) != (cw, ch) for fr in frames):
                        errors.append(f"{sheet}: wrong animation cell size")
                    if doc.get("columns") and doc.get("rows"):
                        dims = cw * int(doc["columns"]), ch * int(doc["rows"])
                validate_cells(sheet, [tuple(int(fr[k]) for k in ("x", "y", "w", "h")) for fr in frames], dims)
            except (TypeError, KeyError, ValueError, AttributeError):
                errors.append(f"{src}: invalid cell metadata")

        for doc in manifests:
            if "tile_size" not in doc or "autotile_bitmask_map" not in doc:
                continue
            try:
                tile = int(doc["tile_size"])
                for label, cols, rows, count, height in (
                    ("atlas_autotile", 4, 4, 16, tile), ("atlas_blob", 8, 6, 47, tile),
                    ("atlas_iso", 4, 4, 16, max(16, tile // 2)),
                ):
                    sheet = f"textures/tiles/{label}.png"
                    if sheet in png_sizes or doc.get(label[6:] + "_atlas_file") or any(
                            c.get("id") == label for c in doc.get("components", [])):
                        cells = [(i % cols * tile, i // cols * height, tile, height) for i in range(count)]
                        validate_cells(sheet, cells, (tile * cols, height * rows))
            except (TypeError, ValueError, AttributeError):
                errors.append("Invalid world atlas cell metadata")

        # Determine Godot res_root prefixes declared in manifests so res:// links resolve cleanly
        res_roots: list[str] = []
        for m in manifests:
            rr = str(m.get("godot_res_root") or "").strip().rstrip("/")
            if rr:
                res_roots.append(rr)

        def _resolve_res_zip_target(res_path: str) -> str | None:
            if not res_path.startswith("res://"):
                return None
            matched_rel: str | None = None
            for rr in res_roots:
                pref = f"{rr}/"
                if res_path.startswith(pref):
                    matched_rel = res_path[len(pref):]
                    break
            if matched_rel is None:
                parts = res_path[len("res://"):].split("/", 2)
                if len(parts) == 3 and parts[2] in names:
                    matched_rel = parts[2]
                else:
                    matched_rel = res_path[len("res://"):]
            if matched_rel in names:
                return matched_rel
            for n in names_list:
                if n.endswith("/" + matched_rel):
                    return n
            return None

        def _check_res_path(src_file: str, res_path: str) -> None:
            nonlocal checks_passed
            if not res_path.startswith("res://"):
                return
            if _resolve_res_zip_target(res_path) is not None:
                checks_passed += 1
            else:
                errors.append(f"{src_file}: missing ExtResource target `{res_path}` in zip")

        # 2. Validate Godot 4 (.tscn, .tres, .gd, .gdshader, .png.import)
        for fname in names_list:
            if fname.endswith(".png.import"):
                detected.add("godot4")
                itxt = zf.read(fname).decode("utf-8", errors="replace")
                sib_png = fname[:-len(".import")]
                if sib_png not in names:
                    errors.append(f"{fname}: orphaned Godot .import sidecar missing sibling `{sib_png}`")
                else:
                    checks_passed += 1
                if "[remap]" in itxt and "[deps]" in itxt and "[params]" in itxt and 'importer="texture"' in itxt:
                    checks_passed += 1
                else:
                    errors.append(f"{fname}: invalid Godot 4 texture .import structure (missing [remap]/[deps]/[params] or importer)")
                sm_src = _GODOT_IMPORT_SRC_RE.search(itxt)
                if sm_src:
                    _check_res_path(fname, sm_src.group(1))
                else:
                    errors.append(f"{fname}: Godot .import missing source_file declaration")
                if fname.lower().endswith("_normal.png.import"):
                    if re.search(r"^\s*compress/normal_map\s*=\s*1\b", itxt, re.MULTILINE):
                        checks_passed += 1
                    else:
                        errors.append(f"{fname}: Godot normal-map .import must set `compress/normal_map=1`")
                if re.search(r"^\s*detect_3d/compress_to\s*=\s*0\b", itxt, re.MULTILINE):
                    checks_passed += 1
                else:
                    warnings.append(f"{fname}: 2D Godot .import missing `detect_3d/compress_to=0`")
                continue
            if fname.endswith(".ogg.import") or fname.endswith(".wav.import"):
                detected.add("godot4")
                itxt = zf.read(fname).decode("utf-8", errors="replace")
                sib_audio = fname[:-len(".import")]
                if sib_audio not in names:
                    errors.append(f"{fname}: orphaned audio .import sidecar missing `{sib_audio}`")
                else:
                    checks_passed += 1
                if "[remap]" in itxt and "[deps]" in itxt and "[params]" in itxt:
                    checks_passed += 1
                else:
                    errors.append(f"{fname}: invalid Godot 4 audio .import structure")
                sm_src = _GODOT_IMPORT_SRC_RE.search(itxt)
                if sm_src:
                    _check_res_path(fname, sm_src.group(1))
                continue
            if fname.endswith(".gd"):
                detected.add("godot4")
                if zf.read(fname).decode("utf-8", errors="replace").strip():
                    checks_passed += 1
                else:
                    errors.append(f"{fname}: empty GDScript file")
                continue
            if fname.endswith(".gdshader"):
                detected.add("godot4")
                stxt = zf.read(fname).decode("utf-8", errors="replace")
                if re.search(r"\bshader_type\b", stxt):
                    checks_passed += 1
                else:
                    errors.append(f"{fname}: .gdshader missing `shader_type` declaration")
                continue
            if not (fname.endswith(".tscn") or fname.endswith(".tres")):
                continue
            detected.add("godot4")
            txt = zf.read(fname).decode("utf-8", errors="replace")
            if "format=3" in txt:
                checks_passed += 1
            else:
                errors.append(f"{fname}: missing `format=3` Godot 4 header")

            ext_defs = _EXT_RES_DEF_RE.findall(txt)
            ext_path_by_id = {eid: ep for ep, eid in ext_defs}
            sub_ids = set(_SUB_RES_DEF_RE.findall(txt))
            ext_ids = {eid for _, eid in ext_defs}

            m_ls = _LOAD_STEPS_RE.search(txt)
            if m_ls:
                ls = int(m_ls.group(1))
                expected_ls = len(ext_defs) + len(sub_ids) + 1
                if ls == expected_ls:
                    checks_passed += 1
                else:
                    warnings.append(f"{fname}: load_steps={ls} vs ext({len(ext_defs)})+sub({len(sub_ids)})+1={expected_ls}")

            for ep, _eid in ext_defs:
                _check_res_path(fname, ep)

            for eid in _EXT_RES_USE_RE.findall(txt):
                if eid in ext_ids:
                    checks_passed += 1
                else:
                    errors.append(f"{fname}: undeclared ExtResource id `{eid}`")

            for sid in _SUB_RES_USE_RE.findall(txt):
                if sid in sub_ids:
                    checks_passed += 1
                else:
                    errors.append(f"{fname}: undeclared SubResource id `{sid}`")

            # Verify AtlasTexture Rect2 bounds, TileSetAtlasSource open-ground colliders, .tscn node ordering, & CanvasTexture specular_texture polarity
            blocks = re.split(r"(?=\[(?:sub_resource|node|ext_resource|gd_scene|gd_resource)\b)", txt)
            declared_nodes: set[str] = set()
            root_declared = False
            atlas_ext_by_sub_id: dict[str, str] = {}
            for blk in blocks:
                if 'type="AtlasTexture"' in blk:
                    sm_id = _SUB_RES_DEF_RE.search(blk)
                    am = _GODOT_ATLAS_REF_RE.search(blk)
                    if sm_id and am:
                        atlas_ext_by_sub_id[sm_id.group(1)] = am.group(1)
                    rm = _GODOT_RECT2_RE.search(blk)
                    if am and rm:
                        res_p = ext_path_by_id.get(am.group(1), "")
                        ztarget = _resolve_res_zip_target(res_p)
                        if ztarget and ztarget in png_sizes:
                            img_w, img_h = png_sizes[ztarget]
                            rx, ry, rw, rh = (float(rm.group(i)) for i in range(1, 5))
                            if rw <= 0 or rh <= 0 or rx < -0.01 or ry < -0.01 or (rx + rw) > img_w + 0.01 or (ry + rh) > img_h + 0.01:
                                errors.append(
                                    f"{fname}: AtlasTexture Rect2({rx}, {ry}, {rw}, {rh}) exceeds `{ztarget}` size ({img_w}x{img_h})"
                                )
                            else:
                                checks_passed += 1
                    mm = _GODOT_MARGIN_RECT2_RE.search(blk)
                    if mm:
                        mx, my, mw, mh = (float(mm.group(i)) for i in range(1, 5))
                        if mx < -0.01 or my < -0.01 or mw < mx - 0.01 or mh < my - 0.01:
                            errors.append(
                                f"{fname}: AtlasTexture margin Rect2({mx}, {my}, {mw}, {mh}) invalid (extra width/height must be >= left/top offset)"
                            )
                        else:
                            checks_passed += 1
                elif 'type="TileSetAtlasSource"' in blk:
                    tm = _GODOT_TEX_REF_RE.search(blk)
                    if tm:
                        tex_p = ext_path_by_id.get(tm.group(1), "")
                        if "tile_secondary.png" in tex_p.lower() and "physics_layer_0/polygon_0/points" in blk:
                            errors.append(
                                f"{fname}: walkable TileSetAtlasSource `{tex_p}` must not attach solid physics_layer_0 collision"
                            )
                        else:
                            checks_passed += 1
                elif 'type="CanvasTexture"' in blk:
                    sm_spec = _GODOT_SPEC_REF_RE.search(blk)
                    if sm_spec:
                        spec_p = ext_path_by_id.get(sm_spec.group(1), "")
                        if spec_p.lower().endswith("_roughness.png"):
                            errors.append(
                                f"{fname}: CanvasTexture specular_texture points to raw roughness map `{spec_p}` instead of inverted specular"
                            )
                        else:
                            checks_passed += 1
                elif 'type="TileMapLayer"' in blk:
                    if "tile_map_data = PackedByteArray(" in blk:
                        checks_passed += 1
                    else:
                        warnings.append(f"{fname}: TileMapLayer missing binary `tile_map_data`")

                if fname.endswith(".tscn") and blk.startswith("[node "):
                    if 'type="AnimatedSprite2D"' in blk:
                        ref = re.search(r'sprite_frames\s*=\s*ExtResource\("([^"]+)"\)', blk)
                        target = _resolve_res_zip_target(ext_path_by_id.get(ref[1], "")) if ref else None
                        if target:
                            data = zf.read(target).decode("utf8", errors="replace")
                            keys = set(re.findall(r'"name"\s*:\s*&?"([^"]+)"', data))
                            for prop, key in re.findall(r'(?m)^(animation|autoplay)\s*=\s*&?"([^"]+)"', blk):
                                if key not in keys:
                                    errors.append(f"{fname}: {prop} '{key}' missing from {target}")
                                else:
                                    checks_passed += 1
                    nm = _GODOT_NODE_NAME_RE.search(blk)
                    if nm:
                        nname = nm.group(1)
                        pm = _GODOT_NODE_PARENT_RE.search(blk)
                        if pm is None:
                            root_declared = True
                            checks_passed += 1
                        else:
                            par = pm.group(1)
                            if par == ".":
                                if root_declared:
                                    checks_passed += 1
                                else:
                                    errors.append(f"{fname}: child node `{nname}` declared before scene root")
                                declared_nodes.add(nname)
                            else:
                                if par in declared_nodes:
                                    checks_passed += 1
                                else:
                                    errors.append(
                                        f"{fname}: child node `{nname}` references undeclared or out-of-order parent `{par}`"
                                    )
                                declared_nodes.add(f"{par}/{nname}")

            # Verify SpriteFrames playback schedule (frame durations & cumulative seconds) against source *_animation.json
            if fname.endswith(".tres") and 'type="SpriteFrames"' in txt and anim_jsons_by_zip_path:
                for ab_m in _GODOT_ANIM_BLOCK_RE.finditer(txt):
                    frames_body, _loop_b, anim_clip_name, speed_str = ab_m.groups()
                    tres_speed = float(speed_str)
                    if tres_speed <= 0:
                        errors.append(f"{fname}: SpriteFrames clip `{anim_clip_name}` has non-positive speed {tres_speed}")
                        continue
                    fe_list = _GODOT_FRAME_ENTRY_RE.findall(frames_body)
                    if not fe_list:
                        continue
                    first_sub = fe_list[0][1]
                    ext_id = atlas_ext_by_sub_id.get(first_sub, "")
                    sheet_res_p = ext_path_by_id.get(ext_id, "")
                    sheet_zip = _resolve_res_zip_target(sheet_res_p) if sheet_res_p else None
                    src_anim_doc: dict[str, Any] | None = None
                    if sheet_zip and sheet_zip.endswith("_sheet.png"):
                        cand_aj = sheet_zip[:-len("_sheet.png")] + "_animation.json"
                        src_anim_doc = anim_jsons_by_zip_path.get(cand_aj)
                    if src_anim_doc is None:
                        continue
                    src_frames = src_anim_doc.get("frames") or []
                    if len(fe_list) != len(src_frames):
                        errors.append(
                            f"{fname}: SpriteFrames clip `{anim_clip_name}` frame count ({len(fe_list)}) != source animation ({len(src_frames)})"
                        )
                        continue
                    src_fps = max(1.0, float(src_anim_doc.get("fps") or tres_speed))
                    src_tr = max(12, int(src_anim_doc.get("tickRate") or 60))
                    exp_total_s = 0.0
                    src_total_s = 0.0
                    schedule_ok = True
                    for f_idx, ((dur_s_raw, _sub_ref), src_fr) in enumerate(zip(fe_list, src_frames)):
                        tres_dur_w = float(dur_s_raw)
                        if tres_dur_w <= 0:
                            errors.append(f"{fname}: SpriteFrames clip `{anim_clip_name}` frame {f_idx} has invalid duration {tres_dur_w}")
                            schedule_ok = False
                            break
                        exp_fr_s = tres_dur_w / tres_speed
                        src_fr_s = export_formats.resolve_frame_duration_ms(src_fr, src_fps, src_tr) / 1000.0
                        # Integer millisecond metadata rounds half frames (16 fps = 62.5 ms).
                        # Recover the exact relative duration only within that rounding interval.
                        if src_fr.get("duration") is not None and abs(src_fr_s * 1000 - round(src_fr_s * 1000)) < 1e-8:
                            exact = export_formats.resolve_godot_frame_duration(src_fr, src_fps, src_tr) / src_fps
                            if abs(exact - src_fr_s) <= 0.000500001:
                                src_fr_s = exact
                        exp_total_s += exp_fr_s
                        src_total_s += src_fr_s
                        if abs(exp_fr_s - src_fr_s) > 0.002 or abs(exp_total_s - src_total_s) > 0.005:
                            errors.append(
                                f"{fname}: SpriteFrames clip `{anim_clip_name}` frame {f_idx} playback schedule mismatch "
                                f"(exported {exp_fr_s:.6f}s / cum {exp_total_s:.6f}s vs source {src_fr_s:.6f}s / cum {src_total_s:.6f}s)"
                            )
                            schedule_ok = False
                            break
                    if schedule_ok:
                        checks_passed += 1

        # 3. Validate Unity 2D (.png.meta, .shader.meta, .mat, .anim, .cs)
        meta_guids: set[str] = set()
        shader_meta_guids: set[str] = set()
        meta_contents: dict[str, str] = {}
        for fname in names_list:
            if not fname.endswith(".meta"):
                continue
            detected.add("unity")
            txt = zf.read(fname).decode("utf-8", errors="replace")
            meta_contents[fname] = txt
            if "fileFormatVersion: 2" not in txt:
                errors.append(f"{fname}: missing `fileFormatVersion: 2`")
            else:
                checks_passed += 1
            gm = _GUID_RE.search(txt)
            if not gm:
                errors.append(f"{fname}: missing valid 32-hex guid")
            else:
                meta_guids.add(gm.group(1))
                if fname.endswith(".shader.meta"):
                    shader_meta_guids.add(gm.group(1))
                checks_passed += 1
            if fname.lower().endswith(_LINEAR_META_SUFFIXES) and re.search(r"^\s*sRGBTexture:\s*1\b", txt, re.MULTILINE):
                errors.append(f"{fname}: non-color map must set `sRGBTexture: 0` (found `sRGBTexture: 1`)")
            elif fname.lower().endswith(_LINEAR_META_SUFFIXES):
                checks_passed += 1
            if re.search(r"^\s*textureType:\s*1\b", txt, re.MULTILINE):
                if re.search(r"^\s*spriteMode:\s*2\b", txt, re.MULTILINE) or re.search(r"^\s*spriteSheet:", txt, re.MULTILINE):
                    errors.append(f"{fname}: Unity NormalMap (textureType: 1) must not emit spriteMode: 2 / spriteSheet")
                else:
                    checks_passed += 1
            sib_png = fname[:-5]
            if sib_png in png_sizes:
                img_w, img_h = png_sizes[sib_png]
                for pat in (_UNITY_RECT_RE, _UNITY_RECT_MULTI_RE):
                    for um in pat.finditer(txt):
                        rx, ry, rw, rh = (float(um.group(i)) for i in range(1, 5))
                        if rw <= 0 or rh <= 0 or rx < -0.01 or ry < -0.01 or (rx + rw) > img_w + 0.01 or (ry + rh) > img_h + 0.01:
                            errors.append(
                                f"{fname}: Unity sprite rect ({rx}, {ry}, {rw}, {rh}) exceeds `{sib_png}` size ({img_w}x{img_h})"
                            )
                        else:
                            checks_passed += 1

        for fname, txt in meta_contents.items():
            if _META_SEC_LINE_RE.search(txt):
                in_sec = False
                for line in txt.splitlines():
                    if _META_SEC_LINE_RE.match(line.lstrip()):
                        indent = len(line) - len(line.lstrip())
                        in_sec = True
                        continue
                    if in_sec:
                        if len(line)-len(line.lstrip()) <= indent and not line.lstrip().startswith("- ") and ":" in line:
                            in_sec = False
                            continue
                        sm = _SEC_GUID_RE.search(line)
                        if sm:
                            if sm.group(1) in meta_guids:
                                checks_passed += 1
                            else:
                                errors.append(f"{fname}: secondarySpriteTextures guid `{sm.group(1)}` missing from pack .meta files")

        for fname in names_list:
            if fname.endswith(".anim"):
                detected.add("unity")
                txt = zf.read(fname).decode("utf-8", errors="replace")
                if "%YAML 1.1" in txt and "AnimationClip:" in txt and "m_PPtrCurves:" in txt:
                    checks_passed += 1
                else:
                    errors.append(f"{fname}: invalid Unity AnimationClip YAML header/curves")
            elif fname.endswith(".mat"):
                detected.add("unity")
                txt = zf.read(fname).decode("utf-8", errors="replace")
                sh_m = _MAT_SHADER_GUID_RE.search(txt)
                if sh_m:
                    sguid = sh_m.group(1)
                    if not sguid.startswith("0000000000000000") and sguid not in _BUILTIN_UNITY_SHADER_GUIDS:
                        if sguid in shader_meta_guids or sguid in meta_guids:
                            checks_passed += 1
                        else:
                            errors.append(f"{fname}: Material m_Shader guid `{sguid}` missing corresponding `.shader.meta` in pack")
            elif fname.endswith(".cs"):
                detected.add("unity")
                txt = zf.read(fname).decode("utf-8", errors="replace")
                if txt.count("{") == txt.count("}") and ("UnityEditor" in txt or "UnityEngine" in txt):
                    checks_passed += 1
                else:
                    errors.append(f"{fname}: unbalanced braces or missing UnityEditor/UnityEngine reference in C# script")

        # 4. Validate LDtk (.ldtk)
        for fname in names_list:
            if not fname.endswith(".ldtk"):
                continue
            detected.add("ldtk")
            try:
                ld = json.loads(zf.read(fname).decode("utf-8"))
                assert ld.get("jsonVersion") and isinstance(ld.get("defs"), dict) and isinstance(ld.get("levels"), list)
                checks_passed += 1
                for ts_def in (ld.get("defs", {}).get("tilesets") or []):
                    rel = ts_def.get("relPath")
                    if rel:
                        resolved = _resolve_rel(fname, rel)
                        if resolved in names:
                            checks_passed += 1
                        else:
                            errors.append(f"{fname}: missing LDtk tileset image `{resolved}`")
            except Exception as exc:
                errors.append(f"{fname}: invalid LDtk schema: {exc}")

        # 5. Validate Tiled (.tsx & .tmx)
        for fname in names_list:
            if fname.endswith(".tsx"):
                detected.add("tiled")
                try:
                    root = ET.fromstring(zf.read(fname).decode("utf-8"))
                    if root.tag != "tileset":
                        errors.append(f"{fname}: expected <tileset> root, got <{root.tag}>")
                    else:
                        checks_passed += 1
                    img_el = root.find("image")
                    if img_el is not None and img_el.attrib.get("source"):
                        resolved = _resolve_rel(fname, img_el.attrib["source"])
                        if resolved in names:
                            checks_passed += 1
                        else:
                            errors.append(f"{fname}: missing Tiled image `{resolved}`")
                    for ws_el in root.findall(".//wangset"):
                        if ws_el.attrib.get("type") == "edge":
                            for wt_el in ws_el.findall("wangtile"):
                                parts = [p.strip() for p in (wt_el.attrib.get("wangid") or "").split(",") if p.strip() != ""]
                                if len(parts) != 8 or any(parts[c_idx] != "0" for c_idx in (1, 3, 5, 7)):
                                    errors.append(
                                        f"{fname}: Tiled edge wangtile tileid={wt_el.attrib.get('tileid')} must use 0 in corner slots 1,3,5,7 (got `{wt_el.attrib.get('wangid')}`)"
                                    )
                                else:
                                    checks_passed += 1
                except Exception as exc:
                    errors.append(f"{fname}: invalid TSX XML: {exc}")
            elif fname.endswith(".tmx"):
                detected.add("tiled")
                try:
                    root = ET.fromstring(zf.read(fname).decode("utf-8"))
                    if root.tag != "map":
                        errors.append(f"{fname}: expected <map> root, got <{root.tag}>")
                    else:
                        checks_passed += 1
                    mw = int(root.attrib.get("width") or 0)
                    mh = int(root.attrib.get("height") or 0)
                    for ts_el in root.findall("tileset"):
                        src = ts_el.attrib.get("source")
                        if src:
                            resolved = _resolve_rel(fname, src)
                            if resolved in names:
                                checks_passed += 1
                            else:
                                errors.append(f"{fname}: missing referenced TSX `{resolved}`")
                    for layer in root.findall("layer"):
                        data = layer.find("data")
                        if data is not None and data.attrib.get("encoding") == "csv" and mw > 0 and mh > 0:
                            cells = [c.strip() for c in (data.text or "").replace("\n", ",").split(",") if c.strip() != ""]
                            if len(cells) == mw * mh:
                                checks_passed += 1
                            else:
                                errors.append(f"{fname}: CSV cell count {len(cells)} != {mw * mh} in layer `{layer.attrib.get('name')}`")
                except Exception as exc:
                    errors.append(f"{fname}: invalid TMX XML: {exc}")

        if not detected:
            detected.add("generic")
        blocks = set()
        provenance = _provenance(zf, blocks)

    engine_valid = not errors
    if not engine_valid:
        blocks.add("engine")
    if provenance["status"] != "matched":
        blocks.add("provenance_" + provenance["status"])
    errors.extend(provenance["errors"])
    warnings.extend(provenance["warnings"])

    return {
        "ok": True,
        "valid": len(errors) == 0,
        "engine_valid": engine_valid,
        "provenance": provenance,
        "release_ready": not blocks,
        "blockers": sorted(blocks),
        "pack_name": zip_path.name,
        "detected_engines": sorted(detected),
        "checks_passed": checks_passed,
        "errors": errors,
        "warnings": warnings,
    }
