"""Pin style settings at admission, so queued work survives profile edits/restarts."""
from __future__ import annotations
import copy
import hashlib
import json
from pathlib import Path


def pin_manifest_profiles(manifest: dict, manifest_dir: Path, profiles_root: Path) -> bool:
    changed = False
    entries = [manifest.get('defaults', {}), manifest.get('animDefaults', {})]
    for group in ('stills', 'fusions', 'animations'):
        entries.extend(x for x in manifest.get(group, []) if isinstance(x, dict))
    cache = {}
    for entry in entries:
        value = entry.get('profile')
        if not value or isinstance(entry.get('profileSnapshot'), dict):
            continue
        path = Path(value)
        path = (path if path.is_absolute() else manifest_dir / path).resolve()
        if path not in cache:
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError) as exc:
                raise ValueError(f'Style profile {path.name} is missing or unreadable; save it again before queueing') from exc
            if not isinstance(data, dict):
                raise ValueError(f'Style profile {path.name} must be a JSON object')
            cache[path] = data
        entry['profileSnapshot'] = copy.deepcopy(cache[path])
        entry['profileSnapshotSha256'] = hashlib.sha256(json.dumps(cache[path], sort_keys=True).encode()).hexdigest()
        changed = True
    return changed
