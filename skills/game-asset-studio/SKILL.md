---
name: game-asset-studio
description: >-
  Create, import, animate, review and export local 2D game assets with Spiffy Asset Studio (formerly Game Asset Studio).
  Use for sprites, directional or modular 2D characters, worlds, VFX, UI kits, audio and engine packs.
---

# Spiffy Asset Studio — shared 2D workflow

## Model permissions

Use Wan 2.2 by default. MiniMax H3 is optional. Never accept terms, tick a consent box,
call a consent endpoint, write an acceptance record or claim authorisation on behalf
of a user. Ask the user to read the licence and usage policy and confirm in Studio
themselves. In the UK, EU, US and South Korea they need their own MiniMax authorisation.
A saved confirmation does not grant rights to another user. Use Wan if unsure.

For the nine body types and tricky creatures, see the
[motion guide](references/animation_qa.md#choosing-motion).

Start with `get_studio_status` and `list_profiles`. Community 1.3.1 reports
`release_version`; older servers may only report legacy `server_version` and
`schema_version`. Check capabilities and discovered schemas, not tool counts or
slice numbers, before choosing a workflow. Full MCP remains the default.

In slim mode, call `discover_studio_tools()` for categories, then search a tool
name or category. Invoke unadvertised tools with `call_studio_tool(tool_name,
arguments)`. Missing from the initial list does not mean unsupported.
Use only tools registered by the connected installation.

Use `animation_mode="keyframe_sprites"` for 4–6 poses. See [reroll and span repair](references/directional_qa.md).

## Wan animation quality

Use the buttons in Animation Studio or Directional Character. For MCP, keep `preset` for the action and pass `quality_tier`, `cell_size`, `target_frames`, `pixel_art_grid` in this order.

- Fast Preview (480 px, 4 steps) — `fast480`, 256, 8, 0.
- High Detail 2D (640 px, 20 steps) — `high20`, 512, 12, 0 for painted HD-2D.
- Retro Pixel (64px) — `fast480`, 256, 8, 64 for chunky pixel art only.

For directional kits set `anim_mode="gpu_wan"` and use `pixel_crisp` instead of grid. Only Retro uses true.

## References

Read only the reference needed for the current task:

- [MCP profiles, status and compatibility](references/mcp_and_status.md)
- [Setup, integrity and queue recovery](references/setup_and_recovery.md)
- [Animation QA and visual review](references/animation_qa.md)
- [Directional animation, equipment and controller review](references/directional_qa.md)
- [Audio reliability](references/audio_reliability.md)
- [Workflow recipes, project setup and verified gotchas](references/workflows.md)
- [Exact profiles and enums](references/profiles_and_enums.md)
- [2D art direction](../2d-game-art-direction/SKILL.md)
- [Godot polish and shaders](../godot4-2d-polish-and-shaders/SKILL.md)

Choose Track A (pixel art) or Track B (HD painted); keep that choice consistent.
For HD sprites use `pixel_art_grid=0` and suitable sizes such as `cell_size=512`.
Create/use a project and pass `project_id` on applicable operations. Do not cancel
another project's work or restart a shared service. Wait with `wait_for_job`
instead of repeatedly fetching status; its timeout is not a terminal job failure.

Inspect native contact sheets and animation playback before approving assets.
A QA score is advisory. **Hard 2-retry cap:** one initial generation and at most
two targeted repairs per defect, then explain the remaining problem.
An explicitly approved lower job/retry budget takes precedence; never retry automatically when prohibited.

Audio: select `stable_audio_open_small`, `tangoflux`, `qwen3_tts_voicedesign`,
`ace_step_1_5`, or an explicitly supported procedural engine as appropriate.
Do not silently accept a substitute. Use `get_animation_timeline`,
`set_animation_timeline` and `export_animation_timeline_pack` for timed cues.
Validate exports with `validate_export_pack` and inspect them in the target engine.
