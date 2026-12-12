"""Self-contained model downloader for GameAssetStudio Audio Suite (SFX / TTS / Music)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from studio_runtime.audio_readiness import inspect_engine_weights, inspect_t5_directory

MODEL_SPECS: dict[str, dict[str, Any]] = {
    "stable_audio_open_small": {
        "target": "sfx",
        "repo_id": "stabilityai/stable-audio-open-small",
        "subdir": "sfx/stable-audio-open-small",
        "gated": True,
        "license_tier": "commercial_indie",
        "license_note": "Stability Community License: commercial use requires registration and compliance with revenue/other conditions. Download requires HF_TOKEN after accepting the Hugging Face terms.",
    },
    "tangoflux": {
        "target": "sfx",
        "repo_id": "declare-lab/TangoFlux",
        "subdir": "sfx/tangoflux",
        "gated": False,
        "license_tier": "non_commercial_research",
        "license_note": "Non-commercial / research license — experimental foley only.",
        "required_text_encoder": "google/flan-t5-large",
    },
    "qwen3_tts_voicedesign": {
        "target": "tts",
        "repo_id": "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
        "subdir": "tts/qwen3-tts-1.7b-voicedesign",
        "gated": False,
        "license_tier": "apache_2_0",
        "license_note": "Apache 2.0 (Voice Design from natural-language character descriptions).",
    },
    "qwen3_tts_clone": {
        "target": "tts",
        "repo_id": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
        "subdir": "tts/qwen3-tts-1.7b-base",
        "gated": False,
        "license_tier": "apache_2_0",
        "license_note": "Apache 2.0 (3-second zero-shot voice cloning / anchored identity lock).",
    },
    "qwen3_tts_custom": {
        "target": "tts",
        "repo_id": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
        "subdir": "tts/qwen3-tts-1.7b-customvoice",
        "gated": False,
        "license_tier": "apache_2_0",
        "license_note": "Apache 2.0 (Preset speakers with natural-language emotion control).",
    },
    "chatterbox": {
        "target": "tts",
        "repo_id": "ResembleAI/chatterbox",
        "subdir": "tts/chatterbox",
        "gated": False,
        "license_tier": "mit",
        "license_note": "MIT License (Exaggeration intensity + CFG pacing control).",
    },
    "chatterbox_turbo": {
        "target": "tts",
        "repo_id": "ResembleAI/chatterbox-turbo",
        "subdir": "tts/chatterbox-turbo",
        "gated": False,
        "license_tier": "mit",
        "license_note": "MIT License (Native [laugh] [chuckle] [gasp] [sigh] [cough] tags).",
    },
    "ace_step_1_5": {
        "target": "music",
        "repo_id": "ACE-Step/Ace-Step1.5",
        "subdir": "music/ace-step-1.5",
        "gated": False,
        "license_tier": "mit",
        "license_note": "MIT License (ACE-Step 1.5 Looping BGM / Instrumental / Vocal tracks).",
    },
}


def resolve_models_dir(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env_dir = os.environ.get("AUDIO_MODELS_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    workspace_models = Path("/workspace/models/audio")
    if workspace_models.parent.exists():
        return workspace_models
    return (Path(__file__).resolve().parent.parent / "models" / "audio").resolve()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download self-contained audio models for GameAssetStudio.")
    parser.add_argument("--target", choices=("sfx", "tts", "music", "all"), default="sfx")
    parser.add_argument("--engine", default="", help="Optional specific engine key to download")
    parser.add_argument("--models-dir", default="", help="Destination audio models directory")
    parser.add_argument("--dry-run", action="store_true", help="Print download plan without network calls")
    parser.add_argument("--verify-only", action="store_true", help="Read-only local presence/shard check; never download")
    parser.add_argument("--allow-partial", action="store_true", help="Explicitly permit a partial result exit code of zero; failures remain in the summary")
    parser.add_argument("--report", default="", help="Optional JSON result file outside model data")
    args = parser.parse_args(argv)

    models_dir = resolve_models_dir(args.models_dir or None)
    report = Path(args.report).expanduser().resolve() if args.report else None
    if report and report.is_relative_to(models_dir.resolve()):
        print('ERROR: report must be outside the model directory', file=sys.stderr)
        return 2
    hf_token = os.environ.get("HF_TOKEN", "").strip() or None

    selected: list[tuple[str, dict[str, Any]]] = []
    for eid, spec in MODEL_SPECS.items():
        if args.engine and eid != args.engine.strip():
            continue
        if not args.engine and args.target != "all" and spec["target"] != args.target:
            continue
        selected.append((eid, spec))

    if not selected:
        print(f"ERROR: No matching audio models for target={args.target!r}, engine={args.engine!r}", file=sys.stderr)
        return 2

    print(f"Audio models directory: {models_dir}")
    print(f"HF_TOKEN configured: {bool(hf_token)}")
    for eid, spec in selected:
        dest = models_dir / spec["subdir"]
        print(
            f"- [{eid}] repo={spec['repo_id']} -> {dest} "
            f"(license={spec['license_tier']}, gated={spec['gated']})\n"
            f"  Note: {spec['license_note']}"
        )
        if spec["gated"] and not hf_token:
            print(
                f"  WARNING: {spec['repo_id']} is gated. Accept its license on HuggingFace and set HF_TOKEN before downloading."
            )
        if spec.get('required_text_encoder'):
            print(f"  Required existing backend component: {spec['required_text_encoder']} -> text_encoder/ (included only in explicit new setup).")

    if args.dry_run:
        print("Dry run complete (no downloads performed).")
        return 0

    results = []
    for eid, spec in selected:
        dest = models_dir / spec["subdir"]
        present = inspect_engine_weights(eid, dest)
        if present['present']:
            results.append({'engine': eid, 'status': 'installed_unverified', 'ok': True, 'integrity_verified': False})
            continue
        if args.verify_only:
            results.append({'engine': eid, 'status': present['status'], 'ok': False,
                            'missing_components':present.get('missing_components', [])})
            continue
        if spec["gated"] and not hf_token:
            print(f"SKIP [{eid}]: HF_TOKEN not set for gated repo {spec['repo_id']}.", file=sys.stderr)
            results.append({'engine': eid, 'status': 'blocked_access', 'ok': False})
            continue
        if dest.exists() or dest.is_symlink():
            results.append({'engine': eid, 'status': 'existing_incomplete_preserved', 'ok': False})
            continue
        try:
            from huggingface_hub import snapshot_download  # type: ignore  # noqa: PLC0415
        except ImportError:
            results.append({'engine': eid, 'status': 'missing_dependency', 'dependency': 'huggingface_hub', 'ok': False})
            continue
        lock = None
        stage = None
        lock_path = dest.parent / ('.' + dest.name + '.download.lock')
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            lock = lock_path.open('x')
            if dest.exists() or dest.is_symlink():
                raise FileExistsError('Destination appeared during admission')
            stage = Path(tempfile.mkdtemp(prefix='.'+dest.name+'.stage-', dir=dest.parent))
            print(f"Downloading {spec['repo_id']} to isolated staging for {dest}...")
            snapshot_download(repo_id=spec['repo_id'], local_dir=str(stage), token=hf_token)
            if spec.get('required_text_encoder'):
                config=json.loads((stage/'config.json').read_text(encoding='utf-8'))
                if config.get('text_encoder_name',spec['required_text_encoder']) != spec['required_text_encoder']:
                    raise ValueError('Unexpected text encoder in model config; review the explicit setup plan')
                snapshot_download(repo_id=spec['required_text_encoder'],local_dir=str(stage/'text_encoder'),
                    token=hf_token,allow_patterns=['*.json','*.model','*.safetensors','LICENSE*','README.md'])
                if not inspect_t5_directory(stage/'text_encoder'):
                    raise ValueError('Required text encoder staging is incomplete; external caches cannot satisfy a new self-contained installation')
            if not inspect_engine_weights(eid, stage)['present']:
                raise ValueError('Downloaded snapshot has no usable weight files or is missing indexed shards')
            if dest.exists() or dest.is_symlink():
                raise FileExistsError('Existing destination preserved')
            stage.rename(dest)
            results.append({'engine': eid, 'status': 'downloaded_unverified', 'ok': True, 'integrity_verified': False})
        except Exception as exc:
            results.append({'engine': eid, 'status': 'download_failed', 'ok': False,
                            'error_type': type(exc).__name__, 'staging_preserved': str(stage) if stage else None})
        finally:
            if lock is not None:
                lock.close()
                lock_path.unlink(missing_ok=True)
    complete = all(row['ok'] for row in results)
    summary = {'complete': complete, 'allow_partial': args.allow_partial, 'verify_only': args.verify_only, 'results': results,
               'note': 'Presence/shard checks are not cryptographic integrity verification. Existing model folders are never replaced.'}
    print(json.dumps(summary, indent=2))
    if report:
        report.write_text(json.dumps(summary, indent=2)+'\n', encoding='utf-8')
    return 0 if complete or args.allow_partial else 1


if __name__ == "__main__":
    raise SystemExit(main())
