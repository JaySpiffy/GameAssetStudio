"""Local decode regressions, independent of GPU and installed model weights."""
import pytest
from PIL import Image

from scripts import studio


@pytest.mark.parametrize("mode", ["RGB", "L", "RGBA"])
def test_all_black_decode_identifies_clip_and_frame_count(tmp_path, mode):
    for i in range(21):
        Image.new(mode, (4, 4), "black").save(tmp_path / f"{i:04}.png")
    (tmp_path / "readme.txt").write_text("not an image")
    with pytest.raises(ValueError, match=r"wolf.*only black frames \(21 total\) before background removal"):
        studio._check_decoded_animation(tmp_path, "wolf")


@pytest.mark.parametrize("content", ["fade", "dark", "silhouette"])
def test_black_is_allowed_when_clip_has_content(tmp_path, content):
    Image.new("RGB", (8, 8), "black").save(tmp_path / "first.png")
    image = Image.new("RGBA", (8, 8), "black")
    image.putpixel((3, 3), {"fade": (90, 60, 45, 255), "dark": (0, 0, 1, 255),
                             "silhouette": (0, 0, 0, 0)}[content])
    image.save(tmp_path / "last.png")
    studio._check_decoded_animation(tmp_path, "hero")


@pytest.mark.parametrize("cutout", ["birefnet", "none"])
def test_black_wan_output_stops_before_cutout_or_export(monkeypatch, tmp_path, cutout):
    hero = tmp_path / "hero.png"
    Image.new("RGB", (128, 128), "red").save(hero)
    out = tmp_path / "results"
    monkeypatch.setattr(studio, "STUDIO_ROOT", tmp_path)
    monkeypatch.setattr(studio, "upload_image", lambda *a: "hero.png")
    monkeypatch.setattr(studio, "query_gpu_mem_used_mb", lambda: 0)
    monkeypatch.setattr(studio, "http_json", lambda *a, **kw: {"prompt_id": "test"})
    monkeypatch.setattr(studio, "wait_for_prompt", lambda *a, **kw: {
        "outputs": {"9": {"images": [{"filename": f"out{i}.png"} for i in range(5)]}}})
    monkeypatch.setattr(studio, "download_output_image", lambda base, info, dst:
                        Image.new("RGB", (8, 8), "black").save(dst))
    monkeypatch.setattr(studio, "_should_unload_for_birefnet", lambda *a: True)
    monkeypatch.setattr(studio, "free_comfy_memory", lambda *a, **kw: None)
    monkeypatch.setattr(studio, "create_persistent_birefnet_session",
                        lambda: pytest.fail("should not load cutout model"))
    with pytest.raises(ValueError, match="only black frames"):
        studio._batch_run_animations(
            [{"name": "wolf", "start": str(hero), "out": str(out), "prompt": "walk", "cutout": cutout}],
            {"width": 256, "height": 256, "frames": 5, "steps": 6, "cellSize": 256},
            tmp_path, "http://127.0.0.1:9", skip_existing=False, two_phase_wan=False)
    assert not list(out.glob("*_sheet.png"))
