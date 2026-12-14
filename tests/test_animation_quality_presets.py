"""Pure CPU checks for the three local Wan shortcuts. No HTTP or worker startup."""
import asyncio
import inspect
import json
from pathlib import Path
import shutil
import subprocess

from PIL import Image
import pytest

from scripts import generate_directional_character as directional
from studio_mcp import server as mcp
from studio_ui import server

ROOT = Path(__file__).resolve().parents[1]
PRESETS = [
    ("fast480", 480, 4, 256, 8, 0),
    ("high20", 640, 20, 512, 12, 0),
    ("fast480", 480, 4, 256, 8, 64),
]


def read(path):
    return (ROOT / path).read_text(encoding="utf8")


def test_motion_buttons_and_manual_edits():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for the browser event test")
    html = read("studio_ui/index.html")
    core = read("studio_ui/static/js/app_core.js")
    studios = read("studio_ui/static/js/app_studios.js")
    for prefix in ("anim", "dir", "db"):
        assert 'id="' + prefix + 'QualityPresets"' in html
    assert 'id="dbPixelCrisp" checked' not in html
    assert 'id="dirPixelCrispChk" checked' not in html
    assert '...directionalMotionFields("dir")' in studios
    assert '...directionalMotionFields("db")' in studios
    assert '...animationQualityFields("anim")' in core
    controls = core[core.index("function updateAnimSheetSize"):core.index("let _cachedVideoWorkflows")]
    script = r"""
const assert = require("node:assert/strict");
const els = {};
function element() {
  return {value:"", checked:false, style:{}, children:[], events:{}, attrs:{},
    append(...children){this.children.push(...children)},
    addEventListener(k,f){(this.events[k] ||= []).push(f)},
    fire(k){for (const f of this.events[k] || []) f()},
    setAttribute(k,v){this.attrs[k]=String(v)},
    classList:{toggle(){}}
  };
}
const document = {createElement:element,getElementById:id=>els[id]};
for (const [,id] of html.matchAll(/id="([^"]+)"/g)) els[id]=element();
for (const [,id,body] of html.matchAll(/<select [^>]*id="([^"]+)"[^>]*>([\s\S]*?)<\/select>/g)) {
  const options = [...body.matchAll(/<option value="([^"]*)"([^>]*)>/g)];
  if (!options.length) continue;
  let value = (options.find(m=>m[2].includes("selected")) || options[0])[1];
  Object.defineProperty(els[id],"value",{get(){return value},set(v){
    value = options.some(m=>m[1]===String(v)) ? String(v) : "";
  }});
}
""" + controls + r"""
for(const prefix of ["anim","dir","db"]){
  const group = els[prefix+"QualityPresets"];
  const buttons = group.children.filter(c=>c.type==="button");
  assert.deepEqual(buttons.map(b=>b.textContent),["Fast Preview","High Detail 2D","Retro Pixel (64px)"]);
  const fields=()=> prefix==="anim" ? animationQualityFields(prefix) : directionalMotionFields(prefix);
  assert.ok(buttons.every(b=>!b.disabled));
  for(const i of [2,1,0,1]){
    buttons[i].fire("click");
    const [qualityTier,, ,cellSize,targetFrames,grid]=presets[i];
    assert.deepEqual(fields(),{qualityTier,cellSize,targetFrames,
      ...(prefix==="anim"?{pixelArtGrid:grid}:{pixelCrisp:!!grid})});
    assert.equal(buttons[i].attrs["aria-pressed"],"true");
  }
  const cell = els[prefix==="db"?"dbCellSize":prefix+"CellSizeSel"];
  cell.value="128"; cell.fire("change");
  assert.equal(fields().cellSize,128);
  assert.ok(buttons.every(b=>b.attrs["aria-pressed"]==="false"));
  buttons[1].fire("click");
}
assert.match(els.animSheetSize.textContent,/2048 × 1536/);
function updateAnimEndKeyframeRow() {}
els.animVideoBackendSel.parentElement={};
for(const prefix of ["anim","dir"]){
  const mode = prefix==="anim" ? els.animDrawingMode : els.dirCharAnimModeSel;
  const old = mode.value;
  els[prefix+"QualityPresets"].children[2].fire("click");
  mode.value="keyframe_sprites";mode.fire("change");
  let f=animationQualityFields(prefix);
  assert.deepEqual([f.targetFrames,f.cellSize,f.pixelArtGrid],[4,512,0]);
  assert.ok(els[prefix+"QualityPresets"].children[0].disabled);
  mode.value=old;mode.fire("change");
  f=animationQualityFields(prefix);
  assert.deepEqual([f.targetFrames,f.cellSize,f.pixelArtGrid],[8,256,64]);
  els[prefix+"QualityPresets"].children[1].fire("click");
}
els.dirCharAnimModeSel.value="fast_procedural";els.dirCharAnimModeSel.fire("change");
assert.ok(els.dirQualityPresets.children.filter(c=>c.type==="button").every(b=>b.disabled));
assert.equal(els.dirCharTierSel.value,"fast8");
els.animVideoBackendSel.value="custom_workflow";els.animVideoBackendSel.fire("change");
assert.ok(els.animQualityPresets.children.every(b=>b.disabled));
els.animVideoBackendSel.value="wan2.2";els.animVideoBackendSel.fire("change");
assert.equal(els.animQualityPresets.children[1].attrs["aria-pressed"],"true");
"""
    subprocess.run([node, "-"], input="const html=" + json.dumps(html) +
                   ",presets=" + json.dumps(PRESETS) + ";\n" + script,
                   text=True, encoding="utf-8", check=True, timeout=15)


@pytest.mark.parametrize("tier,size,steps,cell,frames,grid", PRESETS + [
    ("lightning4", 512, 4, 384, 16, 96), ("pixel_high", 512, 16, 128, 8, 0)])
def test_animation_request(tmp_path, monkeypatch, tier, size, steps, cell, frames, grid):
    # Use the real request builder without invoking the route or enqueueing a job.
    monkeypatch.setattr(server, "JOBS_ROOT", tmp_path)
    (tmp_path / "src").mkdir()
    Image.new("RGB", (16, 16), "orange").save(tmp_path / "src/hero.png")
    app = server.build_app(object())
    route = next(r for r in app.router.routes() if r.resource.canonical == "/api/run/animate")
    build = inspect.getclosurevars(route.handler).nonlocals["_build_single_animate_payload"]
    args = dict(sourceJobId="src", sourceFile="hero.png", preset="idle", qualityTier=tier,
                cellSize=cell, targetFrames=frames, pixelArtGrid=grid)
    item, defaults, *_ = asyncio.run(build(args, tmp_path))
    for config in (item, defaults):
        assert tuple(config[k] for k in ("width", "height", "steps", "cellSize",
                                          "targetFrames", "pixelArt")) == (size, size, steps, cell, frames, grid)


@pytest.mark.parametrize("tier,size,steps,cell,frames,grid", PRESETS)
def test_directional_settings(tier, size, steps, cell, frames, grid):
    for turnaround in ("pbr20", "fast8"):
        cfg = directional._resolve_directional_stage_settings(
            pixel_crisp=bool(grid), cell_size=cell, tier=turnaround, quality_tier=tier)
        assert (cfg["wan_size"], cfg["wan_steps"], cfg["pixel_art_grid"]) == (size, steps, grid)
        assert cfg["wan_no_lightning"] == (steps == 20)
        assert cfg["steps"] == (20 if turnaround == "pbr20" else 8)


def test_mcp_optional_fields(monkeypatch):
    monkeypatch.setattr(mcp, "_http_json", lambda *a, **kw: kw["body"])
    tools = {t["name"]: t["inputSchema"]["properties"] for t in mcp.TOOLS}
    for tool in ("animate_sprite", "batch_animate_sprites"):
        assert {"lightning4","pixel_high","high20","fast480"} <= set(tools[tool]["quality_tier"]["enum"])
    for tool, data in [("generate_directional_character", {"name":"A"}),
                       ("batch_directional_characters", {"characters":[{"name":"A"}]})]:
        legacy = mcp._handle_tool_call(tool, data)
        assert "qualityTier" not in legacy and "targetFrames" not in legacy
        assert legacy["tier"] == "fast8" and not legacy["pixelCrisp"]
        assert tools[tool]["quality_tier"]["enum"] == ["fast480", "high20"]
        sent = mcp._handle_tool_call(tool, dict(data, quality_tier="high20", target_frames=12,
                                              cell_size=512, anim_mode="gpu_wan"))
        assert (sent["qualityTier"], sent["targetFrames"], sent["cellSize"]) == ("high20", 12, 512)


def test_preset_guidance():
    for path in ("skills/game-asset-studio/SKILL.md", "studio_mcp/README.md"):
        for label in ("High Detail 2D", "Fast Preview", "Retro Pixel (64px)", "fast480", "high20"):
            assert label in read(path)
    p = json.loads(read("profiles/pixel_art_retro.json"))
    assert "chunky 64px retro pixel-art" in p["description"].lower() and p["pixelArtGrid"] == 64


@pytest.mark.parametrize("tier,size,steps,cell,frames,grid", PRESETS + [
    ("", 512, 4, 256, 8, 0), ("", 480, 4, 256, 8, 64)])
def test_directional_request_to_stage_b(tmp_path, monkeypatch, tier, size, steps, cell, frames, grid):
    # Save a local, motion-less kit. Stop at the manifest boundary before any worker runs.
    jobs, kits, chars = (tmp_path / key for key in ("jobs", "kits", "chars"))
    for module, root_name, root in [(server, "DIRECTIONAL_KITS_ROOT", kits),
                                    (server, "JOBS_ROOT", jobs), (server, "CHARACTERS_ROOT", chars),
                                    (directional, "DIR_ROOT", kits), (directional, "JOBS_ROOT", jobs)]:
        monkeypatch.setattr(module, root_name, root)
    (jobs / "fixture").mkdir(parents=True)
    Image.new("RGBA", (32, 32), "orange").save(jobs / "fixture/hero.png")
    app = server.build_app(object())
    route = next(r for r in app.router.routes() if r.resource.canonical == "/api/directional_characters/generate")
    prepare = inspect.getclosurevars(route.handler).nonlocals["_create_and_enqueue_directional_kit"]
    data = dict(name="Offline", sourceJobId="fixture", sourceFile="hero.png", cellSize=cell,
                actions=[], pixelCrisp=bool(grid), directionMode="2dir", animMode="gpu_wan", generateGpu=False)
    if tier:
        data.update(qualityTier=tier, targetFrames=frames)
    kit, _, _ = asyncio.run(prepare(data, broadcast_lists=False))
    kit["actions"] = ["walk"]
    if not tier:
        # Simulate a saved kit from an earlier version.
        kit.pop("quality_tier", None)
        kit.pop("target_frames", None)
    directional.directional_character.save_directional_kit_raw(kits, kit)
    monkeypatch.setattr(directional.studio_cli, "free_comfy_memory", lambda *a, **kw: None)

    class ManifestReady(Exception):
        pass

    def capture(args):
        manifest = json.loads(Path(args[0]).read_text(encoding="utf8"))
        defaults = manifest["animDefaults"]
        assert manifest["animations"]
        for item in manifest["animations"]:
            merged = {**defaults, **item}
            assert tuple(merged[k] for k in ("width", "height", "steps", "cellSize",
                                              "targetFrames", "pixelArt")) == (size, size, steps, cell, frames, grid)
        raise ManifestReady

    monkeypatch.setattr(directional, "_run_studio_batch", capture)
    with pytest.raises(ManifestReady):
        directional.run_generation(kit["id"], stage_only="b", anim_mode="gpu_wan")
