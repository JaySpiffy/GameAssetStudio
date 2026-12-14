"""Community 1.3.1 regression checks. No live models, services or projects."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import urllib.request
import wave
from zipfile import ZipFile

import numpy as np
from PIL import Image
import pytest

from studio_runtime import (asset_qa, audio_qa, directional_character, export_formats as fmt,
                            export_validator, material_maps, style_guide, world_kit)
from studio_ui import server

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return (ROOT / name).read_text(encoding="utf-8-sig")


def test_01_full_palette():
    colors = ["#001255", "#27f3ff", "#7145da", "#0088a8", "#c45e31", "#deb037", "#22dd51", "#fb3344"]
    spec = style_guide.compile_style_directives({"palette": colors, "style_guide": {"enabled": True}})
    for color in colors:
        assert style_guide.hex_to_color_phrase(color) in spec["positive_suffix"]


def test_02_missing_prop(tmp_path):
    from scripts.generate_world_kit import _expand_world_only_aliases
    kit = {"id": "test", "status": "ready", "components": [
        {"kind": "prop", "id": "prop_basket", "file": "basket.png", "status": "ready"}]}
    result = world_kit._hydrate_world_kit(tmp_path, kit)
    assert result["components"][0]["status"] != "ready" and result["status"] != "ready"
    assert "prop_basket" in _expand_world_only_aliases(["basket"], kit)
    assert "prop_basket" in _expand_world_only_aliases(["props"], kit)


def test_02_stale_file_cannot_satisfy_retry(tmp_path, monkeypatch):
    from scripts import generate_world_kit as worker
    monkeypatch.setattr(worker, "WORLDS_ROOT", tmp_path / "worlds")
    monkeypatch.setattr(worker, "JOBS_ROOT", tmp_path / "jobs")
    kit = world_kit.create_world_kit(worker.WORLDS_ROOT, name="Market", tile_size=64,
                                    props=[{"id": "basket", "name": "Basket"}], generate_gpu=False)
    def empty_summary(args):
        Path(args[args.index("--summary-out") + 1]).write_text('{"stills": []}')
    monkeypatch.setattr(worker, "_run_studio_batch", empty_summary)
    with pytest.raises(RuntimeError, match="basket"):
        worker.run_generation(kit["id"], only=["prop_basket"])
    saved = world_kit.get_world_kit(worker.WORLDS_ROOT, kit["id"])
    assert saved["status"] == "incomplete"
    assert next(c for c in saved["components"] if c["id"] == "basket")["status"] == "missing"


def pack(tmp_path, blank=False, width=8, speed=16):
    name = "run"
    aj = {"name": name, "fps": 16, "spriteSheet": "run_sheet.png", "cellWidth": 8, "cellHeight": 8,
          "frameCount": 16, "frames": [{"x": i % 4 * 8, "y": i // 4 * 8, "w": width, "h": 8,
                                      "duration": 1, "durationMs": 62} for i in range(16)]}
    sheet = Image.new("RGBA", (32, 32), "blue")
    if blank:
        sheet.paste((0, 0, 0, 0), (8, 8, 16, 16))
    sheet.save(tmp_path / "run_sheet.png")
    tres, _ = fmt.build_godot_combined_spriteframes_tres(
        [{"clip_name": name, "anim_json": dict(aj, fps=speed), "sheet_rel_path": "run_sheet.png"}], "res://test")
    path = tmp_path / "pack.zip"
    with ZipFile(path, "w") as z:
        z.write(tmp_path / "run_sheet.png", "run_sheet.png")
        z.writestr("run_animation.json", json.dumps(aj))
        z.writestr("manifest.json", json.dumps({"godot_res_root": "res://test"}))
        z.writestr("anim.tres", tres)
    return export_validator.validate_export_pack(path)


@pytest.mark.parametrize("blank,width", [(True, 8), (False, 7)])
def test_03_bad_cells(tmp_path, blank, width):
    result = pack(tmp_path, blank, width)
    assert any("cell" in e for e in result["errors"]), result


def test_03_world_atlas_padding(tmp_path):
    sheet = Image.new("RGBA", (64, 48), "green")
    for index in (47, 46):
        x = index % 8 * 8
        sheet.paste((0, 0, 0, 0), (x, 40, x + 8, 48))
        sheet.save(tmp_path / "blob.png")
        with ZipFile(tmp_path / "world.zip", "w") as z:
            z.write(tmp_path / "blob.png", "textures/tiles/atlas_blob.png")
            z.writestr("world_manifest.json", json.dumps({"tile_size": 8, "autotile_bitmask_map": {}}))
        result = export_validator.validate_export_pack(tmp_path / "world.zip")
        assert result["valid"] == (index == 47), result


def test_04_user_names_and_root():
    clips = [{"anim_json": {"name": n, "frames": [{"x": 0, "y": 0, "w": 8, "h": 8}]},
              "sheet_rel_path": n + ".png"} for n in ["run", "strike_high", "Strike Low-2"]]
    assert fmt.build_godot_combined_spriteframes_tres(clips, "res://test")[1] == ["run", "strike_high", "Strike Low-2"]
    assert fmt.character_resource_root("", "fox", "Fox v2") == fmt.character_resource_root("", "fox", "Fox v1")
    assert fmt.character_resource_root("res://mine", "fox", "new") == "res://mine"


def test_05_fractional_timing(tmp_path):
    good = pack(tmp_path)
    assert good["valid"], good
    assert not pack(tmp_path, speed=10)["valid"]


def test_06_reimport_result():
    gd = read("integrations/godot4/addons/game_asset_studio_sync/studio_sync_dock.gd")
    assert "await _trigger_rescan(" in gd and "Sync failed" in gd
    assert "is_scanning()" in gd and "ResourceLoader.load(" in gd and "CACHE_MODE_IGNORE" in gd


def js(fn, body):
    if not shutil.which("node"):
        pytest.skip("Node required for isolated JS checks")
    src = read("studio_ui/static/js/app_core.js")
    defs = []
    for name in fn:
        pos = src.index("function " + name + "(")
        defs.append(src[pos:src.index("\n}", pos)+2])
    subprocess.run(["node", "-e", "\n".join(defs) + "\n" + body], check=True)


def test_07_profile_refresh():
    js(["restoreProfile","renderProfilesList"], """
const state={activeProjectId:'x'}, esc=x=>x, getActiveProject=()=>({id:'x',default_profile:'topdown_rpg_sprite'});
let saved;
const sessionStorage={getItem:()=>saved,setItem:(k,v)=>saved=v};
const el={value:'', options:[{value:'custom'}],dataset:{}};
const document={getElementById:id=>id==='profileSel'?el:null};
const profiles=[{file:'topdown_rpg_sprite'},{file:'custom'}];
renderProfilesList(profiles);
el.value='custom'; el.onchange();
renderProfilesList(profiles);
if(el.value!=='custom')throw Error(el.value);
el.value=''; el.dataset={};
renderProfilesList(profiles);
if(el.value!=='custom')throw Error(el.value);
""")


def test_08_cell_size(tmp_path):
    job = tmp_path / "jobs/test"
    job.mkdir(parents=True)
    Image.new("RGBA", (64,64), "red").save(job / "hero.png")
    kit = directional_character.create_directional_kit(
        tmp_path / "kits", job.parent, tmp_path / "chars", name="Hero",
        source_job_id="test", source_file="hero.png", actions=[], generate_gpu=False, cell_size=512)
    assert kit["cell_size"] == 512


def test_09_duplicate_pose():
    js(["needsPoseWarning"], """
for(const preset of ['attack','jump','land','hurt','idle']){
 let p={preset,sourceJobId:'j',endJobId:'j',sourceFile:'a',endFile:'a'};
 if(needsPoseWarning(p)!==(preset!=='idle')||needsPoseWarning({...p,endFile:'b'}))throw Error(preset);
}
""")
    src = read("studio_ui/static/js/app_core.js")
    assert src.index("needsPoseWarning(payload)") < src.index('fetch("/api/run/animate"')


def test_09_same_pixels_different_names(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "JOBS_ROOT", tmp_path)
    (tmp_path / "j").mkdir()
    for file in ("a.png", "b.png"):
        Image.new("RGB", (4, 4), "red").save(tmp_path / "j" / file)
    body = dict(preset="jump", sourceJobId="j", sourceFile="a.png", endFile="b.png")
    with pytest.raises(server.web.HTTPConflict):
        server._check_motion_poses(body)
    server._check_motion_poses(dict(body, allowIdenticalPoses=True))


def test_09_mcp_confirmation(monkeypatch):
    from studio_mcp import server as mcp
    calls = []
    def capture(*args, **kwargs):
        calls.append((args, kwargs))
        return {"job_id": "mock"}
    monkeypatch.setattr(mcp, "_http_json", capture)
    item = dict(source_job_id="fixture", source_file="a.png", end_file="b.png", preset="attack")
    for allow in (False, True):
        args = dict(item, allow_identical_poses=allow)
        for tool, body in [("animate_sprite", args), ("batch_animate_sprites", {"items": [args]})]:
            calls.clear()
            mcp._handle_tool_call(tool, body)
            sent = calls[0][1]["body"]
            if "items" in sent:
                sent = sent["items"][0]
            assert sent.get("allowIdenticalPoses", False) is allow


def test_10_silent_tail(tmp_path):
    data = np.zeros(32000, dtype="<i2")
    data[1:12000] = np.random.default_rng(52).integers(-8192, 8192, 11999)
    file = tmp_path / "noise.wav"
    with wave.open(str(file), "wb") as out:
        out.setparams((1, 2, 8000, 0, "NONE", ""))
        out.writeframes(data.tobytes())
    qa = audio_qa.analyze_audio_file(file, loop=True)
    assert not qa["checks"]["loop_seamless"] and not qa["ok"] and qa["score"] < 100
    assert qa["metrics"]["trailing_silence_ms"] >= 2500


def test_11_wicker(tmp_path):
    job = tmp_path / "jobs/basket"
    job.mkdir(parents=True)
    roots = {"jobs_root":job.parent, "packs_root":tmp_path/"packs"}
    target = {"target_type":"job_still", "source_id":"basket", "item_id":"still:wicker"}
    file = job / "wicker_concept_nvfp4_s1_rgba_128.png"
    Image.new("RGBA", (48, 48), "#c28a3f").save(file)
    result = material_maps.generate_material_maps(roots, target)
    assert "emissive" not in result["files"] and "emissive" not in result["map_urls"]
    for engine in ["godot4", "unity", "generic"]:
        exp = material_maps.export_material_bundle(roots, roots["packs_root"], target, target_engine=engine)
        with ZipFile(roots["packs_root"] / (exp["pack_id"] + ".zip")) as z:
            assert not any("emissive.png" in p.lower() for p in z.namelist())

    im = Image.new("RGBA", (48, 48), "#c28a3f")
    maps, _ = material_maps.compute_material_maps(im)
    assert not maps["emissive"].getbbox()
    im.paste((255,240,82,255), (18,18,30,30))
    assert material_maps.compute_material_maps(im)[0]["emissive"].getbbox()


def test_12_worker_order():
    s = server.StudioState.__new__(server.StudioState)
    s.job = {"running": False}
    s.queue_paused = s.gpu_interactive_active = False
    s.queue_items = [{"job_id": k, "status": "queued", "kind": k} for k in ("stills", "animations")]
    s.last_model_family = server._infer_queue_model_family(s.queue_items[1])
    next_job = server._pick_next_queued_item(s.queue_items, s.last_model_family)
    assert next_job["job_id"] == "animations"
    assert s.queue_snapshot()["items"][0]["job_id"] == next_job["job_id"]
    assert s.queue_snapshot()["items"][0]["queue_position"] == 1
    s.job = {"running": True, "stage": "encode"}
    s.comfy = {"ws_connected": True, "queue_remaining": 0, "active_node": None}
    assert s.worker_status()["stage"] == "worker"
    s.comfy["active_node"] = "42"
    assert s.worker_status()["stage"] == "encode"


def test_12_worker_routes_progress_to_its_own_monitor(monkeypatch):
    from scripts import studio

    sent = []

    def post(req, data, timeout):
        import io
        sent.append(json.loads(data))
        return io.BytesIO(b"{}")

    monkeypatch.setattr(studio.urllib.request, "urlopen", post)
    monkeypatch.setenv("STUDIO_COMFY_CLIENT_ID", "monitor-123")
    data = {"client_id": "random", "prompt": {}}
    studio.http_json("http://localhost/prompt", data)
    assert sent[-1]["client_id"] == "monitor-123" and data["client_id"] == "random"
    monkeypatch.delenv("STUDIO_COMFY_CLIENT_ID")
    studio.http_json("http://localhost/prompt", data)
    assert sent[-1]["client_id"] == "random"
    s = server.StudioState.__new__(server.StudioState)
    s.job = {"running": True, "stage": "starting"}
    s.comfy = {"ws_connected": True, "active_node": "4", "active_node_label": "KSampler"}
    assert s.worker_status()["stage_detail"] == "KSampler"


def test_13_cpu_image():
    assert "dockerfile: Dockerfile.remote" in read("docker-compose.remote.yml")
    remote = read("Dockerfile.remote")
    # The VFX and scene exporters use Python 3.12 f-string syntax.
    assert "FROM python:3.12-slim" in remote
    assert "FROM python:" in remote and "cuda" not in remote.lower() and "onnxruntime" in remote


def test_14_lite_limits():
    ui = read("docker-compose.lite.yml").split("studio-ui:")[1].split("studio-audio:")[0]
    assert "mem_limit: 10g" in ui and "memswap_limit: 14g" in ui
    assert "MALLOC_MMAP_THRESHOLD_=131072" in ui and "MALLOC_TRIM_THRESHOLD_=131072" in ui


def test_15_unity_duplicate_files(tmp_path):
    clips = []
    for n, color in [("run", "red"), ("rest", "blue")]:
        p = tmp_path / n / "sheet.png"
        p.parent.mkdir()
        Image.new("RGBA",(8,8),color).save(p)
        clips.append({"clip_name":n,"sheet_rel_path":n+"/sheet.png",
                      "anim_json":{"frames":[{"x":0,"y":0,"w":8,"h":8}]}})
    paths = fmt.build_unity_pack_files(tmp_path, "fox", [], clips)
    pngs = {tmp_path/p for p in paths if p.endswith(".png")}
    assert len(pngs) == len({p.read_bytes() for p in pngs}) == 2
    assert len({p.with_suffix(".png.meta").read_bytes() for p in pngs}) == 2


def test_16_discover_ui():
    assert "com.docker.compose.service=studio-ui" in read("studio_mcp/README.md")


def test_17_slim_docs():
    for f in ["README.md","studio_mcp/README.md"]:
        assert "--profile slim" in read(f) and "call_studio_tool" in read(f)


def test_18_ownership_guard():
    for action in ("Start", "Stop"):
        entry = read(action+"-Studio.cmd")
        if "studio-compose.cmd" in entry:
            entry += read("scripts/studio-compose.cmd")
        assert "check-studio-owner.cmd" in entry
    guard = read("scripts/check-studio-owner.cmd")
    assert "com.docker.compose.project.working_dir" in guard
    assert "game-asset-studio-ui" in guard and "game-asset-studio-audio" in guard


def test_19_pinned():
    from scripts.download_models import DOWNLOADS
    for item in DOWNLOADS:
        assert re.fullmatch("[0-9a-f]{64}",item.get("sha256","")), item["id"]
        if "huggingface.co/" in item["url"]:
            assert re.search("/resolve/[0-9a-f]{40}/",item["url"])


def test_19_wrong_content_is_never_promoted(tmp_path, monkeypatch):
    import hashlib
    from scripts import download_models as downloader
    dest = tmp_path / "model"
    dest.with_name("model.part").write_bytes(b"wrong")
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **kw: pytest.fail("Unexpected network access"))
    with pytest.raises(RuntimeError, match="verification"):
        downloader._download_local_file("https://invalid.example/model", dest, 5, hashlib.sha256(b"right").hexdigest())
    assert not dest.exists()


def test_20_reachable_limit():
    js(["updateAnimSheetSize"], """
const hint={style:{}};
const document={getElementById:id=>id==='animSheetSize'?hint:{value:id==='animFramesSel'?48:384}};
updateAnimSheetSize();
if(!hint.style.color||!hint.textContent.includes('3072'))throw Error(hint.textContent);
""")


def test_21_proxy(tmp_path,monkeypatch):
    img=tmp_path/"p.png"
    Image.new("RGB",(12,12)).save(img)
    calls=[]
    class Stub:
        def open(self,*a,**kw):
            calls.append(True)
            raise OSError("offline")
    def build(handler):
        assert handler.proxies == {}
        return Stub()
    monkeypatch.setattr(urllib.request,"build_opener",build)
    monkeypatch.setattr(urllib.request,"urlopen",lambda *a,**kw:None)
    for host in ["127.0.0.1","localhost","[::1]"]:
        asset_qa.run_vlm_semantic_qa(img,endpoint="http://"+host+":1234")
    assert len(calls)==3


def test_22_stub_execution_policy():
    assert re.search(r"-ExecutionPolicy['\"],\s*['\"]Bypass",read("tests/test_release_readiness.py"))


def test_23_beta():
    assert 'RELEASE_VERSION = "1.3.1"' in read("studio_runtime/runtime_diagnostics.py")
    assert '<option value="ltx_video">' not in read("studio_ui/index.html")


def test_24_docker_context():
    assert "docs/evidence" in read(".dockerignore").splitlines()
