---
name: unity6-2d-urp-polish
description: >-
  Unity 6 (6000.x LTS) URP 2D import, package gating, Sprite-Lit normal/emissive secondary textures,
  Isometric and Rectangular Tilemap CompositeCollider2D setup, AnimatorController clip verification,
  and batchmode cold-import + graphics render checks for Spiffy Asset Studio exports.
---

# Unity 6 URP 2D Integration, Lighting & Verification

Use alongside [the shared Studio workflow](../game-asset-studio/SKILL.md) and [2d-game-art-direction](../2d-game-art-direction/SKILL.md) whenever exporting, importing, lighting, or building a 2D game in **Unity 6 (`6000.x`)** with Universal Render Pipeline (URP 2D).

---

## 1. Gate on Installed Packages First (`Packages/manifest.json` & `packages-lock.json`)

Raw Unity 6 projects (especially empty/minimal 2D or URP templates) do **not** always pre-install legacy `uGUI` or `2D Tilemap Extras`. Before writing or exporting C# scripts:

1. Check `Packages/packages-lock.json` before referencing:
   - `UnityEngine.UI` / `Canvas` (`com.unity.ugui`) or `TMPro` (`com.unity.TMP` / bundled inside `com.unity.ugui` in Unity 6);
   - `RuleTile` / `AnimatedTile` (`com.unity.2d.tilemap.extras`);
   - `UnityEngine.InputSystem` (`com.unity.inputsystem`).
2. Keep Studio runtime helpers (`AnimatorController` loaders, sprite/lighting binders, audio cues) dependency-free (`UnityEngine` core + `#if` package guards or UI Toolkit `UIDocument` where `uGUI` is absent) so **cold Unity 6 imports compile with zero C# errors**.
3. **Preserve `.meta` GUIDs:** Extract Studio's Unity export ZIPs intact (`.png` + `.png.meta` + `.controller` + `.anim` + `.mat`) — never delete `.meta` files before import, or sprite keyframe `guid`/`fileID` references inside `.anim` clips will break.

---

## 2. URP 2D Sprite Settings, Secondary Normal/Emissive Maps & Shaders

1. **TextureImporter discipline:**
   - Diffuse sheets/sprites: `textureType = Sprite`, `spriteImportMode = Single` (props/icons) or `Multiple` (sliced sheets/atlases), `alphaIsTransparency = true`, `sRGBTexture = true`, `textureCompression = Uncompressed` (or high-quality lossless for crisp edges).
   - Filter mode: `Bilinear` for Painted HD (`Track B`), `Point (no filter)` for intentional Pixel Art (`Track A`).
   - Normal maps (`*_normal.png`): `textureType = NormalMap` (`sRGBTexture = false`, `convertToNormalmap = false` for Studio's pre-authored OpenGL `+Y` tangent-space maps).
2. **Binding secondary textures for URP 2D `Light2D`:**
   - Attach secondary textures on the diffuse `TextureImporter.secondarySpriteTextures`:
     - `_NormalMap` → Studio's `*_normal.png`
     - `_MaskMap` (or custom URP 2D Lit emissive property) → Studio's brush-cleaned `*_emissive.png` / roughness mask.
   - Reimport (`AssetDatabase.ImportAsset(..., ImportAssetOptions.ForceUpdate)`) after wiring `secondarySpriteTextures` so URP's `Sprite-Lit-Default` material responds to `Light2D` point/freeform lights.
3. **Unity 6 (`URP 17.x`) custom 2D shader rule:**
   - URP `17.x` ShaderLibrary headers (`Packages/com.unity.render-pipelines.universal/ShaderLibrary/...`) already declare core 2D lighting structs and macros — **never redeclare built-in URP lighting CBUFFERs or structs** in custom `.shader` files, and validate particles against URP's `Universal Render Pipeline/2D/Sprite-Unlit-Default` or `Particles/Unlit` so zero magenta (`Hidden/InternalErrorShader`) pixels appear at runtime.

---

## 3. 2D Grids, Isometric Sorting & Seamless Colliders

1. **Scene Grid & Sorting:**
   - One `Grid` parent (`CellLayout.Rectangle` for side-view/top-down, `CellLayout.Isometric` or `IsometricZAsY` for diamond tactical maps) with separate `Tilemap` + `TilemapRenderer` children (`Ground`, `Path`, `Decor`, `Obstacles`), each on an explicit `SortingLayer` / `sortingOrder`.
   - For top-down RPG and isometric depth sorting, set URP 2D Renderer / Camera `TransparencySortMode.CustomAxis` (`(0, 1, 0)` for top-down Y-sort; `(0, 1, -0.26)` for `Isometric Z As Y`) and place sprite pivots at bottom-center floor contact (`0 px` gap).
   - Keep `1–2 px` transparent padding / `SpriteAtlas` padding on diamond/autotile sprites with `Clamp` wrap mode on individual sprites so subpixel camera movement never flashes background seams between adjacent tiles.
2. **Merged Collision (Zero Ghost Seams):**
   - On solid obstacle/platform `Tilemap` layers, combine `TilemapCollider2D` (`compositeOperation = Collider2D.CompositeOperation.Merge`) + `CompositeCollider2D` + `Rigidbody2D` (`bodyType = RigidbodyType2D.Static`) so sliding characters never snag on internal tile edges.

---

## 4. `AnimatorController`, One-Shot Clips & Batchmode Verification

1. **Animation clips:** Verify cyclic states (`idle`, `walk`) set `AnimationClipSettings.loopTime = true` and one-shot combat/reaction states (`attack`, `hurt`, `death`) set `loopTime = false` with deterministic exit transitions back to `idle` (or terminal hold on `death`).
2. **Two-Stage Automated Unity 6 Verification:**
   - **Stage A — Cold Compile & Reference Audit (`-batchmode -nographics -quit`):** Verify exit code `0`, zero `error CS` compiler errors, zero GUID collisions, every exported `AnimatorController` state & `AnimationClip` sprite keyframe resolving non-null, and expected sprite slice counts on every sheet.
   - **Stage B — Graphics Render & Lighting Proof (`-batchmode -quit`, graphics enabled — no `-nographics`):** Render an offscreen `RenderTexture` from the gameplay `Camera` with `Light2D` active, save PNG evidence, and assert:
     - **Zero magenta error-shader pixels** (`R > 245, G < 10, B > 245`);
     - **Measurable normal-map lighting delta** when moving `Light2D` across lit props vs. flat normals;
     - **Zero stray emissive glow** outside masked emissive cores and **zero background gaps** inside contiguous tile fields.
