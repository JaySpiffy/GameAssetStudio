"""Bounded runtime identity, local-storage preflight and actionable error summaries."""
from __future__ import annotations

import base64
import hashlib
from pathlib import Path
import re
import time
import uuid
import struct
import zlib

import aiohttp

RELEASE_VERSION = "1.3.2"
ROOT = Path(__file__).resolve().parents[1]


async def audio_service_status(session, url: str) -> dict:
    """Advisory only: an unreachable service cannot establish missing weights."""
    status = 'unavailable'
    if session is not None:
        try:
            async with session.get(url.rstrip('/') + '/status', timeout=aiohttp.ClientTimeout(total=2.5)) as response:
                if response.status == 200:
                    data = await response.json()
                    if isinstance(data, dict) and isinstance(data.get('engines'), dict):
                        for engine in data['engines'].values():
                            if isinstance(engine, dict):
                                engine.setdefault('readiness', {'status': 'unknown', 'reason': 'Older audio service; detailed checks unavailable'})
                        return {**data, 'reachable': True, 'service_status': 'available'}
                    status = 'invalid_response'
                else:
                    status = 'http_error'
        except (aiohttp.ClientError, TimeoutError, ValueError):
            pass
    return {'reachable': False, 'service_status': status, 'engines': {},
            'readiness': {'status': 'unknown', 'weights': 'unknown', 'dependencies': 'unknown',
                          'reason': 'Check the isolated studio-audio service and its mounts; unavailable does not mean uninstalled'}}


def build_identity(root: Path = ROOT) -> dict:
    # Works in Docker bind mounts without a usable .git directory. Includes dirty edits.
    digest = hashlib.sha256()
    for folder in ("scripts", "studio_runtime", "studio_ui", "studio_mcp", "studio_audio"):
        for path in sorted((root / folder).glob("*.py")):
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(path.read_bytes())
    return {"release_version": RELEASE_VERSION, "source_digest": digest.hexdigest()[:16]}


from studio_runtime.log_summary import _redact_log_line, error_summary, readable_log_tail


def model_role_checks(models_root: Path, manifest: dict) -> list[dict]:
    """Check stock local Qwen/Wan roles before enqueue; custom video workflows validate themselves."""
    def names(*folders):
        return [p.name.lower() for folder in folders for p in (models_root / folder).rglob("*")
                if p.is_file() and p.suffix.lower() in (".safetensors", ".gguf", ".pt")]
    diffusion = names("diffusion_models", "unet")
    encoders = names("text_encoders", "clip")
    vaes = names("vae")
    roles = {}
    if manifest.get("stills") or manifest.get("fusions"):
        roles["still_diffusion"] = any("qwen" in n or "klein" in n for n in diffusion)
        roles["still_text_encoder"] = any("qwen_2.5_vl" in n or "qwen_3" in n or "qwen3" in n for n in encoders)
        roles["still_vae"] = any(("vae" in n and ("qwen" in n or "flux" in n)) or n == "ae.safetensors" for n in vaes)
    for anim in manifest.get("animations") or []:
        backend = anim.get("videoBackend") or (manifest.get("animDefaults") or {}).get("videoBackend") or "wan2.2"
        if backend == "wan2.2":
            roles.update({"wan_high": any("wan" in n and "high" in n for n in diffusion),
                          "wan_low": any("wan" in n and "low" in n for n in diffusion),
                          "wan_text_encoder": any("umt5" in n for n in encoders),
                          "wan_vae": any("wan" in n and "vae" in n for n in vaes)})
    return [{"check": name, "ok": ok, "blocking": False, "message": f"Suggested stock model role (custom workflows may differ): {name}. Install the matching preset or check the shared model mount."}
            for name, ok in roles.items()]


async def local_preflight(session, comfy_url: str, output_root: Path, input_root: Path,
                          models_root: Path, *, busy=False, previous=None, manifest=None) -> dict:
    """Prove ComfyUI sees Studio's actual input/output bytes, without GPU inference."""
    checks = []
    transient = set()
    identity = [comfy_url, str(output_root.resolve()), str(input_root.resolve())]
    def add(name, ok, message):
        checks.append({"check": name, "ok": bool(ok), "message": message})
    add("model_volume", models_root.is_dir() and any(models_root.glob("*/*")),
        "Mount the shared models directory in Studio; then check the selected workflow's model readiness.")
    # Custom or remote workflows need not expose local weights to this process.
    checks[-1]['blocking'] = False
    try:
        async with session.get(f"{comfy_url}/queue", timeout=aiohttp.ClientTimeout(total=4)) as resp:
            add("comfy_connection", resp.status == 200, "ComfyUI /queue must respond successfully.")
    except TimeoutError:
        transient.add('comfy_connection')
        add('comfy_connection', False, 'ComfyUI queue probe timed out; the engine may be busy.')
    except aiohttp.ClientError:
        add("comfy_connection", False, "ComfyUI is unreachable; check COMFYUI_URL and the running service.")
    # /view serves a PNG without executing a workflow. Unique bytes defeat stale/proxy responses.
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aD1sAAAAASUVORK5CYII=")
    payload = b"tEXt" + b"probe\x00" + uuid.uuid4().hex.encode("ascii")
    chunk = struct.pack(">I", len(payload)-4) + payload + struct.pack(">I", zlib.crc32(payload) & 0xffffffff)
    png = png[:-12] + chunk + png[-12:]
    for kind, root in (("output", output_root), ("input", input_root)):
        path = root / f"studio_preflight_{uuid.uuid4().hex}.png"
        try:
            root.mkdir(parents=True, exist_ok=True)
            path.write_bytes(png)
            async with session.get(f"{comfy_url}/view", params={"filename": path.name, "type": kind},
                                   timeout=aiohttp.ClientTimeout(total=4)) as resp:
                ok = resp.status == 200 and await resp.read() == png
            add(f"shared_{kind}", ok, f"Studio and ComfyUI must share the same {kind} directory; check both mounts.")
        except TimeoutError:
            transient.add('shared_'+kind)
            add('shared_'+kind, False, 'ComfyUI storage probe timed out while awaiting the engine.')
        except (OSError, aiohttp.ClientError):
            add(f"shared_{kind}", False, f"Cannot verify shared {kind}; check permissions, mounts and ComfyUI URL.")
        finally:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                add(f"cleanup_{kind}", False, "Unable to remove the temporary preflight PNG; check directory permissions.")
    # A successful byte-for-byte /view probe is fresh connection evidence even
    # when /queue was starved by model loading. Never relabel a refused connection.
    reachable = any(c['ok'] and c['check'].startswith('shared_') for c in checks)
    prior = previous or {}
    cached_busy = (busy and prior.get('ok') and prior.get('identity') == identity
                   and 0 <= time.time()-prior.get('checked_at', 0) < 300)
    for check in checks:
        if check['check'] in transient:
            check['status'] = 'unknown'
        if check['check'] in transient and ((reachable and check['check']=='comfy_connection') or cached_busy):
            check.update(ok=True, status='deferred', deferred=True, message=(
                'Busy engine: admitted to FIFO using a successful storage probe.' if reachable and check['check']=='comfy_connection'
                else 'Busy live worker: recent storage verification retained for FIFO admission; execution still validates the engine.'))
    if manifest is not None:
        checks.extend(model_role_checks(models_root, manifest))
    return {"ok": all(c["ok"] for c in checks if c.get('blocking', True)), "identity": identity, "checked_at": time.time(), "checks": checks,
            "scope": "local ComfyUI storage and connection; model compatibility is workflow-specific"}
