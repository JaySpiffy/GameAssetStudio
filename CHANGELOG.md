# Community 1.3.1 Beta

Wan 2.2 remains the default. MiniMax H3 is experimental and opt-in. Read the [MiniMax H3 Community License and Acceptable Use Policy (Exhibit A)](https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/main/LICENSE). Users in the UK, EU, US and South Korea need their own authorisation from MiniMax.

Game Asset Studio is now Spiffy Asset Studio. Existing model storage and integration names stay the same.

## Known animation limitations

- Pixel sprites can shrink or keep stray background colour around accessories even with a high QA score. Check the frames.
- Dragon steps and slime bounces can jump at the loop. Floating creatures can change identity. Inspect every frame.
- Snake attacks can be subtle. Supply a distinct strike pose for a stronger action.
- Slimes can stay upright on death. Supply a flattened end frame to guide the result.
- Automatic face crops can miss unusual anatomy. Use a manual focus point for close review.
- Some feet still slide or change height. Review loops on both light and dark backgrounds.

## Changes in 1.3.1

### Sprites and editing

- **Keyframe Sprite Mode** uses `Qwen-Image-Edit-2511` to make 4–6 frame sheets. Single-Frame Reroll replaces one pose. Span Repair regenerates a selected range in Fluid Video while preserving the surrounding frames.
- Choose **High Detail 2D**, **Fast Preview** or **Retro Pixel (64px)** in one click.
- Top-down props now follow the project camera. Choose `topdown_prop_sprite` for a 55° three-quarter RPG view or `overhead_90_prop` for a 90° straight-down view.
- All nine palette colours guide the scene while giving character colours priority. Colour-only edits lock the original silhouette and flag failed transfers.

### Editing and export checks

- Studio remembers the selected editor profile and warns when a movement action starts and ends on the same pose.
- Export checks catch empty or incorrectly sized atlas cells and preserve user-defined clip names and animation timing.

### Engine exports

- **Godot 4.6** uses painted foot contact for grounding, with a 0 px gap in the test scenes. Individual scenes play their named clips. Timeline helpers use `set_frame` and fire frame-0 cues. World Kit exports are atomic. If a required tile is missing or changes during export, the ZIP is withheld.
- **Unity 6** cold import passed with zero C# errors without uGUI. Fixes cover URP 2D normals and emission, transparent particle VFX, generated `AnimatorController` assets, sliced 2:1 isometric atlases and unique sheet filenames.

### Review, receipts and setup

- Technical checks and visual review are separate. Audio QA detects sustained quiet gaps and silent tails in music loops.
- Exported `model_ledger` receipts include source history, SHA-256 hashes and declared licences where available. Missing receipts and hash conflicts are reported separately from engine checks.
- SHA-256 verification passed for **31/31** installed catalog files. Hugging Face downloads are pinned to exact commits.
- Remote mode has a slim CPU-only `Dockerfile.remote`. Lite has a higher RAM budget. Windows launchers check container ownership before starting or stopping Studio.

### Known Beta Limits

Character motion and wardrobe consistency across views still need artist review. Check facing, hands, garments and foot contact, then reroll individual frames as needed. Further motion and contact-pose controls are underway for 1.3.2.

On 16 GB RAM systems using Lite, keep extra host memory free during four-direction CPU cutouts. Studio may stop the job if there is too little memory available.

## Changes in 1.3.0

- Added 32 and 48 target frames to Animation, a live sheet estimate and a warning above 2048 px. The default stays at 16.
- Checked embedded MiniMax H3 nodes in custom workflows, including wrapped JSON, and rechecked terms in single and batch workers before submission.
- Added local H3 confirmation for dashboard, API and MCP generation, and Docker memory advice.
- Added a guided Windows setup with PC checks, model selection and desktop shortcuts.
- Reduced ghost outlines when the background changes and improved face crops on flying sprites.
- Made more room for tall poses, steadied grounded walks and matched the size of action keyframes.
- Let side-view creatures use their own resting posture instead of a standing human pose.
- Improved directional sprite sizing and three-quarter views.
- Locked idle and walk sprite sizes consistently for API requests by default.
- Reduced memory use when handing generated frames to background removal.
- Added checks for blank animation frames and improved walk cycle editing.
- Improved recent job loading, profile-based filenames and Docker project checks.
- Added audio setup diagnostics and a smaller MCP tool profile.
- Added fallback idle poses in Godot scenes and fixed deep Windows pack paths.
- Increased Standard GPU headroom and added an idle-worker retry for model release.
- Kept Unity clips out of Godot imports in mixed ZIPs.
- Used source anatomy for creature walks and preserved moving details during background removal.
- Preserved dark coloured details inside animated sprites during background removal.
- Improved Character Kit pose guidance, keyframed attacks and closed walk loops.
- Made SageAttention compilation optional. Standard and Lite use native PyTorch by default.
- Added motion choices for unusual creatures and characters across animation presets.
- Checked walk silhouettes for extra figures and looped closed walk keyframes.
- Fixed Unity animation files and preserved crisp pixel art when importing sprites.
- Improved facing and edge spacing for creatures with raised tails.
