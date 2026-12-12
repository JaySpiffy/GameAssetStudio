# Animation review

## Choosing motion

For `animate_sprite` and `batch_animate_sprites`, start with `body_type="auto"`. Describe the original subject and its anatomy. If the result
misclassifies the subject, set the motion body explicitly using the tool schema.
Choose by how it moves, including for invented species. For sustained swimming
use `preset="walk_cycle"` and `body_type="swimming"`. The motion follows the
selected anatomy.

| Body | Examples |
| --- | --- |
| `humanoid` | Upright people, elves, orcs and two-legged robots |
| `quadruped` | Four-legged animals, mounts and grounded dragons |
| `multi_legged` | Spiders, crabs and aliens with several pairs of legs |
| `serpentine` | Snakes and legless worms |
| `amorphous` | Slimes and blobs |
| `flying` | Birds, moths and dragons in flight |
| `floating` | Hovering eyes, wisps and drones |
| `swimming` | Fish and creatures propelled by fins |
| `creature` | Mixed anatomy without a more specific movement pattern |

Inspect every loop, especially dragon foot contact and slime bounces. Supply
a flattened end pose for slime deaths. For floating subjects, repeat the
appearance in the motion prompt and ask for a small bob. Reject changes of
identity or extra figures even if the engine plays the clip successfully.

For a jump, use `transition_one_way` with a custom motion description and a
landing pose when available. There is no dedicated jump preset.

## Reviewing the result

Keep source references and inspect `render_animation_review` contact sheets,
face-detail crops, normal-speed playback and slow playback. Idle clips or clips
with an explicit face crop receive conservative head/exposure change warnings.
These are review cues, not face recognition or likeness certification. Moving
turns/actions may require manual review. Empty/tiny frames must not crash QA.
Pass `face_focus=[x, y, size]` to the review tool for an explicit crop (normalized
coordinates or pixels). This stores a QA-only crop sidecar, preserving animation
frames and timing. QA refreshes when references, crop metadata or review boards
change or disappear.

For an imported sequence that already contains forward/reverse frames, pass
`pingpong=true` to `import_sprite_sheet_animation`. Frame order and durations are
preserved; no reverse frames are synthesized. `loop=false` disables ping-pong.
Older servers may not support this argument; discover the schema first.

Requested architectural subjects such as a pedestal or wall should not be
negated by generic anti-base rules. Pass `subject_prompt` when obtaining style
instructions. Keep ordinary-prop and explicitly negated-subject guards intact.


Whole-sprite translation/rotation/scale is not articulated locomotion. Inspect the affine-compensated lower-silhouette advisory for walk/run/crawl clips; `rigid_sprite_motion` and unavailable review block technical pass. Nonrigid change can still be stretching or identity drift, so inspect actual leg joints and stance contacts. A single frame or truncated sheet fails animation QA. Require real idle/walk assets before character gameplay capture; a valid still export is insufficient.

Subtle idle, rigid machinery, intentional effects and aerial articulation can declare their motion contract in animation metadata or the QA-only sidecar. They are not subjected to the grounded lower-leg articulation gate. Stable idle material changes can trigger `idle_appearance_review`; this is an advisory requiring inspection, not automatic rejection. See [directional review](directional_qa.md) for shared 2/4/8-direction checks and export limitations.

Use one common scale and ground-relative body pivot across clips, not per-frame resizing or lowest-toe anchoring. Measure stance-foot travel to set game speed and playback rate. Check facing, repeated starts/stops, direction changes, loop seams and idle/walk transitions in-engine. Never use sprite rocking/bouncing/scaling as a substitute for generated leg animation. CPU-only cutout can be selected independently with `STUDIO_BIREFNET_DEVICE=cpu` in the worker; ComfyUI memory flags do not limit a separate ONNX process.
