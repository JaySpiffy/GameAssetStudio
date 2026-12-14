# MCP and status

Community 1.3.2: full mode advertises all 126 existing tools plus
`run_readiness_diagnostics`. Slim advertises 20 core tools and two meta-tools.
These are edition-specific counts, not a compatibility test for other releases.
Start `python studio_mcp/server.py --profile slim`, or set
`GAME_ASSET_STUDIO_MCP_PROFILE=slim`; the explicit CLI flag wins. Full is default.

Discover exact schemas with `discover_studio_tools(query="render_animation_review")`
and dispatch with `call_studio_tool(tool_name="render_animation_review", arguments={...})`.
No-filter discovery returns category counts; filtered responses contain at most
20 schemas. Refine the query when truncated. Native images and structured errors
are preserved. Dispatch may mutate/delete assets; it is not a read-only tool.

`get_studio_status` and `get_job_status` default to compact output:
`include_history=false`, `history_limit=10` (0–50), `queue_limit=25` (1–100).
Active and requested jobs remain visible even beyond the pending limit.
Omitted counts explain truncation. To inspect a finished job, pass its `job_id`;
for recent history explicitly pass `include_history=true`. Detailed asset/file
results remain available. Do not interpret empty default history as lost jobs.

On older servers without discovery, use their directly advertised tools; omit
new status arguments and inspect `capabilities`. Absence of `release_version`
is not an error. Reconnect only if required capabilities really are unavailable.

Existing 2D capabilities include `custom_pose_skeleton`, `scene_collision_painter`,
`multi_agent_queue_isolation`, `external_sprite_sheet_ingest`,
`animation_continuity_qa`, `animation_review_renderer` and
`animation_batch_frame_upscale`. Check the flag for the operation you need.
