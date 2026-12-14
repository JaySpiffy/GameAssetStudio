---
name: godot4-2d-polish-and-shaders
description: >-
  Godot 4.3+ / 4.6 2D visual polish, HD-painted and pixel-perfect display setup, TileMapLayer
  autotiling, Y-sorting, AnimationTree/SpriteFrames state discipline, CanvasItem .gdshader effects
  (2D normal/emissive lighting, hit-flash, foliage wind sway, contact shadows), and combat game feel.
  Use when implementing or retargeting any 2D game scene, tilemap, animation, shader, or HUD in Godot 4.
---

# Godot 4 2D Visual Polish, Animation Discipline & Shaders

For Studio-backed work, first check the connected release and capabilities using
[the shared Studio workflow](../game-asset-studio/SKILL.md). In slim MCP, discover
a tool before assuming it is unavailable. Full copy-ready `.gdshader` and `GameFeel.gd` recipes live in [shaders_and_juice.md](./references/shaders_and_juice.md).

---

## 1. Choose the Right `project.godot` Display Setup

### Option 1A — HD Painted 2D / 2.5D Setup (Recommended Default)
Use full HD canvas scaling and Linear filtering (`ProjectSettings default_texture_filter = 1`) so `768 px` painted masters and `512 px` sprite cells render cleanly without stair-stepping:

```ini
[display]
window/size/viewport_width = 1280
window/size/viewport_height = 720
window/stretch/mode = "canvas_items"
window/stretch/aspect = "keep"

[rendering]
renderer/rendering_method = "gl_compatibility"
textures/canvas_textures/default_texture_filter = 1 ; ProjectSettings: Linear for smooth HD paintings
```
*(Note: `ProjectSettings` filter indices `0 = Nearest, 1 = Linear` differ from `CanvasItem.TextureFilter` node enums `1 = Nearest, 2 = Linear`!)*

### Option 1B — Pixel-Perfect Setup (Intentional Retro Pixel Art Only)
Lock to ONE integer-divisible base viewport (`320×180`, `480×270`, or `640×360` with `Silkscreen` font and Nearest filtering):

```ini
[display]
window/size/viewport_width = 480
window/size/viewport_height = 270
window/size/window_width_override = 1280
window/size/window_height_override = 720
window/stretch/mode = "viewport"
window/stretch/aspect = "keep"
window/stretch/scale_mode = "integer" ; or "fractional"

[rendering]
textures/canvas_textures/default_texture_filter = 0 ; ProjectSettings: Nearest Neighbor globally
2d/snap/snap_2d_transforms_to_pixel = true
2d/snap/snap_2d_vertices_to_pixel = true
```

- Set `Camera2D.process_callback = Camera2D.CAMERA2D_PROCESS_PHYSICS` and clamp camera limits/zoom so jumping characters never clip into top HUD bars.

---

## 2. Multi-Layer `TileMapLayer` & Y-Sort Scene Tree (Godot 4.3+ / 4.6)

Never use deprecated Godot 3/4.0 `TileMap` APIs (`set_cellv`, single monolithic `TileMap`). Stack dedicated `TileMapLayer` nodes separated by depth:

```text
GameScene (Node2D)
├── GroundLayer (TileMapLayer)          # Seamless base grass / stone / water (z_index = -3)
├── PathAutotileLayer (TileMapLayer)    # 47-tile terrain from world_tileset.tres (z_index = -2)
├── DecorScatterLayer (TileMapLayer)    # Wildflowers, pebbles, decals, canopy shadows (z_index = -1)
├── YSortEntities (Node2D, y_sort_enabled = true)
│   ├── Player (CharacterBody2D, bottom-center pivot + ContactShadow + sprite)
│   ├── NPCs / Enemies...
│   ├── Props / Furniture / Lanterns    # Bottom-center anchor + PointLight2D (masked cleanly)
├── AtmosphereCanvas (CanvasModulate)
└── HUDLayer (CanvasLayer)              # NinePatchRect / StyleBoxTexture with verified margins
```

---

## 3. Animation Ownership, Non-Looping One-Shots & Headless Verification

Two classic Godot 4 bugs freeze gameplay or cause flicker when wiring exported sheets or retargeted atlases:

1. **Pick ONE owner per animated property:**
   - Either `AnimatedSprite2D` (`SpriteFrames` exported by Studio), **or** `AnimationPlayer` driven by an active `AnimationTree` (`AnimationNodeStateMachinePlayback.travel(&"walk")`). Never drive the same `frame` property simultaneously from `_process()` code and an active `AnimationTree`. Reserve `create_tween()` for transient code-driven pops (hit-flash, squash-and-stretch, UI slide-ins).
2. **Force `loop = false` on all one-shot actions (`attack`, `hurt`, `jump`, `death`/`ko`):**
   - If an `attack` or `hurt` clip loops (`SpriteFrames.get_animation_loop("attack") == true` or `Animation.LOOP_LINEAR`), `await anim.animation_finished` **never fires** and state machines lock the player forever. Only cyclic states (`idle`, `walk`, `run`, `hover`, `swim`, ambient torches) should loop, and every keyframe index on `AnimationPlayer` tracks must stay `< total_frames` so loop boundaries never pop blank/stale frames.
3. **Run a headless animation & resource audit before visual capture:**
   - Always run `--headless --import` first, then run a headless verification script asserting:
     - Every clip name referenced in gameplay scripts exists and has `frame_count > 0`;
     - One-shot combat/hurt/death clips have `loop == false` and cyclic clips have `loop == true`;
     - `CanvasTexture` normal/emissive bindings (`diffuse_texture`, `normal_texture`) load non-null dimensions matching the diffuse sheet;
     - `0 px` grounded sole gap between character `Sprite2D`/`AnimatedSprite2D` bottom alpha row and `CollisionShape2D` floor contact.

---

## 4. Essential `.gdshader`, 2D PBR Lighting & Game-Feel Checklist

1. **Contact Shadows (`contact_shadow.gdshader` or soft dark ellipse `Sprite2D`):** Placed under every grounded unit, monster, tree, and prop (`z_index = -1`) so nothing floats.
2. **2D Normal & Brush-Cleaned Emissive Lighting (`CanvasTexture` + `PointLight2D`):**
   - Bind Studio's exported diffuse + OpenGL `+Y` `*_normal.png` via `CanvasTexture`, add a warm `PointLight2D` (`shadow_enabled = true` where appropriate), and overlay or shader-add the brush-cleaned `*_emissive.png` so lanterns/crystals glow cleanly without lighting surrounding wood or ground.
   - Mask arena/prop `PointLight2D` nodes (`range_item_cull_mask`) so local lights don't wash out distant painted backdrops or HUD layers.
3. **Hit Flash, Foliage Wind Sway & Ambient Particles:**
   - `0.08s` white `hit_flash.gdshader` pulse on damage; `UV.y`-pinned `foliage_sway.gdshader` on grass/trees; subtle `GPUParticles2D` dust puffs, embers, or drifting motes.
4. **Combat Hitstop, Trauma Camera Shake & Squash-Stretch (`GameFeel.gd`):**
   - `0.05–0.09s` hitstop on crisp strike contact frames (wired via Studio's `export_animation_timeline_pack` `animation_events.json` + `animation_audio_sync.gd`), decaying trauma-squared `Camera2D.offset` shake, and subtle `1.16×0.86` landing/lunge squash-stretch tweens.

> **Critical `gl_compatibility` Shader Gotchas (Godot 4.6):**
> - Do **not** assign a trimmed `AtlasTexture` directly to `CanvasTexture.diffuse_texture` alongside a custom `canvas_item` `.gdshader` (`UV 0..1` samples the full packed atlas and bleeds neighbouring frames) — either use untrimmed uniform grid sheets or unpack frames with `unpack_atlas_frame` into standalone `ImageTexture` resources.
> - Inside `light()` in Godot 4.6 `canvas_item` shaders, read `SPECULAR_SHININESS` directly (not `SPECULAR_SHININESS_TEXTURE`).
> - Capture `--rendering-driver opengl3` gameplay screenshots while GPU inference is idle, and check console logs for zero `SCRIPT ERROR`, shader compile errors, or missing `ext_resource` UIDs.

## Existing combat scenes

For projects using GodotCombatKit, keep the host's combat state machine and collision nodes. Bind sprite changes and timeline cues to the existing action names. Step through each contact frame in the editor to check that sprite offsets and gameplay events still line up.
