"""Job-scoped model records from completed Comfy graphs. No image prompts or host paths."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
import json
from pathlib import Path
from urllib.parse import unquote

from studio_runtime import model_integrity

_active = ContextVar("model_ledger", default=None)
_FOLDERS = {
    "unet_name": ("diffusion_models", "unet"), "ckpt_name": ("checkpoints",),
    "clip_name": ("text_encoders", "clip"), "vae_name": ("vae",),
    "lora_name": ("loras",), "clip_vision_name": ("clip_vision",),
    "control_net_name": ("controlnet",), "model_patch_name": ("model_patches",),
    "onnx": ("birefnet",),
}
_PINS = {unquote(url.split("/")[-1]): (url, *values)
         for url, values in model_integrity._MODEL_PINS.items()}


@contextmanager
def collecting():
    token = _active.set({})
    try:
        yield
    finally:
        _active.reset(token)


def capture(history, prompt_id):
    records = _active.get()
    prompt = history.get("prompt")
    if records is None or not isinstance(prompt, list) or len(prompt) < 3:
        return
    graph = prompt[2]
    if not isinstance(graph, dict):
        return
    pending = list(history.get("outputs") or {})
    seen = set()
    while pending:
        node_id = str(pending.pop())
        if node_id in seen:
            continue
        seen.add(node_id)
        node = graph.get(node_id) or {}
        for slot, value in node.get("inputs", {}).items():
            if isinstance(value, list) and len(value) == 2 and str(value[0]) in graph:
                pending.append(value[0])
            if isinstance(value, str) and (slot in _FOLDERS or "loader" in node.get("class_type", "").lower()):
                if value.lower().endswith((".safetensors", ".gguf", ".ckpt", ".pt", ".pth", ".onnx", ".bin")):
                    if slot == "name" and node.get("class_type") == "ModelPatchLoader":
                        slot = "model_patch_name"
                    key = (slot, value.replace("\\", "/"))
                    records.setdefault(key, set()).add(str(prompt_id))


@lru_cache(maxsize=128)
def _hash(path, identity):
    digest = model_integrity.hash_file(path)
    return digest if _stat(path) == identity else None


def _stat(path):
    st = path.stat()
    return st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino


def _declared_license(name):
    """README family declarations only, restricted to known catalog files."""
    if name not in _PINS:
        return None
    if name == "BiRefNet-general-epoch_244.onnx":
        return "MIT"
    if "/MiniMax-H3/" in _PINS[name][0]:
        # Includes the H3-specific encoder, VAEs and turbo LoRA.
        return "MiniMax H3 Community License"
    if name in {"flux-2-klein-4b.safetensors", "flux2-vae.safetensors", "qwen_3_4b.safetensors"}:
        return "Apache-2.0"
    if name.lower().startswith(("wan", "umt5", "qwen_image", "qwen-image", "qwen_2.5_vl")):
        return "Apache-2.0"
    return None


def describe(root, slot, relative, ids):
    name = Path(relative).name
    url, rev, expected = _PINS.get(name, (None, None, None))
    digest = None
    observations = []
    for folder in _FOLDERS.get(slot, ()):
        try:
            file = (root / folder / relative).resolve()
            if file.is_relative_to(root.resolve()) and file.is_file():
                identity = _stat(file)
                digest = _hash(file, identity)
                if not digest or (expected and digest != expected):
                    # A second read is diagnostic only. Never upgrade a conflicting receipt.
                    retry = model_integrity.hash_file(file)
                    observations = [digest, retry]
                    if _stat(file) != identity or retry != digest:
                        digest = None
                break
        except (OSError, ValueError):
            continue
    status = "unverified"
    if digest:
        status = "unlisted" if not expected else ("matched" if digest == expected else "mismatch")
    if observations and not digest:
        status = "unstable"
    licence = _declared_license(name) if status not in ("mismatch", "unstable") else None
    return {**({"observed_sha256": observations} if observations else {}), "file": name, "loader_input": slot, "prompt_ids": sorted(ids),
            "sha256": digest, "verification": status, "catalog_sha256": expected,
            "catalog_revision": rev, "catalog_url": url.replace("/main/", f"/{rev}/") if url else None,
            "license_scope": "model family" if licence else None,
            "declared_license": licence, "license_source": "Studio README" if licence else None}


def report(root, cutout_provider=None):
    records = dict(_active.get() or {})
    if cutout_provider:
        records["onnx", "BiRefNet-general-epoch_244.onnx"] = set()
    return {"scope": "batch", "source": "completed graph ancestors and cutout provider",
            "hash_source": "local model files at summary time, not a remote worker attestation",
            "models": [describe(root, slot, path, ids) for (slot, path), ids in sorted(records.items())]}


def for_export(job_dir):
    try:
        data = json.loads((job_dir / "batch_summary.json").read_text(encoding="utf-8-sig"))
        ledger = data.get("model_ledger")
        if isinstance(ledger, dict) and (ledger.get("models") or ledger.get("lineage")):
            return ledger
    except (ValueError, OSError):
        pass
    return {"scope": "batch", "source": "unavailable", "models": []}


def with_edits(job, asset_id, ledger, target_type=None):
    """Follow the active undo cursor. Exclude redo branches and internal receipt payloads."""
    from studio_runtime import refinement
    kind = target_type or ("job_animation" if asset_id.startswith("anim:") else "job_still")
    path = job / "_originals" / refinement._backup_key(kind, asset_id) / "h" / "history.json"
    if not path.is_file():
        return ledger
    try:
        history = json.loads(path.read_text(encoding="utf-8-sig"))
        versions = history["versions"][:int(history["cursor"])+1]
    except (ValueError, KeyError, TypeError, OSError):
        return dict(ledger, history_incomplete=True)
    chain = list(ledger.get("lineage", []))
    for v in versions:
        details = v.get("details") or {}
        fields = ("before_rgba_sha256","after_rgba_sha256","ops","region","frame_index",
                  "apply_all_frames","canvas_replacement","labels")
        chain.append(dict(job_id=job.name, asset_id=asset_id, action=v.get("action"),
                          operation_id=v.get("operation_id"), version=v.get("version_id"), snapshot_sha256=v.get("sha256"),
                          **{k:details[k] for k in fields if k in details}))
    return dict(ledger, lineage=chain)


def duplicate_parent(job, project_id, filename, image, output, options):
    """Only attribute exact pixel copies with one same-project source."""
    from PIL import Image
    from studio_runtime import refinement
    if not project_id or not filename or Path(filename).name != filename or not filename.lower().endswith(".png"):
        return None
    digest = refinement._hash_rgba_image(image)
    found = []
    for parent in job.parent.iterdir():
        candidate = parent / filename
        if parent == job or not candidate.is_file() or candidate.resolve().parent != parent or parent.is_symlink():
            continue
        try:
            data = json.loads((parent/"manifest.json").read_text(encoding="utf-8-sig"))
            if (data.get("projectId") or data.get("project_id")) != project_id:
                continue
            with Image.open(candidate) as src:
                if src.size != image.size or refinement._hash_rgba_image(src) != digest:
                    continue
            item_id, _ = refinement._find_job_still_file(parent,filename)
            found.append((parent,item_id))
        except (ValueError,OSError,AttributeError):
            continue
    if len(found) != 1:
        return None
    parent,item_id = found[0]
    ledger = with_edits(parent,item_id,for_export(parent))
    with Image.open(output) as result:
        after = refinement._hash_rgba_image(result)
    link = dict(action="duplicate_import",parent_job_id=parent.name,parent_item=item_id,
                file=filename,job_id=job.name,before_rgba_sha256=digest,after_rgba_sha256=after,options=options)
    return dict(ledger, lineage=[*ledger.get("lineage",[]),link], parent_job_id=parent.name)


def record_anchor(folder, job, file):
    """Freeze the active source revision when conditioning starts, before later edits or undo."""
    from studio_runtime import refinement
    from hashlib import sha256
    path = folder / "anchor_receipt.json"
    if path.exists() or file.parent.resolve() != job.resolve():
        return
    aid, _ = refinement._find_job_still_file(job, file.name)
    receipt = dict(job_id=job.name, file=file.name, sha256=sha256(file.read_bytes()).hexdigest(),
                   model_ledger=with_edits(job, aid, for_export(job)))
    path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")


def directional(kit, jobs_root, kit_dir=None):
    """Retain all stage receipts, including the earlier generation when one view is replaced."""
    from studio_runtime import refinement
    root = Path(jobs_root).resolve()
    source = kit.get("source_job_id")
    filename = kit.get("source_file")
    chain, models, missing, producers = [], [], [], {}
    jobs = list(dict.fromkeys(filter(None, [source, *(kit.get("generation_jobs") or [])])))
    for job in jobs:
        folder = (root / job).resolve()
        if folder.parent != root or folder.name != job:
            missing.append(str(job))
            continue
        phases = ["batch_summary"] if job == source else ["summary_turnaround", "summary_reroll", "batch_summary"]
        found = False
        anchor = folder / "anchor_receipt.json"
        if job != source and anchor.is_file():
            try:
                receipt = json.loads(anchor.read_text(encoding="utf-8"))
                entry = receipt.pop("model_ledger")
                if receipt["job_id"] != source or receipt["file"] != filename:
                    raise ValueError("wrong anchor")
                receipt["edits"] = entry.get("lineage", [])
                receipt["model_indices"] = []
                for row in entry.get("models", []):
                    if row not in models:
                        models.append(row)
                    receipt["model_indices"].append(models.index(row))
                if not receipt["model_indices"] or entry.get("history_incomplete"):
                    missing.append(job+"/anchor")
                chain.append(dict(stage="conditioning", generation_job=job, **receipt))
            except (ValueError, KeyError, OSError, TypeError, AttributeError):
                missing.append(job+"/anchor")
        for phase in phases:
            try:
                data = json.loads((folder/(phase+".json")).read_text(encoding="utf-8-sig"))
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                missing.append(job+"/"+phase)
                continue
            outputs = [r["name"] for k in ("animations","fusions") for r in data.get(k, []) if r.get("name")]
            ledger = data.get("model_ledger") or {}
            if not ledger.get("models") and not outputs and job != source:
                continue
            found = True
            if job == source and filename:
                try:
                    aid, _ = refinement._find_job_still_file(folder, filename)
                    ledger = with_edits(folder, aid, ledger)
                except (OSError, ValueError):
                    missing.append(job+"/anchor")
                outputs = [filename]
            if not ledger.get("models") or ledger.get("history_incomplete"):
                missing.append(job+"/"+phase)
            indices = []
            for row in ledger.get("models", []):
                if row not in models:
                    models.append(row)
                indices.append(models.index(row))
            chain.append(dict(job_id=job, stage="anchor" if job == source else phase,
                              outputs=outputs, model_indices=indices, edits=ledger.get("lineage", [])))
            producers.update({name: job for name in outputs})
        if not found:
            missing.append(job)
    if kit_dir:
        for key, field, target in (("directions","direction","directional_direction"),
                                   ("clips","clip_name","directional_clip")):
            for item in kit.get(key, []):
                name = item[field]
                history = with_edits(kit_dir, name, {}, target)
                if history.get("history_incomplete"):
                    missing.append(target+"/"+name)
                if history.get("lineage"):
                    chain.append(dict(stage=target, asset_id=name, edits=history["lineage"]))
    return dict(scope="directional_character", source="anchor, turnaround and clip batches",
                parent_id=source, source_file=filename, source_jobs=jobs, lineage=chain,
                component_jobs=producers, models=models, missing_receipts=missing)


def derived(kind, parent, jobs_root, items):
    """Preserve parent identity even when no generation or local receipt exists."""
    parent_id = parent.get("source_id") or parent.get("id")
    kit = parent.get("kit") or parent
    sources = set(kit.get("generation_jobs") or [])
    component_jobs = {c["id"]: c["produced_by"] for c in kit.get("components", [])
                      if c.get("id") in items and c.get("produced_by")}
    if component_jobs and set(component_jobs) == set(items):
        sources = set(component_jobs.values())
    if parent.get("source_job_id"):
        sources.add(parent["source_job_id"])
    if str(parent.get("target_type", "")).startswith("job_"):
        sources.add(parent_id)
    root = Path(jobs_root).resolve()
    jobs, missing, models = [], [], []
    for job in sorted(str(j) for j in sources if j):
        path = (root / job).resolve()
        if path.parent != root or path.name != job:
            continue
        jobs.append(job)
        records = for_export(path).get("models", [])
        if not records:
            missing.append(job)
        for record in records:
            if record not in models:
                models.append(record)
    return {"scope": kind, "source": "parent asset and generation batches", "parent_id": parent_id,
            "parent_type": parent.get("target_type", kind), "items": sorted(set(items)),
            "source_jobs": jobs, "component_jobs": component_jobs,
            "missing_receipts": missing, "models": models}


@contextmanager
def observe_weight_load(folder):
    """Watch checkpoint opens during the isolated audio worker's model initialization.

    safetensors uses native memory maps, so Python open() hooks miss it. Do not
    label the whole installation as executed if observation is unavailable.
    """
    import ctypes
    import os
    import struct
    import sys
    from studio_runtime.audio_readiness import WEIGHT_SUFFIXES

    folder = Path(folder).resolve()
    fd, watch, observed = -1, {}, []
    try:
        if sys.platform.startswith("linux"):
            libc = ctypes.CDLL(None)
            fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
            if fd >= 0:
                for path in folder.rglob("*"):
                    if (path.suffix.lower() in WEIGHT_SUFFIXES and ".cache" not in path.parts
                            and path.is_file() and path.resolve().is_relative_to(folder)):
                        wd = libc.inotify_add_watch(fd, os.fsencode(path), 0x20)  # IN_OPEN
                        if wd >= 0:
                            watch[wd] = (path, _stat(path))
        yield observed
        if fd >= 0:
            seen = set()
            while True:
                try:
                    data = os.read(fd, 65536)
                except BlockingIOError:
                    break
                if not data:
                    break
                pos = 0
                while pos < len(data):
                    wd, mask, _, length = struct.unpack_from("iIII", data, pos)
                    pos += 16+length
                    if wd in watch and mask & 0x20:
                        seen.add(wd)
            for wd in sorted(seen):
                path, identity = watch[wd]
                digest = _hash(path, identity)
                if digest:
                    observed.append(dict(file=path.relative_to(folder).as_posix(), sha256=digest,
                                         verification="opened_during_engine_init"))
    finally:
        if fd >= 0:
            os.close(fd)


def audio_receipt(kit, takes, root=None):
    """Inventory installed files at export. This cannot prove that every file was loaded."""
    import re
    from scripts.download_audio_models import MODEL_SPECS
    from studio_runtime.audio_readiness import WEIGHT_SUFFIXES
    from studio_runtime.audio_kit import ENGINE_LICENSE_TIERS

    root = Path(root or Path(__file__).resolve().parents[1] / "models/audio").resolve()
    per_take = []
    for t in takes:
        engine = t.get("actual_engine") or t.get("engine") or kit.get("engine") or "unknown"
        weights = t.get("executed_weights") or []
        per_take.append(dict(id=t.get("take_id"), engine=engine, seed=t.get("seed"), weights=weights,
                             declared_license="MIT" if engine=="ace_step_1_5" else None,
                             execution="worker" if t.get("actual_engine") else "recorded_engine_only"))
    engines = sorted({t["engine"] for t in per_take})
    rows, absent, builtin = [], [], []
    for engine in engines:
        if ENGINE_LICENSE_TIERS.get(engine, {}).get("license_tier") == "cc0_procedural":
            builtin.append(engine)
            continue
        spec = MODEL_SPECS.get(engine)
        if not spec:
            absent.append(engine)
            continue
        folder = (root / spec["subdir"]).resolve()
        first = len(rows)
        if folder.is_relative_to(root):
            for file in sorted(folder.rglob("*")):
                rel = file.relative_to(folder)
                if (".cache" in rel.parts or file.suffix.lower() not in WEIGHT_SUFFIXES
                        or not file.is_file() or not file.resolve().is_relative_to(folder)):
                    continue
                sidecar = folder / ".cache/huggingface/download" / (str(rel)+".metadata")
                rev = None
                if sidecar.is_file() and sidecar.resolve().is_relative_to(folder):
                    value = sidecar.read_text(encoding="utf8", errors="replace").partition("\n")[0].strip()
                    if re.fullmatch("[0-9a-f]{40}", value):
                        rev = value
                digest = _hash(file, _stat(file))
                rows.append({"engine":engine, "file":rel.as_posix(), "sha256":digest,
                             "catalog_revision":rev, "catalog_repo":spec["repo_id"],
                             "verification":"installed_only" if digest else "unverified",
                             "license_tier":spec["license_tier"], "license_note":spec["license_note"]})
        if len(rows) == first:
            absent.append(engine)
    for take in per_take:
        if take["engine"] in builtin:
            take["declared_license"] = "CC0"
        for observed in take["weights"]:
            key = take["engine"], observed["file"], observed["sha256"]
            row = next((r for r in rows if (r["engine"],r["file"],r["sha256"]) == key), None)
            if row:
                row["verification"] = observed["verification"]
                row.setdefault("take_ids",[]).append(take["id"])
            else:
                rows.append(dict(observed, engine=take["engine"], take_ids=[take["id"]],
                                 matches_installation=False, declared_license=take["declared_license"]))
    procedural = bool(engines) and engines == builtin
    return {"scope":"installed audio weights at export", "parent_id":kit["id"], "engines":engines,
            "takes":per_take,
            "models":rows, "missing_receipts":absent, "cc0_procedural":builtin, "no_weights":procedural,
            "declared_license":"CC0" if procedural else ("MIT" if engines == ["ace_step_1_5"] else None)}
