"""CPU-only tests of the image actually supplied to the edit worker."""
import json
from pathlib import Path

import pytest
from PIL import Image

from studio_runtime import camera


def anchor(wide=False):
    im = Image.new("RGBA", (240, 320))
    im.paste("red", (16 if wide else 80, 51, 224 if wide else 160, 75))
    im.paste("orange", (87, 75, 153, 124))
    im.paste("green", (65, 124, 175, 190))
    for x in (73, 130):
        im.paste("blue", (x, 190, x + 36, 284))
    im.putpixel((1, 1), (25, 10, 5, 3))
    return im


@pytest.mark.parametrize("wide", [False, True])
def test_portrait_keeps_hat_and_shoulders(wide):
    im = anchor(wide)
    before = im.tobytes()
    bust, box = camera.portrait_reference(im, "auto")
    assert box and box[1] <= 51 and box[3] < 190
    assert bust.getchannel("R").histogram()[255] == im.getchannel("R").histogram()[255]
    assert bust.getchannel("G").getextrema()[1] >= 128
    assert bust.getchannel("B").getextrema()[1] < 255
    assert before == im.tobytes()


def test_wide_hat_with_two_close_boot_tips():
    # Reproduce the 392 x 480 silhouette and last 40 rows of the courier.
    im = Image.new("RGBA", (512, 512))
    im.paste("red", (56, 16, 448, 144))
    im.paste("orange", (112, 144, 360, 244))
    im.paste("green", (96, 244, 416, 400))
    im.paste("green", (160, 400, 344, 456))
    im.paste("blue", (144, 456, 248, 496))
    im.paste("blue", (256, 456, 352, 496))
    crop, box = camera.portrait_reference(im)
    assert box and 244 < box[3] < 325
    assert crop.getchannel("B").getextrema()[1] == 0
    # An opening between full-width jacket panels is not a pair of feet.
    for x, end in [(56, 248), (256, 448)]:
        im.paste("red", (x, 456, end, 496))
    assert camera.portrait_reference(im)[1] is None


def test_bust_override_and_ambiguous_anchors():
    im = anchor()
    for image, mode in [(im, "bust"), (im.crop((50, 51, 180, 154)), "auto"),
                        (Image.new("RGBA", im.size, "red"), "auto")]:
        result, box = camera.portrait_reference(image, mode)
        assert box is None and result.tobytes() == image.tobytes()
    assert camera.portrait_reference(anchor(True), "full_body")[1]
    with pytest.raises(ValueError):
        camera.portrait_reference(im, "guess")


def test_mcp_override(monkeypatch):
    from studio_mcp import server
    monkeypatch.setattr(server, "_http_json", lambda path, method, body: body)
    request = dict(prompts=["hero"], profile="character_portrait.json",
                   ref_job_id="test", ref_file="hero.png", portrait_reference="bust")
    assert server._handle_tool_call("generate_stills", request)["portrait_reference"] == "bust"


@pytest.mark.asyncio
async def test_edit_input(tmp_path, monkeypatch):
    from aiohttp.test_utils import TestClient, TestServer
    from studio_ui import server
    src = tmp_path / "anchor" / "hero.png"
    src.parent.mkdir()
    anchor().save(src)
    initial = src.read_bytes()
    monkeypatch.setattr(server, "JOBS_ROOT", tmp_path)
    monkeypatch.setattr(server, "QUEUE_FILE", tmp_path / "_queue.json")
    state = server.StudioState()
    state.queue_paused = True

    async def record_only(**kwargs):
        return {"queue_status": "queued", "queue_position": 1}

    monkeypatch.setattr(state, "enqueue_batch_job", record_only)
    async with TestClient(TestServer(server.build_app(state))) as client:
        for profile, mode, override, expect in [
            ("character_portrait", "strip", None, True),
            ("character_portrait", "bust", "bust", False),
            ("sideview_2d_sprite", "bust", None, False),
            ("character_portrait", "bust", "invalid", None),
        ]:
            body = dict(profile=profile + ".json", portrait_mode=mode,
                        promptsText="hero: courier", refJobId="anchor", refFile="hero.png")
            if override:
                body["portrait_reference"] = override
            reply = await client.post("/api/run/stills", json=body)
            if expect is None:
                assert reply.status == 400
                continue
            assert reply.status == 200, await reply.text()
            manifest = json.loads((tmp_path / (await reply.json())["job_id"] / "manifest.json").read_bytes())
            assert len(manifest["stills"]) == (4 if mode == "strip" else 1)
            for item in manifest["stills"]:
                assert Path(item["heroRef"]) == src
                with Image.open(item["ref1"]) as img:
                    assert img.size == (768, 768)
                    assert (img.getchannel("B").getextrema()[1] < 150) == expect
                assert bool(item.get("portraitCrop")) == expect
    assert src.read_bytes() == initial
