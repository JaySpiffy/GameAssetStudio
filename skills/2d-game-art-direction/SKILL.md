---
name: 2d-game-art-direction
description: >-
  2D game visual craft, painted-HD and pixel-art cohesion, 1x gameplay-scale target locking,
  family consistency, grounding/shadows, organic level composition, and anti-AI-slop critique rules.
  Use alongside game-asset-studio whenever building or converting a 2D game so finished screenshots
  and animations look art-directed rather than AI-generated.
---

# 2D Game Art Direction & Anti-AI-Slop Rules

For Studio-backed work, first check the connected release and capabilities using
[the shared Studio workflow](../game-asset-studio/SKILL.md). In slim MCP, discover
a tool before assuming it is unavailable. These 2D craft rules apply across
editions; tool availability follows the connected installation.

Every generated sprite, tile, portrait, prop, UI frame, and screenshot must satisfy these **7 visual craft laws**. Passing technical checks (`validate_export_pack` / `QA 100`) never excuses an AI-looking game.

> **Default to Painted HD (Track B) unless retro pixel art is a deliberate creative choice:**
> - **Track B — Painted HD 2D / 2.5D (Recommended Default):** `1280×720` or `1920×1080` canvas; `768×768` 20-step `pbr20` masters (`noLightning=true`, `pixel_art_grid = 0`); `cell_size = 512` sprite sheets; Linear texture filtering.
> - **Track A — Deliberate Pixel Art:** `320×180`, `480×270`, or `640×360` integer canvas; Nearest filtering; generate clean isolated masters (`pixel_art_grid = 0`) before consistent grid/palette quantization so small items never collapse into 3-plane isometric mini-dioramas.

---

## Law 0 — Lock One Visual Target at `1×` Gameplay Scale & Build Families

1. **Benchmark before prompting:** Inspect real shipped games in the exact genre and camera view first. Describe concrete visual properties (camera pitch, line weight, material brushwork, value contrast, shadow hue) — never substitute a living artist's name for art direction.
2. **Approve one hero visual target in context:** Generate `2–4` candidate seeds for your lead character and one ground/prop pair, composite them over an actual gameplay background, and judge readability at **`1×` in-game viewport size** before producing the rest of the roster.
3. **Produce related assets as reference-locked families:** Pin approved visual anchors (`pin_project_style_reference`) and reuse `ref_job_id` / `ref_file` + shared Style Bible rules across cast variants, outfits, portraits, and prop sets. Unlinked one-off prompts drift in head ratio, outline weight, and lighting.

---

## Law 1 — Medium Cohesion (Zero "Mixels" or Style Clashes)

Mixing chunky pixel cutouts with smooth HD paintings, vector web fonts, or inconsistent outline weights is the #1 giveaway of an AI-made game.

- **Track B (Painted HD — Default):**
  - Keep **`pixel_art_grid = 0`** across characters, portraits, props, tiles, backdrops, VFX (`pixel_crisp = false`), and normal/emissive maps; use `cell_size = 512` on animations.
  - Maintain consistent brush density, unified upper-left lighting direction, clean BiRefNet alpha edges (hover-check against both dark and light grounds), and smooth high-DPI game fonts.
- **Track A (Pixel Art — Opt-In):**
  - Lock **one** native game viewport (`320×180` or `480×270`, Nearest filtering) so every sprite pixel equals one screen texel (`zero mixels`).
  - Match backdrop texel density, `pixel_crisp = true` UI/VFX, and crisp bitmap/pixel fonts (`Silkscreen`).

---

## Law 2 — Consistent Camera Pitch, Anatomy, Wardrobe & Likeness

- **Camera lock discipline:** Never mix front-elevation side-view props, `40–55°` top-down RPG furniture (`0°` front-on yaw, two visible planes only — flat top + horizontal front face), `45°` isometric diamond props, and `90°` straight-down overhead units (crown + shoulders only, face/legs occluded) inside the same scene. Reject diagonal furniture drift immediately.
- **Cross-pose proportion & equipment lock:** Fit animation frames by canonical head-to-heel scale and sole baseline (`sole_y`) — never shrink a crouching or jumping character into a smaller person, and reject frames where satchels, scarves, capes, blades, or extra limbs appear/vanish across poses or directions.
- **Dialogue portrait fidelity:** Generate dialogue busts from an approved character anchor (`character_portrait` with `ref_job_id` / `ref_file` framed to head-and-shoulders) so face, skin tone, headwear, and collar match the in-world sprite across all expression states.
- **Avoid negative-word prompt traps:** Never write `"NO tail"`, `"no face"`, or `"no glasses"` in positive prompts (encoders attend to the noun and paint it anyway); put exclusions strictly in negative prompts / `negative_guardrails`.

---

## Law 3 — Mandatory Grounding & Depth (Zero Floating Stickers)

Sprites dropped onto terrain without contact cues look like stickers pasted on wallpaper.

- **Zero-gap sole alignment (`0 px` boot gap):** Verify every character's painted sole rests cleanly on collision floors and retargeted `sole_y` baselines across idle, walk, attack, and landing frames.
- **Contact shadows under every grounded entity:**
  - *Track B (Painted HD):* Soft ambient-occlusion ellipse hugging foot/base contact (`z_index = -1`), shrinking smoothly during jumps and suppressing on knockdowns.
  - *Track A (Pixel):* Stepped dark-indigo pixel ellipse (`alpha ~0.35`) under feet and prop bases.
- **Strict Y-sorting (`y_sort_enabled = true` / `Isometric Z As Y`) + bottom-center pivot:** Anchor characters and freestanding props at their true floor contact line.
- **Clean 2D lighting masks:** When adding normal + emissive maps, brush-clean or color-key emissive masks in Workbench so glow stays strictly inside physical light sources (`0` stray emissive pixels leaking onto wood, stone, or clothing).

---

## Law 4 — Organic Level Composition (Anti-Waffle / Anti-Polka-Dot)

AI-built maps fail most visibly on terrain repetition: repeating square "waffle" grids, evenly spaced polka-dot bushes, and copy-pasted border trees.

- **Inspect tiles in a `4×4` repeat grid:** If `tile_primary` or `tile_secondary` reveals a visible square seam, waffle grid, or repeating bright spot, reject and call `reroll_world_component` immediately.
- **Organic clustering & path breakup:** Use 47-tile autotile transitions and cluster foliage/rocks into natural asymmetric groups with varied scale/tint and subtle ground decals (pebbles, clover, fallen leaves, canopy shadows) rather than uniform grids.

---

## Law 5 — Authentic Game UI (Anti-SaaS Dashboard)

Dark-navy CSS cards with `1 px` gold borders and plain web sans-serif text scream "AI-generated SaaS dashboard."

- **Track B (Painted HD Game UI):** Hand-painted bevelled wood, brass, parchment, stone, or sleek tactical frames (`generate_ui_kit` with verified 9-slice margins so corners never stretch), tactile 5-state buttons, high-contrast readable typography with subtle drop shadow/outline, and clear icon silhouettes readable at `32–64 px`.
- **Track A (Retro Pixel UI):** Chunky `2–3 px` pixel-bevelled frames (`slot_normal` for compact buttons), stepped HP/stamina bars, bitmap numerals, and crisp selection cursors.
- **HUD breathing room:** Keep generous inner text padding (`zero` text grazing 9-slice frame borders) and preserve `80–85%+` unobstructed gameplay view during active play.

---

## Law 6 — Brutal Visual Critique & Motion Gate Before Passing

Inspect every contact sheet, animation loop, and live engine screenshot via `read_file` and **FAIL / REROLL immediately** if you spot:
1. **Camera drift** (isometric 3-face counter in a front-on RPG room, or visible face/chest in a `90°` overhead unit).
2. **Extra limbs, head turns toward camera during side/rear walks, or wardrobe/weapon morphing** across poses (use `regenerate_direction` or single-cell `animate_sprite(operation="reroll")`).
3. **Mixels, stretched 9-slice UI corners, or full-body figures squeezed into headshot portrait boxes.**
4. **Floating boots, missing contact shadows, waffle-grid terrain, or stray emissive glow leaks.**

Iterate targeted seeds and cell repairs until the asset genuinely passes visual art direction — or, in strict evaluation audits after exhausting the full iteration budget, leave an honest labelled placeholder and document the defect.
