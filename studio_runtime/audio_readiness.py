"""Read-only, CPU-only audio installation checks shared by both editions."""
from __future__ import annotations

import importlib.util
import importlib.metadata
import json
from pathlib import Path

WEIGHT_SUFFIXES = {'.safetensors', '.bin', '.pt', '.pth', '.ckpt'}


def inspect_t5_directory(path: Path, *, cache_repository: Path | None = None) -> bool:
    """Known T5 layout, allowing same-repository HF blobs only when identified."""
    root=path.resolve()
    allowed=[root]
    if cache_repository is not None:
        repository=cache_repository.resolve()
        if path.parent.name != 'snapshots' or path.parent.parent.resolve() != repository:
            return False
        allowed.append(repository/'blobs')
    def present(file):
        resolved=file.resolve()
        return (any(resolved.is_relative_to(base) for base in allowed)
                and file.is_file() and file.stat().st_size > 0)
    try:
        for name in ('config.json','tokenizer_config.json'):
            file=path/name
            if not present(file) or file.stat().st_size > 1024*1024: return False
            if not isinstance(json.loads(file.read_text(encoding='utf-8')),dict): return False
        if not any(present(path/name) for name in ('spiece.model','tokenizer.json')): return False
        found=any(present(path/name) for name in ('model.safetensors','pytorch_model.bin'))
        for name in ('model.safetensors.index.json','pytorch_model.bin.index.json'):
            file=path/name
            if not file.exists(): continue
            if not present(file) or file.stat().st_size > 16*1024*1024: return False
            mapping=json.loads(file.read_text(encoding='utf-8')).get('weight_map')
            if not isinstance(mapping,dict) or not mapping: return False
            for shard in set(mapping.values()):
                if not isinstance(shard,str) or Path(shard).is_absolute() or '..' in Path(shard).parts:
                    return False
                if not present(path/shard): return False
            found=True
        return found
    except (OSError,ValueError,TypeError,AttributeError):
        return False


def resolve_tango_text_encoder(path: Path) -> Path | None:
    """Find the existing required T5 component locally; never contact the Hub."""
    candidates = [(path/'text_encoder',None)]
    try:
        config_path=path/'config.json'
        if config_path.stat().st_size > 1024*1024: return None
        config=json.loads(config_path.read_text(encoding='utf-8'))
        name=config.get('text_encoder_name','google/flan-t5-large')
        configured=Path(name)
        if configured.is_absolute() and configured.is_dir():
            snapshot=configured.resolve()
            repository=snapshot.parent.parent
            cached_repo=repository if snapshot.parent.name=='snapshots' and repository.name.startswith('models--') else None
            candidates.append((snapshot,cached_repo))
        else:
            from huggingface_hub import try_to_load_from_cache
            cached=try_to_load_from_cache(name,'config.json')
            if isinstance(cached,str):
                snapshot=Path(cached).parent
                repository=snapshot.parent.parent
                if snapshot.parent.name=='snapshots' and repository.name=='models--'+name.replace('/','--'):
                    candidates.append((snapshot,repository))
    except (ImportError,OSError,ValueError,TypeError,AttributeError):
        pass
    for candidate,repository in candidates:
        if inspect_t5_directory(candidate,cache_repository=repository): return candidate
    return None


def inspect_weights(path: Path) -> dict:
    """Presence is not integrity: never load, hash, download or modify weights here."""
    if not path.is_dir():
        return {'status': 'missing', 'present': False, 'weight_files': 0, 'missing_shards': []}
    weights = []
    missing = []
    try:
        for file in path.rglob('*'):
            if '.cache' in file.parts or not file.is_file():
                continue
            if file.suffix.lower() in WEIGHT_SUFFIXES and file.stat().st_size > 0:
                weights.append(file)
            if file.name.endswith('.index.json'):
                try:
                    data = json.loads(file.read_text(encoding='utf-8'))
                    mapping = data.get('weight_map')
                    if not isinstance(mapping, dict) or not mapping:
                        raise ValueError('Missing or empty weight_map')
                    for shard in set(mapping.values()):
                        target = file.parent / shard
                        if not target.resolve().is_relative_to(path.resolve()) or not target.is_file() or target.stat().st_size == 0:
                            missing.append(str(shard))
                except (ValueError, TypeError, AttributeError, OSError):
                    missing.append(file.name + ': invalid index')
    except OSError:
        return {'status': 'unreadable', 'present': False, 'weight_files': 0, 'missing_shards': []}
    present = bool(weights) and not missing
    return {'status': 'present_unverified' if present else ('incomplete' if missing else 'missing'),
            'present': present, 'weight_files': len(weights), 'missing_shards': sorted(missing)[:20],
            'integrity_verified': False}


def inspect_engine_weights(engine: str, path: Path) -> dict:
    """Validate known loader components, without deserializing weights or fetching auxiliaries."""
    result = inspect_weights(path)
    groups = []
    root_checkpoint = ('*.safetensors', '*.bin', '*.pt', '*.ckpt')
    if engine.startswith('qwen3_tts'):
        groups = [('config.json',), root_checkpoint, ('tokenizer_config.json',),
                  ('vocab.json',), ('merges.txt',), ('speech_tokenizer/config.json',),
                  ('speech_tokenizer/*.safetensors', 'speech_tokenizer/*.bin')]
    elif engine == 'tangoflux':
        groups = [('config.json',), ('vae.safetensors',), ('tangoflux.safetensors',)]
        if resolve_tango_text_encoder(path) is None:
            groups.append(('local T5 text encoder and tokenizer (text_encoder/ or existing HF cache)',))
        result['auxiliary_check'] = 'Required T5 component checked locally; presence is not model loading or integrity verification.'
    elif engine == 'chatterbox':
        groups = [('ve.safetensors','ve.pt'), ('s3gen.safetensors','s3gen.pt'),
                  ('t3_cfg.safetensors','t3_cfg.pt'), ('tokenizer.json',)]
    elif engine == 'chatterbox_turbo':
        groups = [('ve.safetensors',), ('s3gen.safetensors',), ('t3_turbo_v1.safetensors',),
                  ('t3_turbo_v1.yaml',), ('vocab.json',), ('merges.txt',)]
    elif engine == 'ace_step_1_5':
        groups = [(f'{part}/config.json',) for part in ('acestep-v15-turbo','vae','Qwen3-Embedding-0.6B')]
        groups += [(f'{part}/*.safetensors', f'{part}/*.bin') for part in ('acestep-v15-turbo','vae','Qwen3-Embedding-0.6B')]
        groups += [('acestep-v15-turbo/silence_latent.pt',)]
    elif engine == 'stable_audio_open_small':
        groups = [('model_config.json','model_index.json')]
        if not (path/'model_index.json').is_file():
            groups.append(('*.safetensors','*.ckpt'))
        else:
            # The existing loader uses StableAudioPipeline, whose components must
            # be available locally. An arbitrary weight elsewhere is insufficient.
            try:
                index=json.loads((path/'model_index.json').read_text(encoding='utf-8'))
            except (ValueError,OSError): index={}
            required=('vae','transformer','text_encoder','projection_model','tokenizer','scheduler')
            if not isinstance(index,dict) or any(not isinstance(index.get(name),list)
                    or len(index[name]) != 2 or not all(index[name]) for name in required):
                groups.append(('valid StableAudioPipeline model_index components',))
            for name in ('vae','transformer','text_encoder','projection_model'):
                groups.extend([(f'{name}/config.json',),
                    (f'{name}/*.safetensors', f'{name}/*.bin')])
            groups.extend([('tokenizer/tokenizer_config.json',),
                ('tokenizer/spiece.model','tokenizer/tokenizer.json','tokenizer/vocab.json'),
                ('scheduler/scheduler_config.json',)])
    missing = []
    for alternatives in groups:
        found = False
        for pattern in alternatives:
            for file in path.glob(pattern):
                try:
                    if not file.is_file() or file.stat().st_size == 0: continue
                    # Vocabulary/tokenizer JSON can be large: presence only here.
                    if file.name in {'config.json','model_config.json','model_index.json',
                            'tokenizer_config.json','scheduler_config.json'}:
                        if file.stat().st_size > 1024*1024 or not isinstance(json.loads(file.read_text(encoding='utf-8')), dict): continue
                    found = True
                except (OSError, ValueError): continue
        if not found: missing.append(' or '.join(alternatives))
    result['missing_components'] = missing
    result['component_scope'] = 'Known loader layout only; content hashes, model deserialization and optional external caches remain unverified.'
    if missing:
        result.update(status='incomplete' if path.is_dir() else 'missing', present=False)
    return result


def dependency_status(engine: str, find_spec=None, *, distribution=None) -> dict:
    """Check module availability without importing CUDA frameworks or loading a model."""
    find_spec = find_spec or importlib.util.find_spec
    modules = ['numpy', 'soundfile']
    if not engine.startswith('procedural_'):
        modules += ['torch']
        if engine.startswith('qwen3_tts'): modules += ['qwen_tts']
        elif engine.startswith('chatterbox'): modules += ['chatterbox']
        elif engine == 'tangoflux': modules += ['tangoflux', 'diffusers', 'safetensors']
        elif engine == 'ace_step_1_5': modules += ['acestep']
        elif engine == 'stable_audio_open_small':
            modules += ['stable_audio_tools', 'diffusers', 'skimage', 'k_diffusion', 'jsonmerge',
                        'torchdiffeq', 'torchsde', 'dctorch', 'cleanfid', 'clip', 'prefigure']
    missing = []
    for name in modules:
        try: available = find_spec(name) is not None
        except (ImportError, ValueError): available = False
        if not available: missing.append(name)
    # Distribution metadata exposes incompatible pins even when find_spec succeeds.
    # Never import a framework or instantiate a model during status polling.
    distribution = distribution or importlib.metadata.distribution
    packages = ['numpy', 'soundfile']
    if not engine.startswith('procedural_'):
        packages += ['torch', 'torchaudio']
        if engine.startswith('qwen3_tts'): packages += ['qwen-tts']
        elif engine.startswith('chatterbox'): packages += ['chatterbox-tts']
        elif engine == 'tangoflux': packages += ['tangoflux']
        elif engine == 'stable_audio_open_small': packages += ['stable-audio-tools']
        elif engine == 'ace_step_1_5': packages += ['ace-step']
    conflicts = []
    versions = {}
    from packaging.requirements import Requirement, InvalidRequirement
    for name in packages:
        try:
            dist = distribution(name)
        except importlib.metadata.PackageNotFoundError:
            # ACE-Step can be installed as a source checkout without dist-info.
            if name != 'ace-step' and name not in missing:
                missing.append(name)
            continue
        versions[name] = dist.version
        for raw in dist.requires or []:
            try:
                req = Requirement(raw)
                if req.marker and not req.marker.evaluate({'extra': ''}):
                    continue
                installed = distribution(req.name).version
                if req.specifier and not req.specifier.contains(installed, prereleases=True):
                    conflicts.append(f'{name} requires {req}; installed {req.name}=={installed}')
            except importlib.metadata.PackageNotFoundError:
                if req.name not in missing:
                    missing.append(req.name)
            except (InvalidRequirement, ValueError) as exc:
                conflicts.append(f'{name}: invalid dependency metadata ({type(exc).__name__})')
    return {'status': 'incompatible_dependencies' if conflicts else ('missing_dependencies' if missing else 'available_not_import_tested'),
            'missing': sorted(missing), 'conflicts': sorted(conflicts), 'versions': versions,
            'scope': 'module and declared direct dependency checks; ABI/import and model load are separate checks'}


def known_checkpoint_security(versions: dict) -> dict:
    """Focused advisory check from metadata, never import/load Torch during polling."""
    from packaging.version import Version, InvalidVersion
    raw = next((v for k, v in versions.items() if k.lower() == 'torch'), None)
    issues = []
    try:
        version = Version(str(raw))
    except InvalidVersion:
        return {'status': 'unverified', 'advisories': [], 'scope': 'Torch version unavailable; no security clearance'}
    if version < Version('2.6.0'):
        issues.append('GHSA-53q9-r3pm-6pq6')
    if version < Version('2.10.0'):
        issues.append('GHSA-63cw-57p8-fm3p')
    if Version('2.14.0') <= version < Version('2.15.0'):
        issues.append('GHSA-v32g-mr63-3j83')
    return {'status': 'known_vulnerability' if issues else 'no_listed_advisory_match',
            'advisories': issues, 'torch_version': str(raw),
            'scope': 'Focused checkpoint-loader advisories reviewed 2026-12-10; not a complete vulnerability scan',
            'action': ('Use an engine-supported patched runtime before loading untrusted checkpoints; '
                       'weights_only=True and offline mode do not fix these vulnerabilities. '
                       'Do not bypass engine package constraints or automatically replace shared weights.') if issues else ''}


def engine_readiness(engine: str, spec: dict, models_root: Path, dependency_report: dict | None = None) -> dict:
    procedural = engine.startswith('procedural_')
    weights = {'status': 'not_required', 'present': True, 'integrity_verified': False} if procedural else inspect_engine_weights(engine, models_root / spec.get('local_subdir', spec.get('subdir', '')))
    deps = dependency_report if dependency_report is not None else dependency_status(engine)
    tier = spec.get('license_tier', 'unknown')
    license_status = ('restricted_non_commercial' if tier == 'non_commercial_research' else
                      'conditional_commercial_registration' if tier == 'commercial_indie' else
                      'permissive' if tier in {'apache_2_0', 'mit', 'cc0_procedural'} else 'unknown')
    problems = []
    if not weights['present']: problems.append('missing_or_incomplete_weights')
    if deps['missing']: problems.append('missing_dependencies')
    if deps.get('conflicts'): problems.append('incompatible_dependencies')
    security = ({'status': 'not_applicable', 'advisories': []} if procedural else
                known_checkpoint_security(deps.get('versions', {})))
    if security['advisories']: problems.append('known_dependency_security_vulnerability')
    if license_status != 'permissive': problems.append('license_conditions_require_review')
    return {'status': 'requires_attention' if problems else 'ready_for_load_check', 'issues': problems,
            'weights': weights, 'dependencies': deps, 'security': security,
            'license': {'status': license_status, 'tier': tier, 'gated_download': bool(spec.get('gated')),
                        'acceptance_verified': False},
            'model_load_verified': False}
