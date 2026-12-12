# Game Asset Studio

**Official repository:** [github.com/JaySpiffy/GameAssetStudio](https://github.com/JaySpiffy/GameAssetStudio) · by [JaySpiffy](https://github.com/JaySpiffy)

**Generate a character, turn it into animated sprites, and export it straight to Godot 4 or Unity — 100% locally on your own GPU (MIT license, zero subscriptions).**

Open-source local 2D & 2.5D game asset production suite: hero sprites, 4/8-dir `Wan 2.2` & `MiniMax H3` (with synced 32 kHz stereo audio) animations, pluggable ComfyUI video workflows, 47-tile autotiles, 2D normal-map lighting, modular bone rigs, game audio, Godot 4 live-sync, and a 126-tool MCP server on a single 12–16 GB+ consumer GPU.

[![Sponsor JaySpiffy](https://img.shields.io/badge/Sponsor-JaySpiffy-ea4aaa?style=for-the-badge&logo=githubsponsors&logoColor=white)](https://github.com/sponsors/JaySpiffy) [![Game Asset Store on itch.io](https://img.shields.io/badge/itch.io-Game%20Asset%20Store-FA5C5C?style=for-the-badge&logo=itchdotio&logoColor=white)](https://jayspiffy.itch.io/)
[![GitHub Stars](https://img.shields.io/github/stars/JaySpiffy/GameAssetStudio?style=for-the-badge&logo=github)](https://github.com/JaySpiffy/GameAssetStudio/stargazers)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg?style=for-the-badge)](LICENSE)
[![GPU: NVIDIA 12-16GB+ VRAM](https://img.shields.io/badge/GPU-RTX%2030%2F40%2F50%20(12--16GB%2B)-76b900.svg?style=for-the-badge)](#hardware--compatibility)
[![Engines: Godot 4 | Unity | LDtk | Tiled | Aseprite](https://img.shields.io/badge/Exports-Godot%204%20%7C%20Unity%20%7C%20LDtk%20%7C%20Tiled-478cbf.svg?style=for-the-badge)](#engine-exports--godot-4-live-sync)
[![MCP Tools: 126](https://img.shields.io/badge/MCP%20Tools-126%20Stdio-blueviolet.svg?style=for-the-badge)](studio_mcp/README.md)


## Support the Project

> [!NOTE]
> Game Asset Studio is free and open source. If it saves you time, you can [sponsor development on GitHub](https://github.com/sponsors/JaySpiffy) or [browse the game assets I make with it on itch.io](https://jayspiffy.itch.io/).
>
> Want to see what the Studio can make? The [Medieval Fantasy Mega Pack](https://jayspiffy.itch.io/medieval-fantasy-mega-pack-375-hand-painted-props-normal-maps) has a free 10-prop sample. Bug reports, feedback, and sharing the project help too.

![Game Asset Studio Create Hub](docs/evidence/slice18_ui_redesign/01_create_hub_hero_and_cards.png)

<table>
  <tr>
    <td align="center"><img src="docs/evidence/slice9b/moss_knight_walk_e.gif" width="160" alt="Moss Knight Walk"/><br/><sub><b>Wan 2.2 Walk Cycle</b></sub></td>
    <td align="center"><img src="docs/evidence/slice9b/moss_knight_attack_e.gif" width="160" alt="Moss Knight Attack"/><br/><sub><b>Lunge Strike Sheet</b></sub></td>
    <td align="center"><img src="docs/evidence/slice9b/iron_boar_walk_e.gif" width="160" alt="Iron Boar Walk"/><br/><sub><b>Quadruped Stride</b></sub></td>
    <td align="center"><img src="docs/evidence/slice9b/storm_owl_idle_e.gif" width="160" alt="Storm Owl Idle"/><br/><sub><b>Flying Creature Loop</b></sub></td>
  </tr>
</table>

<table>
  <tr>
    <td width="50%"><img src="docs/evidence/slice19_studio_ux/01_split_4dir_above_fold.png" alt="4/8-Dir Character Studio"/><br/><sub><b>4/8-Direction Character &amp; Turntable Studio</b></sub></td>
    <td width="50%"><img src="docs/evidence/slice19_studio_ux/04_tabbed_workbench_lighting_and_hotkeys.png" alt="Refine Workbench & 2D Lighting"/><br/><sub><b>Refine Workbench, Pixel Editor &amp; Live 2D Normal Lighting</b></sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/evidence/slice12_13/slice12_modular_rig_and_transitions_proof.png" alt="Modular 2D Skeletal Rig"/><br/><sub><b>Modular 2D Bone Rigs &amp; Equipment Slots</b></sub></td>
    <td width="50%"><img src="docs/evidence/slice7/godot_world_tilemap_1080p.png" alt="Godot 4 World Tilemap"/><br/><sub><b>Seamless World Tiles, 47-Tile Blob Atlases &amp; Godot 4 Export</b></sub></td>
  </tr>
</table>

---

## Why Game Asset Studio?

Most AI game-art scripts stop at generating raw square PNGs. **Game Asset Studio** handles the entire production pipeline locally with **zero API quotas or monthly fees**:

1. **Characters, Pose Kits & 4/8-Dir Turnarounds**
   - Text-to-sprite (`Qwen-Image-2512`), GPU `BiRefNet` transparent RGBA cutouts, halo/matte cleanup, and OKLab palette-locked pixel grids (`EPX` / nearest-neighbor).
   - Reference-locked 11-pose fighting/RPG character kits (`Qwen-Image-Edit-2511`), custom OpenPose skeleton editors, and `2dir`/`4dir`/`8dir` turnarounds.
   - **Modular 2D Rig Studio:** Slice hero sprites or custom equipment PNGs onto hierarchical 2D skeletons (`humanoid_standard`, `quadruped_standard`, `flying_standard`) with action & transition clips.
2. **Sprite Animations, Pluggable Video Workflows & Synced MiniMax H3 Audio**
   - Two-phase High→Low `Wan 2.2 14B` I2V, FLF2V, and multi-keyframe combo chains (`4–48` frames), constant-scale bounding-box registration, spark/prop-preserving non-destructive cutout cleanup (`auto` / `off` / `strict` with `_sheet_uncleaned.png` backups), foot-slide/seam/identity QA, external sprite-sheet ingest, and frame timeline editors.
   - **Pluggable Local Video Backends (`wan2.2` | `minimax_h3` | `ltx_video` | `custom_workflow`):** Run native `MiniMax H3` (`MiniMaxH3ImageToVideo` + 8-step Turbo LoRA + 32 kHz stereo audio WSOLA-retimed onto the packed sprite sheet & Godot 4 timeline), `LTX-Video`, or bring any ComfyUI **Workflow → Export (API)** JSON with automatic container FPS/timestamp probing.
3. **Worlds, 47-Tile Autotiles & Interactive Scene Assembler**
   - Strictly orthographic seamless terrain/water tiles, 47-tile blob / isometric / side-scroller autotile atlases, isolated world props, horizontal-wrap parallax backdrops, collision painting, and playable 2D scene assembly.
4. **UI Kits & Visual HUD Layout Builder**
   - Cohesive 9-slice panels, 5-state buttons, bars, slots, item icons, and a drag-and-drop anchor-responsive HUD layout editor.
5. **Refine Workbench, Pixel Editor & 2D PBR Lighting**
   - Non-destructive 20-step undo/redo history, pixel-art brush/flood/dither tools, `EPX` & AI upscaling/outpainting, SHA-256 guarded AI mask inpainting, and OpenGL `+Y` normal / roughness / emissive map synthesis with real-time multi-light preview.
6. **Audio Studio (`:8192`) — SFX, Emotional Voice & Looping Music**
   - Mutual-exclusion GPU VRAM manager lazy-loading at most one audio model at a time (SFX via `Stable Audio Open Small` / `TangoFlux` / CC0 procedural synth; emotional VO & zero-shot voice cloning via `Qwen3-TTS` & `Chatterbox`; music loops via `ACE-Step 1.5`), synced directly to animation timelines.
7. **AI Agent Native (`126` Stdio MCP Tools + Bundled Skills)**
   - Drive every studio end-to-end from **Claude Code, Cursor, OpenAI Codex, or Google Antigravity** via zero-dependency [`studio_mcp/server.py`](studio_mcp/server.py) and ready-to-use agent skills under [`skills/`](skills/).

---

## Hardware & Compatibility

Game Asset Studio **automatically detects your GPU architecture** at runtime ([`studio_runtime/gpu_caps.py`](studio_runtime/gpu_caps.py)):

| Setup | Recommended Mode | How It Runs |
| --- | --- | --- |
| **NVIDIA RTX 50-Series (16 GB+ VRAM)** *(e.g. RTX 5070 Ti, 5080, 5090)* | `docker-compose.yml` + `--preset blackwell` | Native Blackwell `NVFP4` UNETs + selective `SageAttention 2.2` (`sm_120`). |
| **NVIDIA RTX 30 / 40-Series (16–24 GB VRAM)** *(e.g. RTX 3090, 4060 Ti 16GB, 4070 Ti Super, 4080, 4090)* | `docker-compose.yml` + `--preset starter` | Auto-falls back to `ComfyUI-GGUF` (`Q4_K_M` / `Q6_K`) + `FP8` Wan 2.2 + `SageAttention 2.2` (`sm_86`/`sm_89`). |
| **NVIDIA 12 GB VRAM / 16–32 GB Host RAM** *(e.g. RTX 3060 12GB, 4070)* | `docker-compose.yml` + `docker-compose.lite.yml` + `--preset starter` | Lower container RAM/SHM caps & `--reserve-vram 2.0` for `Q4_K_M` stills, pose kits, worlds, UI, and procedural/timeline tools. |
| **macOS / AMD GPU / Low-VRAM Laptop** | `docker-compose.remote.yml` | Runs `studio-ui`, Refine Workbench, Godot/Unity exporters, and all 126 MCP tools locally on CPU while pointing `COMFYUI_URL` to a RunPod / cloud / LAN ComfyUI server. |

> **Note:** Local neural generation requires **Windows (WSL2 Docker Desktop) or Linux** with NVIDIA Container Toolkit (`12 GB+` VRAM for stills/edits; `16 GB+` VRAM recommended for local `Wan 2.2 14B` animations).

---

## Quickstart (Clone, Start, Download, Open)

### 1. Clone & Start the Studio Stack
```bash
git clone https://github.com/JaySpiffy/GameAssetStudio.git
cd GameAssetStudio

# Standard 16 GB+ VRAM & 64 GB RAM stack (ComfyUI :8188 | Studio UI :8190 | Audio Studio :8192):
docker compose up -d --build

# Or on 12 GB VRAM / 16-32 GB RAM PCs:
docker compose -f docker-compose.yml -f docker-compose.lite.yml up -d --build

# Or CPU-only local UI pointing to a remote/cloud ComfyUI server (macOS / AMD / 8 GB laptop):
COMFYUI_URL=https://your-remote-comfyui:8188 docker compose -f docker-compose.remote.yml up -d --build
```
*(To skip compiling `SageAttention` C++/CUDA kernels for a faster initial image build, pass `--build-arg INSTALL_SAGEATTN2=0`.)*

### 2. Download Commercial-Safe Model Weights (Cross-Platform Python)
[`scripts/download_models.py`](scripts/download_models.py) uses only the Python 3 standard library, supports HTTP resume, and downloads directly into the fast Docker `ext4` model volume:

```bash
# RTX 30 / 40 / 50 Universal Starter Pack (~37 GB — stills, edits, pose kits, cutouts):
python scripts/download_models.py --preset starter --in-docker

# OR RTX 50-Series Native Blackwell FP4 Pack (~35 GB):
python scripts/download_models.py --preset blackwell --in-docker

# Optional: Add Wan 2.2 14B Sprite & VFX Animation Suite (+35 GB, Apache 2.0):
python scripts/download_models.py --preset anim --in-docker

# Optional: Add MiniMax H3 Video + Synced 32 kHz Stereo Audio Suite (+39 GB, 16 GB+ VRAM / 64 GB RAM):
# NOTE: MiniMax H3 Community License excludes the EU, UK, US & South Korea without separate MiniMax authorization.
# In those regions, use the default Apache 2.0 Wan 2.2 backend (--preset anim) instead.
python scripts/download_models.py --preset minimax_h3 --in-docker
```

### 3. Open the Studio
Visit **http://127.0.0.1:8190** (or use `Start-Studio.cmd [lite|remote]` / `Stop-Studio.cmd [lite|remote]` on Windows, `./start-studio.sh [lite|remote]` / `./stop-studio.sh [lite|remote]` on Linux/macOS — or set `STUDIO_MODE=lite|remote` in `.env`).

---

## Engine Exports & Godot 4 Live Sync

Every studio exports validated, drop-in engine bundles (`validate_export_pack`):
- **Godot 4.3+ / 4.6:** SpriteFrames `.tres` with exact tick-derived frame durations, MaxRects trimmed `AtlasTexture` margins (`50–65%` smaller VRAM footprint), pre-configured lossless `.png.import` sidecars (including OpenGL `+Y` normal & roughness maps), TileSet autotiles, collision layers, and timeline audio cues.
  - **1-Click Godot 4 Live Sync Plugin:** Copy [`integrations/godot4/addons/game_asset_studio_sync`](integrations/godot4/addons/game_asset_studio_sync) (or download `/api/integrations/godot4_plugin.zip` from the running UI) into your Godot project's `addons/` folder for incremental SHA-256 live syncing.
- **Unity 2D:** Sprite sheets, `.png.meta` slice/pivot definitions, `.anim` clips, and materials.
- **LDtk 1.5.3 / Tiled 1.10 / Aseprite / Generic ZIP:** Ready-to-open level projects, JSON frame tags, and clean RGBA packs.

---

## AI Agent Integration (MCP + Skills)

Point any MCP-compatible coding agent at [`studio_mcp/server.py`](studio_mcp/server.py) (Python 3.10+ stdlib only, zero pip packages required):

```json
{
  "mcpServers": {
    "game-asset-studio": {
      "command": "python",
      "args": ["/path/to/GameAssetStudio/studio_mcp/server.py"],
      "env": {
        "GAME_ASSET_STUDIO_URL": "http://127.0.0.1:8190"
      }
    }
  }
}
```
- Full reference of all **126 MCP tools**: [`studio_mcp/README.md`](studio_mcp/README.md)
- Reusable art-direction, studio workflow, and Godot 4 polish skills: [`skills/`](skills/)

---

## CLI Usage & Tests

```bash
# Generate an isolated RGBA sprite from the CLI (quant auto-detects NVFP4 vs GGUF Q4/Q6):
python scripts/studio.py generate \
  --profile profiles/sideview_2d_sprite.json \
  --prompt "Compact playable 2D action-platformer knight character sprite in side profile facing right" \
  --seed 603 \
  --out ./output/cli_demo \
  --name knight_idle

# Run the unit + HTTP/MCP integration test suite (69 test modules):
pytest -v
```

---

## Model & Audio Licenses

Game Asset Studio's codebase is **MIT licensed** ([`LICENSE`](LICENSE)). Upstream weights downloaded on demand carry the following licenses:

| Domain | Models | Upstream License |
| --- | --- | --- |
| **Stills & Pose/Style Edits** | `Qwen-Image-2512` (GGUF / NVFP4), `Qwen-Image-Edit-2511`, `LightX2V` LoRAs, `FLUX.2 [klein] 4B` | **Apache 2.0** |
| **Background Matting** | `BiRefNet-general-epoch_244.onnx` | **MIT** |
| **Sprite & VFX Animation (Default)** | `Wan 2.2 I2V/FLF2V 14B` (FP8 / NVFP4), `UMT5-XXL`, `Wan 2.1 VAE` | **Apache 2.0 (Worldwide)** |
| **Optional Video + Audio (`--preset minimax_h3`)** | `MiniMax H3` FL2VA + Turbo LoRA *(opt-in only; NOT included in `starter`/`blackwell`/`anim`/`full`)* | **MiniMax H3 Community License — excludes EU, UK, US & South Korea** without separate MiniMax authorization (use Apache 2.0 `Wan 2.2` in those regions) |
| **Voice & Music (`studio-audio`)** | `Qwen3-TTS 1.7B`, `ACE-Step 1.5` (**Apache 2.0**); `Chatterbox` (**MIT**); built-in Procedural Synth (**CC0**) | **Apache 2.0 / MIT / CC0** |
| **Optional SFX (`studio-audio`)** | `Stable Audio Open Small` (Stability Community License, free `< $1M/yr` rev); `TangoFlux` (non-commercial research — flagged in UI/manifests) | **Community / Research** |

---

## Roadmap (`v1.3.0`+) & Community

Have a sprite showcase, GPU timing report, or feature request? Join [**GitHub Discussions**](https://github.com/JaySpiffy/GameAssetStudio/discussions) or open an issue!

- **10–12 GB VRAM Polish:** Tighter GGUF / offload presets, smoother `docker-compose.lite.yml` defaults for RTX 3080 / 4070 cards, and clearer hardware preflight diagnostics.
- **Optional `--preset 3d` (`TRELLIS.2` + 3D-to-2D Sprite Baker):** Generate textured `.glb` meshes with PBR maps from any clean `BiRefNet` cutout sprite right in the browser, export directly to Godot 4 / Unity, and bake mathematically consistent 4/8-direction 2D sprites + normal maps from a 3D mesh (plus an optional companion guide for pointing Blender + `StableGen` at your existing `:8188` ComfyUI container).
- **More Community Video & Engine Presets:** Additional pluggable ComfyUI video workflows and engine export profiles based on user feedback.

---

## Troubleshooting
- **WSL2 RAM OOM (`exit 137`):** Use `docker-compose.lite.yml` on 16–32 GB RAM machines, or ensure host Python has `onnxruntime` installed when invoking `scripts/studio.py` directly on Windows.
- **Interactive GPU Conflicts (`409 Conflict`):** Live Workbench AI inpaint/upscale previews return `409` while a batch queue job holds the GPU so cached diffusion weights aren't evicted mid-batch.
- **Freeing VRAM for Game Testing:** Run `Stop-Studio.cmd` / `./stop-studio.sh` (`docker compose down`), or unload audio models via the Audio Studio toolbar.

---

## ⭐ Star History

If you find Game Asset Studio useful, please consider giving it a star!

[![GitHub Star History](https://raw.githubusercontent.com/JaySpiffy/GameAssetStudio/star-history/docs/star-history.svg)](https://github.com/JaySpiffy/GameAssetStudio/blob/star-history/docs/star-history.svg)

*Updated daily by [GitHub Actions](https://github.com/JaySpiffy/GameAssetStudio/actions/workflows/star-history.yml) using GitHub's aggregate star history API. Current stars are shown above the chart; the historical curve counts current stars by date.*
