# Audio delivery

Community 1.3.1 defaults `allow_procedural_fallback=false` for SFX, voice, dialogue
and music. Backend failure, empty output or an unexpected engine substitution
fails the request. Inspect the error; do not treat placeholder audio as success.

Explicitly select a procedural engine for intentional offline synthesis, or
opt into a reported substitute with `allow_procedural_fallback=true`. The CLI
also accepts `--allow-procedural-fallback`; `--no-procedural-fallback` still wins.
Do not send the new argument to older servers unless their schema supports it.

Inspect `requested_engine`, `actual_engine`/`actual_engines`, `fallback_used`,
`fallbacks` and `delivery_status`. A substituted take requires review; license
metadata follows the actual engine. Keep existing license restrictions and
review/export gates. Engine availability does not imply permission to use its
weights. See the workflow reference for `tangoflux`, `qwen3_tts_voicedesign`,
`ace_step_1_5` and frame-timed audio recipes.

Locked VoiceDesign identities retain their established clone-engine workflow;
`effective_requested_engine` explains this selection without marking it as
fallback. Backend engine identity must be known and consistent. Procedural
opt-in does not authorize substitution with an unrelated neural engine.
