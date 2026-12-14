# Spiffy Asset Studio MCP Server

Zero-dependency standard **Model Context Protocol (MCP)** stdio server bridging coding agents (Google Antigravity, OpenAI Codex, Claude Code, Cursor) to the local Spiffy Asset Studio (formerly Game Asset Studio) backend (`http://127.0.0.1:8190`).

## Community 1.3.2 profiles

Full mode remains the default with 127 tools. Slim saves context but adds a discovery step for less common tools. Use `python studio_mcp/server.py --profile slim`
or `GAME_ASSET_STUDIO_MCP_PROFILE=slim` for 22 initially advertised tools.
The explicit CLI option takes precedence. No client configuration is migrated automatically.

Slim includes `discover_studio_tools(query, category)` and
`call_studio_tool(tool_name, arguments)`. Unfiltered discovery returns category
counts; filters return at most 20 complete schemas. Search an exact tool name
if truncated. Dispatch preserves native image content and structured errors.
All installed tools remain accessible; dispatch can modify/delete assets.

Status history is now opt-in: `include_history=false`, `history_limit=10`
(0–50), `queue_limit=25` (1–100). Active and requested jobs are retained beyond
the pending limit; omitted counts explain truncation. Request a specific
`job_id` for complete asset details or `include_history=true` for recent history.
Older servers do not accept these new arguments: inspect the schema first.

`run_readiness_diagnostics` invokes Setup check. It creates and removes temporary
storage probes, but does not generate, download models or restart services.
See [setup and recovery](../skills/game-asset-studio/references/setup_and_recovery.md)
for opt-in enforcement and explicit model integrity controls.

Audio generation now fails on missing/substituted neural output by default.
Set `allow_procedural_fallback=true` only when a reported substitute is acceptable,
or choose a procedural engine explicitly. This applies to SFX, voice, dialogue and music.

## Prerequisites

On Windows, start Docker Desktop, extract the ZIP and run **Setup Spiffy Asset Studio.cmd**.
Use **Start-Studio.cmd** and **Stop-Studio.cmd** in that folder after setup.
Lite omits the Studio audio service. See the [setup instructions](../README.md#quickstart)
for other systems and memory advice.

In slim mode, try `discover_studio_tools` with `{"query":"list_profiles"}`.
Read the returned schema, then use `call_studio_tool` with
`{"tool_name":"list_profiles","arguments":{}}`. This read-only example lists asset
profiles. Check permissions before dispatching tools that change files.

Use Wan by default. Only the user may confirm MiniMax H3 terms in the Studio
dashboard. Never automate acceptance, even after a job returns a permission error.

## Client Setup

### Option A — Host Python (Recommended)
Uses Python standard library only (`3.10+`, zero extra packages needed):

**Antigravity / Claude Code / Cursor (`mcpServers` JSON):**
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

**OpenAI Codex (`~/.codex/config.toml`):**
```toml
[mcp_servers.game-asset-studio]
command = "python"
args = ["/path/to/GameAssetStudio/studio_mcp/server.py"]

[mcp_servers.game-asset-studio.env]
GAME_ASSET_STUDIO_URL = "http://127.0.0.1:8190"
```

### Option B — Inside Docker

Wizard installations name the UI container `<project>-ui`. Locate your installation first.

```powershell
docker ps --filter "label=com.docker.compose.service=studio-ui" --format "{{.Names}}  {{.Ports}}"
```

Match the port to your dashboard. Replace `game-asset-studio-ui` in the example
with that container name. For slim mode append `"--profile", "slim"` after the script path.
```json
{
  "mcpServers": {
    "game-asset-studio": {
      "command": "docker",
      "args": ["exec", "-i", "game-asset-studio-ui", "python3", "/workspace/studio_mcp/server.py"]
    }
  }
}
```

## Exposed Tools (127; full mode)

### Core Generation, Profiles, Queue, Reviews & Exports (19)
| Tool | Purpose |
| --- | --- |
| `run_readiness_diagnostics` | Setup check for connection, shared storage, model presence and runtime freshness; temporary probes only |
| `get_studio_status` | GPU/VRAM telemetry, ComfyUI readiness, active job, FIFO queue state, recent packs |
| `list_profiles` | List built-in and custom style profiles |
| `get_profile` | Read full profile JSON (`stylePrefix`, `negativePrompt`, geometry, cutout) |
| `save_profile` | Create or update a custom style profile JSON (`width`, `height`, `cutout`, `pixel_art_grid`, `pixel_colors`, `anchor`) |
| `generate_stills` | Enqueue stills batch (`prompts`, `profile`, `tier`, `width`, `height`, `steps`, `cfg`, `quant`, `pixel_colors`, `subject_type`, or `ref_job_id`+`ref_file` reference edits) |
| `import_image_asset` | Import a local PNG/JPG/WEBP/BMP or base64 image into a Studio job (with optional crop, BiRefNet cutout, conservative alpha cleanup, and pixel grid) |
| `import_sprite_sheet_animation` | Slice, clean (`preserve_authored_alpha`/`auto`/`birefnet`), constant-scale register, and QA-check single/multi-sheet (`sheets`) or ordered pre-sliced (`frame_paths`/`frames_b64`) animation inputs into a native `job_animation` in 1 call |
| `render_animation_review` | Render labeled contact sheet, 2x face-detail strip (`face_focus`, `facing`), and normal + quarter-speed MP4 (or layered summon composites) for a `job_animation` |
| `upscale_animation_frames` | Uniformly upscale all frames of a `job_animation` (`crisp_lanczos`, `pixel_epx`, `pixel_nearest`, `ai_detail`, `esrgan`) with non-destructive backups |
| `list_jobs` | List recent jobs and exported ZIP packs |
| `get_job_status` | Poll active/queued status or fetch full assets, edge-clip flags, and review states |
| `wait_for_job` | Wait internally until `job_id` completes (or `timeout_s` expires) and return final assets & paths in one turn |
| `get_job_contact_sheet` | Render and return a labeled thumbnail contact sheet PNG + native MCP image block for rapid visual inspection |
| `set_review_status` | Persist `approved`, `rejected`, or `pending` status to `review.json` |
| `recommend_asset_review` | Record advisory agent review recommendation separately from cookie-verified human approvals |
| `reroll_or_promote` | Rerun selected stills with shifted seed (`reroll`) or upgrade winner seed (`promote_pbr`) |
| `export_pack` | Package ready or `approved_only` sprites/sheets + Godot 4 / Unity / Aseprite + `.zip` |
| `manage_queue` | Inspect (optionally filtered by `project_id`), pause, resume, project/job-scoped cancel active job, or remove queued jobs from FIFO queue |

### Quality Assurance & Export Validation (3)
| Tool | Purpose |
| --- | --- |
| `run_asset_qa` | Run deterministic RGBA sprite & animation QA (`qa_report.json`) with palette drift, loop seam & foot-slide checks |
| `run_deep_asset_qa` | Deep pixel readability, collage/split-screen detection, and silhouette integrity checks |
| `validate_export_pack` | Validate exported Godot 4 / Unity 2D / LDtk / Tiled / Generic packs on disk |

### Projects, Style Bible, Snapshots & LoRA Datasets (17)
| Tool | Purpose |
| --- | --- |
| `create_project` | Create a persistent multi-asset project workspace |
| `list_projects` | List project workspaces |
| `get_project` | Inspect project metadata, linked kits/jobs, and Style Bible |
| `update_project` | Update project metadata, palette, perspective, or target engine |
| `link_job_to_project` | Attach or detach batch jobs on a project |
| `list_project_assets` | List all linked stills, animations, and kits inside a project |
| `get_project_style_guide` | Read project Style Bible rules |
| `update_project_style_guide` | Configure shading, ink style, lighting, palette lock, `subject_rules`, and negative guardrails |
| `upload_project_style_reference` | Upload or pin a PNG style reference to a project |
| `pin_project_style_reference` | Pin or unpin an existing Studio `job_id`+`filename`, character identity, or kit asset as a Style Bible reference |
| `run_project_consistency_qa` | Audit palette/outline/scale consistency across all linked project assets |
| `list_available_loras` | List installed style LoRA checkpoints |
| `export_project_lora_dataset` | Export captioned training datasets from approved project assets |
| `create_project_snapshot` | Create a SHA-256 verified full-project ZIP backup |
| `list_project_snapshots` | List saved snapshots for a project |
| `restore_project_snapshot` | Restore a project workspace from a saved snapshot |
| `delete_project_snapshot` | Delete a saved project snapshot |

### Keyframe sprites and local repairs

Choose Keyframe Sprite Mode in Animation Studio or Directional Character for a short, discrete clip. Use a transparent full-body anchor. Set the body to humanoid, quadruped or multi-legged walker. Inspect every pose for direction, limb count, silhouette and ground contact. Neither engine guarantees a usable take.

- For `animate_sprite`, use `animation_mode="keyframe_sprites"`, `key_action="tap"`, `target_frames=4`, `cell_size=512` and the source job and file. Four poses share one 2×2 Qwen edit. Five or six use consecutive edits with the anchor and preceding pose. This requires Qwen Image Edit 2511, its depth control patch and BiRefNet.
- Choose `idle`, `walk`, `run`, `jump`, `land`, `crouch`, `dash`, `punch`, `kick`, `slash`, `thrust`, `cast`, `block`, `interact` or `death`. Older requests still accept `walk_cycle`, `attack`, `strike`, `ko`, `tap`, `ram` and `hurt`. Death holds its last frame.
- Use `quality_tier="high20"` and set `facing="e"` or `"w"` to match a lateral anchor. Stationary moves register the rear boot to frame zero where the cell allows. Check the placement flags, helmet clearance and facing before approving.
- To specify custom poses, pass `pose_beats=["ready","lean forward","turn handle","release","recover"]` with `key_action="interact"`. Each of the 4–6 strings describes one pose. Omit `target_frames` or match the list length. The Hub and Animation Studio accept one line per pose.
- Hub video spans use the displayed frame numbers, starting at 1. MCP and API requests count from 0. Both ends are included. Use `prompt` to describe a correction and leave a good frame on either side of a video repair.
- For directional generation set `anim_mode="keyframe_sprites"` and request four or six frames. For fluid video with a returning pose use `motion_control="fun_control"`. A distinct end image needs endpoint conditioning instead.
- To change one key pose, use `animate_sprite` with `operation="reroll"`, `source_job_id`, `source_file="clip_sheet.png"`, the same `project_id`, `start_frame=1` and a new seed. This edits the second cell in a new job. Keep the original anchor available.
- For a video span, inspect the two neighbours first. Use `operation="span"`, `start_frame=2`, `end_frame=4` to replace cells 2 through 4 between 1 and 5. MCP indices start at zero. UI labels start at one. Only loops can wrap to the opposite neighbour. Source files stay intact. Review the new take before export.

## Animation quality presets

In Animation Studio or Directional Character, select Wan 2.2 and click a preset. The buttons fill the settings without starting a render. You can still edit individual values. High Detail 2D uses more time and VRAM.

| Preset | Use | `quality_tier` | Render | `cell_size` | `target_frames` | `pixel_art_grid` |
| --- | --- | --- | --- | ---: | ---: | ---: |
| Fast Preview | Quick motion tests | `fast480` | 480 px, 4 steps | 256 | 8 | 0 |
| High Detail 2D | Hand-painted or HD-2D sprites | `high20` | 640 px, 20 steps | 512 | 12 | 0 |
| Retro Pixel (64px) | Chunky 64px retro pixel-art | `fast480` | 480 px, 4 steps | 256 | 8 | 64 |

For `animate_sprite` and `batch_animate_sprites`, pass the four fields in the table. The separate `preset` field still selects the action. Existing `lightning4` and `pixel_high` calls retain their 512 px resolution.

For `generate_directional_character` and `batch_directional_characters`, use `anim_mode="gpu_wan"` and replace `pixel_art_grid` with `pixel_crisp=false` for Fast Preview or High Detail 2D, or `true` for Retro Pixel. The turnaround `tier` stays separate. Omit `quality_tier` and `target_frames` to retain the previous directional behaviour.

### Characters, Sprite Animations & 4/8-Dir Studio (15)
| Tool | Purpose |
| --- | --- |
| `animate_sprite` | Enqueue Wan 2.2 14B sprite animation (`4-48` frames, move-aware defaults, optional `keyframes` multi-keyframe FLF2V chains; `lightning4`, `pixel_high`, or `high20`) |
| `batch_animate_sprites` | Batch-enqueue multiple animations (with per-item `target_frames` `4-48`, `fps`, and `keyframes` chains) into one two-phase High -> Low Wan 2.2 GPU job |
| `generate_character_kit` | Enqueue Qwen-Image-Edit-2511 reference-locked multi-pose kit (`use_project_style`, `auto_pose_guide`, `subject_type`) |
| `save_character_identity` | Save a color/anatomy-locked reusable character identity |
| `list_character_identities` | List saved character identities |
| `get_character_identity` | Fetch identity metadata & hero reference |
| `export_character_pack` | Export combined multi-action character sheets & engine scenes |
| `generate_directional_character` | Synthesize 2/4/8-dir turnarounds + `gpu_wan` or procedural clips |
| `batch_directional_characters` | Batch-enqueue multiple directional kits with coalesced Stage A -> Stage B execution |
| `list_directional_characters` | List directional character kits |
| `get_directional_character` | Inspect directional kit turnaround, clips, and QA summary |
| `regenerate_direction` | Regenerate a single broken facing wedge on an existing directional kit |
| `review_directional_character` | Set human/agent review status on a directional kit |
| `export_directional_character` | Export directional kit for Godot 4, Unity 2D, or Generic ZIP |
| `clone_directional_character` | Instantly clone a directional kit with OKLab hue/palette shift while preserving dark outlines |

### Modular Layered Rigs (5)
| Tool | Purpose |
| --- | --- |
| `list_animation_rigs` | List built-in and custom hierarchical 2D rigs (`humanoid_standard`, `quadruped_standard`, `flying_standard`) |
| `create_modular_character` | Create a layered modular character (accepts optional source hero sprite or starter parts) |
| `equip_modular_character` | Swap equipment slot variants, visibility, tints, or loadouts |
| `render_modular_character_animations` | Render FK + transition animation clips & contact sheets |
| `export_modular_character` | Export swappable rig scene/animations to Godot 4, Unity 2D, or Generic ZIP |

### World Kits & VFX Flipbooks (14)
| Tool | Purpose |
| --- | --- |
| `suggest_world_kit` | Synthesize genre-neutral terrain, backdrop, and prop specs from a prompt |
| `generate_world_kit` | Generate flat orthographic seamless tiles, 47-tile blob/iso atlases, backdrops, and props |
| `list_world_kits` | List world kits |
| `get_world_kit` | Inspect world kit tiles, seam metrics, and components |
| `reroll_world_component` | Reroll a single tile, backdrop, or prop inside an existing World Kit |
| `review_world_kit` | Approve or reject individual world kit components |
| `export_world_kit` | Export world tileset/atlas/scenes to Godot 4, Unity 2D, LDtk, Tiled, or Generic ZIP |
| `suggest_vfx_kit` | Synthesize VFX flipbook parameters from a description |
| `generate_vfx_kit` | Generate Wan 2.2 or procedural `burst`/`slash`/`aura`/`projectile` flipbooks |
| `batch_generate_vfx_kits` | Micro-batch multiple VFX flipbook hero stills together in one Qwen pass |
| `list_vfx_kits` | List VFX kits |
| `get_vfx_kit` | Inspect VFX frames & sheet metadata |
| `review_vfx_kit` | Approve or reject VFX flipbooks |
| `export_vfx_kit` | Export VFX pack to Godot 4, Unity 2D, or Generic ZIP |

### UI Kits & Visual HUD Layouts (15)
| Tool | Purpose |
| --- | --- |
| `suggest_ui_style` | Generate UI design system tokens & preset suggestions |
| `generate_ui_kit` | Synthesize 9-slice panels, 5-state buttons, slots, and UI icons |
| `list_ui_kits` | List UI kits |
| `get_ui_kit` | Inspect UI kit components & palette |
| `revise_ui_kit` | Refine or regenerate selected UI kit components |
| `review_ui_kit_component` | Approve or reject UI kit components |
| `export_ui_kit` | Export UI kit theme/9-slice pack for Godot 4, Unity 2D, or Generic ZIP |
| `save_ui_preset` | Save a reusable custom UI preset |
| `delete_ui_preset` | Delete a custom UI preset |
| `list_ui_layouts` | List saved HUD/menu layouts |
| `create_ui_layout` | Create a responsive anchor-based UI layout |
| `get_ui_layout` | Inspect UI layout widgets & canvas dimensions |
| `update_ui_layout` | Update layout elements, anchors, or UI kit bindings |
| `delete_ui_layout` | Delete a saved UI layout |
| `export_ui_layout` | Export HUD layout scenes/scripts to Godot 4, Unity 2D, or Generic ZIP |

### Refine Workbench, Pixel Editor & 2D Lighting Materials (19)
| Tool | Purpose |
| --- | --- |
| `inspect_asset_workbench` | Inspect alpha, framing, color, and dimensions for any job/kit target |
| `refine_asset` | Apply deterministic matte cleanup, color tweaks, outline, or centering |
| `revert_asset_refinement` | Revert refinement adjustments on an asset |
| `ai_inpaint_preview` | Stage an AI mask inpaint preview (guarded by GPU contention lock) |
| `apply_ai_inpaint` | Commit a staged AI inpaint/outpaint/upscale edit with SHA-256 stale guard |
| `discard_ai_inpaint` | Discard a staged preview |
| `list_asset_versions` | List non-destructive version history snapshots (`max 20`) |
| `undo_asset_edit` | Undo to previous asset version (resetting approval state) |
| `redo_asset_edit` | Redo forward in asset version history |
| `restore_asset_version` | Restore any named snapshot version |
| `extract_asset_palette` | Extract dominant colors from an asset |
| `apply_pixel_art_edit` | Apply pixel strokes, symmetry, dithering, curves, or pixel outlines |
| `ai_outpaint_preview` | Stage an inner-exact AI canvas outpaint preview |
| `ai_upscale_preview` | Stage an `EPX` (`2x`/`4x`) or AI detail upscale preview |
| `list_upscale_capabilities` | Inspect supported upscale modes |
| `generate_material_maps` | Generate OpenGL `+Y` normal, roughness, and emissive maps |
| `get_material_maps` | Read existing 2D material map paths for an asset |
| `preview_material_lighting` | Render a live multi-point-light 2D preview frame |
| `export_material_bundle` | Export albedo + normal/roughness/emissive shaders/materials to Godot 4, Unity URP, or Generic ZIP |

### Interactive 2D Scenes (5)
| Tool | Purpose |
| --- | --- |
| `list_scenes` | List assembled 2D scenes |
| `create_scene` | Assemble a playable/previewable scene combining world tiles, props, entities, collisions, stage audio BGM, player spawn, HUD & VFX |
| `get_scene` | Inspect scene layout, props, entities, collisions, player config, audio, and bindings |
| `update_scene` | Patch scene tile grid, map size, spawn/physics, props, entities, painted collisions, or stage audio BGM |
| `export_scene_pack` | Export combined scene package to Godot 4 (with painted collisions & BGM nodes), Unity 2D, LDtk, Tiled, or Generic ZIP |

### Self-Contained Audio Studio & Animation Timeline (15)
| Tool | Purpose |
| --- | --- |
| `generate_sfx` | Generate 1–5 takes of a game SFX (`stable_audio_open_small`, `tangoflux`, or `procedural_synth`) with DSP mastering & Audio QA |
| `batch_generate_sfx` | Queue a multi-cue SFX batch pack with ComfyUI GPU mutual exclusion |
| `list_audio_kits` | List Audio Studio kits stored on disk |
| `get_audio_kit` | Fetch takes, Audio QA metrics, and `license_tier` for an audio kit |
| `review_audio_kit` | Approve or reject an individual audio take |
| `export_audio_pack` | Export an Audio Kit to Godot 4 (`.ogg`/`.wav` + `.import` + `audio_manifest.json` + ZIP, gated on commercial license) or generic ZIP |
| `save_voice_identity` | Create or update a persistent character Voice Identity (Qwen3-TTS / Chatterbox) |
| `lock_voice_anchor` | Lock a generated Voice Identity audio take as `reference.wav` for voice cloning consistency |
| `list_voice_identities` | List saved character Voice Identities |
| `generate_voice_line` | Synthesize emotional dialogue (`-16 LUFS`, emotion presets, exaggeration, `[laugh]`/`[gasp]` tags) |
| `batch_generate_dialogue` | Batch-generate a multi-line character dialogue script in one FIFO audio job |
| `generate_music_track` | Synthesize seamless-looping game BGM with ACE-Step 1.5 (`-14 LUFS`, BPM/key, crossfade loop QA) |
| `get_animation_timeline` | Read frame timing, audio cues, and hitbox/hurtbox rectangles for an animation/VFX/clip |
| `set_animation_timeline` | Save frame-accurate SFX/VO audio cues, hitstop `frame_durations`, and hitbox/hurtbox boxes |
| `export_animation_timeline_pack` | Export `animation_events.json`, Godot 4 `animation_audio_sync.gd`, and audio `.import` bundle |

## Safety Limits & Multi-Agent Sharing
- Requests remain strictly local (`127.0.0.1:8190` by default) with `Origin` / `Sec-Fetch-Site` CSRF enforcement on browser mutations and a `32 MiB` request body limit.
- **Sharing one Studio across multiple AI agents:** Always pass a distinct `project_id` per workspace; Studio tags queue items by `project_id`, isolates per-project batch coalescing, reports `queue_position` / `jobs_ahead` / `active_job_project_id` in `/api/queue` and `wait_for_job`, guards `manage_queue(action="cancel_active"|"remove_queued", job_id=..., project_id=...)` with `409 Conflict` if another project owns the job, and lets interactive GPU previews (`ai_inpaint_preview`, `ai_outpaint_preview`, AI `ai_upscale_preview`) pass `wait_for_gpu_s` (`0..120`, default `0`) to wait cleanly before returning `409 Conflict`.
- Batches above `24` items (`STUDIO_MAX_BATCH_ITEMS_AUTO`) require `confirm_large_batch=true`; hard ceiling is `200` items.
- Exports write only to `output/packs/<pack_id>` without touching external game repositories directly.
