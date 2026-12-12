import asyncio, json, time
from pathlib import Path
import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image, ImageDraw
import pytest
from studio_runtime import asset_qa, sprite_sheet_ingest as ingest
from studio_runtime.animation_head_review import review_heads
def actor(changed=False, bright=False):
    im = Image.new("RGBA", (128, 128))
    draw = ImageDraw.Draw(im)
    draw.rectangle((35, 35, 93, 120), fill=(35, 100, 130, 255))
    draw.ellipse((43, 5, 85, 45), fill=(240, 180, 110, 255) if not bright else (255, 255, 255, 255))
    draw.rectangle((50, 18, 55, 22), fill="black")
    draw.rectangle((72, 18, 77, 22), fill="black")
    draw.line((55, 34, 73, 34), fill="black", width=2)
    if changed:
        draw.rectangle((45, 12, 83, 33), fill=(15, 25, 30, 255))
        draw.ellipse((54, 24, 75, 42), fill=(255, 255, 255, 255))
    return im

def test_head_review_detects_change_but_does_not_certify_likeness(tmp_path):
    ref = tmp_path / "source.png"; actor().save(ref)
    same = review_heads([actor(), actor()], {"name": "idle"}, tmp_path / "same.png", ref)
    assert same["changed_frames"] == []
    changed = review_heads([actor(), actor(changed=True)], {"name": "idle"}, tmp_path / "changed.png", ref)
    assert changed["changed_frames"] == [2]
    assert changed["reference"] == "source_image"
    assert (tmp_path / changed["review_file"]).is_file()
    assert "not face recognition" in changed["advisory"]
    assert review_heads([actor(), actor(changed=True)], {"name": "turn180"}, tmp_path / "turn.png")["status"] == "not_assessed"

def test_head_review_tolerates_small_texture_changes_and_flags_exposure(tmp_path):
    source = actor()
    minor = source.copy(); ImageDraw.Draw(minor).point((62, 26), fill=(200, 150, 90, 255))
    assert not review_heads([source, minor], {"name": "idle"}, tmp_path / "minor.png")["changed_frames"]
    assert review_heads([source, actor(bright=True)], {"name": "idle"}, tmp_path / "bright.png")["exposure_frames"] == [2]

def test_imported_pingpong_retains_order_and_qa_parity(tmp_path):
    frames = []
    for i in range(4):
        im = actor(); ImageDraw.Draw(im).rectangle((10 + 7*i, 55, 20 + 7*i, 68), fill="red"); frames.append(im)
    sequence = frames + frames[-2:0:-1]
    ingest.ingest_sprite_sheet_animation(tmp_path, None, anim_name="idle", pre_sliced_frames=sequence,
        cleanup_preset="none", anchor_mode="raw", loop=True, pingpong=True)
    meta = json.loads((tmp_path / "idle_animation.json").read_text())
    assert meta["pingpong"] is True and meta["frameCount"] == 6
    result = asset_qa.analyze_animation_qa(tmp_path / "idle_sheet.png", meta)
    assert "duplicate_frames" not in result["qa_flags"]
    assert "reversed_duplicate_recovery" not in result["qa_flags"]
    native = asset_qa.analyze_animation_qa(tmp_path / "idle_sheet.png", {**meta, "sourceKind": "native"})
    assert native["qa_metrics"]["duplicate_frame_count"] == result["qa_metrics"]["duplicate_frame_count"]
    ordinary = asset_qa.analyze_animation_qa(tmp_path / "idle_sheet.png", {**meta, "pingpong": False})
    assert "duplicate_frames" in ordinary["qa_flags"]
