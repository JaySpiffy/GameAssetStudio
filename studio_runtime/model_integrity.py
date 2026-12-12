"""Explicit, read-only weight verification; the optional cache is not an authenticity proof."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

CACHE_MAX_AGE_S = 86400
CACHE_KIND = 'game-asset-studio-model-verification'


def _read_cache(path: Path | None, model: Path) -> tuple[dict, bool, list | None]:
    """Only our small, explicitly marked cache files may be replaced."""
    if path is None:
        return {}, False, None
    path = Path(path)
    if path.resolve() == model.resolve():
        raise ValueError('Verification cache must not be a model file')
    try:
        if path.is_symlink():
            return {}, False, None
        if not path.exists():
            return {}, path.suffix.lower() == '.json', None
        stat = path.stat()
        if not path.is_file() or stat.st_nlink != 1 or stat.st_size > 2 * 1024 * 1024:
            return {}, False, None
        identity = _identity(path)
        candidate = json.loads(path.read_text(encoding='utf-8'))
        if (candidate.get('kind') == CACHE_KIND and candidate.get('version') == 1
                and isinstance(candidate.get('entries'), dict)):
            return candidate['entries'], True, identity
    except (OSError, ValueError, AttributeError):
        pass
    return {}, False, None


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _identity(path: Path) -> list:
    stat = path.stat()
    return [str(path.resolve()), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_dev, stat.st_ino]


def verify_file(path: Path, expected_bytes: int = 0, sha256: str = '', *,
                cache_path: Path | None = None, rehash: bool = False) -> dict:
    """Never alter the weight. Rehash bypasses metadata caching for a fresh audit."""
    path = Path(path)
    cache, cache_writable, cache_identity = _read_cache(cache_path, path)
    expected = sha256.strip().lower()
    if expected and not re.fullmatch('[a-f0-9]{64}', expected):
        raise ValueError('Expected SHA-256 must contain 64 hexadecimal characters')
    result = {'file': str(path), 'cached': False}
    if not path.is_file():
        return {**result, 'status': 'missing'}
    before = _identity(path)
    if expected_bytes and before[1] != expected_bytes:
        return {**result, 'status': 'size_mismatch', 'bytes': before[1], 'expected_bytes': expected_bytes}
    if not expected:
        return {**result, 'status': 'size_only' if expected_bytes else 'unverified', 'bytes': before[1]}
    key = hashlib.sha256(json.dumps([before, expected, expected_bytes]).encode()).hexdigest()
    hit = cache.get(key)
    if not rehash and isinstance(hit, dict) and hit.get('sha256') == expected:
        checked = hit.get('checked_at')
        if isinstance(checked, (int, float)) and 0 <= time.time() - checked < CACHE_MAX_AGE_S and before == _identity(path):
            return {**result, 'status': 'verified', 'cached': True, 'sha256': expected}
    actual = hash_file(path)
    if before != _identity(path):
        return {**result, 'status': 'changed_during_verification'}
    if actual != expected:
        return {**result, 'status': 'checksum_mismatch', 'sha256': actual, 'expected_sha256': expected}
    if cache_path and cache_writable:
        cache_path = Path(cache_path)
        cache[key] = {'sha256': actual, 'checked_at': time.time()}
        # Bounded and atomic; concurrent writers can lose cache hits, never weight data.
        cache = {k:v for k,v in cache.items() if isinstance(v, dict) and isinstance(v.get('checked_at'), (float,int))
                 and 0 <= time.time()-v['checked_at'] < CACHE_MAX_AGE_S}
        cache = dict(sorted(cache.items(), key=lambda item:item[1]['checked_at'])[-2048:])
        temp = None
        try:
            if cache_path.resolve() == path.resolve():
                raise ValueError('Verification cache must not be a model file')
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=cache_path.parent, delete=False) as stream:
                temp = Path(stream.name)
                json.dump({'kind':CACHE_KIND, 'version':1, 'entries':cache}, stream)
            if cache_identity is None:
                # A different process may have created a weight or other file here.
                os.link(temp, cache_path)
            elif cache_path.exists() and _identity(cache_path) == cache_identity and not cache_path.is_symlink():
                os.replace(temp, cache_path)
        except OSError:
            pass  # Read-only cache locations do not invalidate a successful verification.
        finally:
            if temp:
                temp.unlink(missing_ok=True)
    return {**result, 'status': 'verified', 'sha256': actual}
