"""Conservative head-region change warnings, never automatic likeness approval."""
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps


def review_heads(frames, metadata, sheet_path: Path, reference: Path | None = None):
    name = str(metadata.get("name") or metadata.get("clip_name") or sheet_path.stem).lower()
    focus = metadata.get("face_focus", metadata.get("faceFocus"))
    if "idle" not in name and not isinstance(focus, (list, tuple)):
        return {"status": "not_assessed", "reason": "Automatic head comparison is limited to idle clips; turns/actions need visual review."}
    from studio_runtime.sprite_sheet_ingest import _resolve_face_crop_box

    body_type = metadata.get("bodyType") or metadata.get("body_type", "")
    winged = body_type == "flying" and (not focus or focus == "auto")

    def crop(im):
        rgba = im.convert("RGBA")
        box = _resolve_face_crop_box(np.asarray(rgba), face_focus=focus or ("auto" if winged else "center"),
                                     body_type=body_type,
                                     facing=metadata.get("facing", "right"))
        if not winged and not isinstance(focus, (list, tuple)):
            # The review renderer includes upper torso; QA must not dilute face changes with it.
            span = max(24, round((box[2] - box[0]) * 0.58))
            cx = (box[0] + box[2]) // 2
            box = (max(0, cx - span // 2), box[1], min(rgba.width, cx + span // 2), min(rgba.height, box[1] + span))
        part = ImageOps.pad(rgba.crop(box), (96, 96), method=Image.Resampling.BILINEAR, color=(0, 0, 0, 0))
        bg = Image.new("RGBA", part.size, (32, 32, 32, 255))
        bg.alpha_composite(part)
        return bg.convert("RGB")

    if not frames:
        return {"status": "not_assessed", "reason": "No frames"}
    if reference and reference.is_file():
        with Image.open(reference) as im:
            source = crop(im)
        source_kind = "source_image"
    else:
        source = crop(frames[0])
        source_kind = "first_frame"
    crops = [crop(im) for im in frames]
    ref = np.asarray(source, dtype=np.float32) / 255
    metrics = []
    for index, im in enumerate(crops):
        arr = np.asarray(im, dtype=np.float32) / 255
        # Compare low-frequency structure separately from exposure, tolerating small texture changes.
        a = np.asarray(im.resize((24, 24)), dtype=np.float32).mean(axis=2) / 255
        b = np.asarray(source.resize((24, 24)), dtype=np.float32).mean(axis=2) / 255
        a0, b0 = a - a.mean(), b - b.mean()
        denom = float(np.linalg.norm(a0) * np.linalg.norm(b0))
        corr = float((a0 * b0).sum() / denom) if denom > 1e-6 else (1.0 if np.allclose(a, b) else 0.0)
        metrics.append({"frame": index + 1, "structure_similarity": round(corr, 4),
                        "mean_color_delta": round(float(np.abs(arr - ref).mean()), 4),
                        "exposure_delta": round(float(abs(arr.mean() - ref.mean())), 4)})
    changed = [m["frame"] for m in metrics if m["structure_similarity"] < 0.90 and m["mean_color_delta"] > 0.075]
    exposure = [m["frame"] for m in metrics if m["exposure_delta"] > 0.10]
    # Aspect-correct visual evidence is the primary review result, metrics are only warnings.
    tiles = [source, *crops]
    cols = min(9, len(tiles)); rows = (len(tiles) + cols - 1) // cols
    board = Image.new("RGB", (cols * 104, rows * 120), (24, 24, 30))
    draw = ImageDraw.Draw(board)
    for i, im in enumerate(tiles):
        x, y = (i % cols) * 104, (i // cols) * 120
        board.paste(im, (x + 4, y))
        draw.text((x + 4, y + 98), "Source" if i == 0 and source_kind == "source_image" else ("Baseline F1" if i == 0 else f"F{i}"), fill="white")
    review_file = sheet_path.with_name(sheet_path.stem + "_head_review.png")
    board.save(review_file)
    return {"status": "needs_review" if changed or exposure else "no_large_change_detected",
            "reference": source_kind, "changed_frames": changed, "exposure_frames": exposure,
            "frames": metrics, "review_file": review_file.name,
            "advisory": "Head-region heuristic, not face recognition. Expressions, motion and crop tracking can trigger warnings; inspect the comparison. Likeness is not certified."}
