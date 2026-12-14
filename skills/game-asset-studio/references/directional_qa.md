# Directional character review

## Keyframe sprites and local repairs

Choose Keyframe Sprite Mode in Animation Studio or Directional Character for a short, discrete clip. Use a transparent full-body anchor. Set the body to humanoid, quadruped or multi-legged walker. Inspect every pose for direction, limb count, silhouette and ground contact. Neither engine guarantees a usable take.

- For `animate_sprite`, use `animation_mode="keyframe_sprites"`, `key_action="tap"`, `target_frames=4`, `cell_size=512` and the source job and file. Four poses share one 2×2 Qwen edit. Five or six use consecutive edits with the anchor and preceding pose. This requires Qwen Image Edit 2511, its depth control patch and BiRefNet.
- For directional generation set `anim_mode="keyframe_sprites"` and request four or six frames. For fluid video with a returning pose use `motion_control="fun_control"`. A distinct end image needs endpoint conditioning instead.
- To change one key pose, use `animate_sprite` with `operation="reroll"`, `source_job_id`, `source_file="clip_sheet.png"`, the same `project_id`, `start_frame=1` and a new seed. This edits the second cell in a new job. Keep the original anchor available.
- For a video span, inspect the two neighbours first. Use `operation="span"`, `start_frame=2`, `end_frame=4` to replace cells 2 through 4 between 1 and 5. MCP indices start at zero. UI labels start at one. Only loops can wrap to the opposite neighbour. Source files stay intact. Review the new take before export.

Discover the installed 2/4/8-direction tool schema before use. `gpu_wan` requests
generated motion; the compatible `fast_procedural` default makes whole-sprite
preview motion. It is not articulated locomotion. Offline generation can also
produce procedural fixtures: inspect each clip's provenance, not just the kit's
requested mode. Invalid modes must fail rather than select a fallback.

Shared animation QA applies to generated, mirrored and procedural clips.
`procedural_motion_not_articulated`, `rigid_sprite_motion`, missing clips and
unavailable review prevent an unqualified technical pass. A numeric score is
never identity, anatomy, equipment or contact approval. Stable idle color and
structure changes can raise `idle_appearance_review` without a bright flash.
Explicit `motionContract` metadata or QA sidecars can describe `subtle_idle`,
`rigid_mechanical`, `intentional_effect` or `articulated_aerial`; the lower-leg
heuristic must not certify or reject those motions as grounded locomotion.

Use the same worker CPU-cutout policy and ComfyUI memory configuration as standalone
animations. Directional Wan packing is serial. Neither the environment setting
nor a successful smaller canary proves an arbitrary eight-direction batch fits
VRAM or RAM. Coordinate a monitored GPU window and follow the approved retry budget.

Automatic mirroring is unsuitable for handed weapons, shields, asymmetric armor
or markings. Leave it disabled when asymmetry is detected; explicit overrides
remain possible but produce a review warning. Check every compass wedge, including
diagonals, for handedness, camera angle and identity. Prompts and similarity metrics
do not establish correctness. Unknown anatomy also requires prompt review.

Keep a common canvas, dense-body horizontal anchor and ground pivot. Inspect
equipment-induced clipping/clamping; do not independently rescale animated poses
to hide morphing. The Godot exporter keeps normalized, duration-weighted walk/run
phase during direction changes and normalizes diagonal velocity. This does not
prove matched support phases. Review idle/walk transitions and foot contact in
engine. Set `stride_pixels_per_cycle` from measured stance-foot travel; the legacy
default movement speed is explicitly uncalibrated preview behavior. A missing
movement clip stops movement, and static idle fallbacks are listed in the export.
