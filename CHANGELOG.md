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

- Fixed palette injection, missing World Kit files, atlas checks and animation timing.
- Preserved clip names and editor profiles. Added movement warnings for identical poses.
- Verified model SHA-256 digests, protected other Studio installations and raised the Lite cutout memory limit.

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
