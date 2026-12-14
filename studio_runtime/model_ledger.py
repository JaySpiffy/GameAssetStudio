"""Job-scoped model records from completed Comfy graphs. No image prompts or host paths."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
import json
from pathlib import Path
from urllib.parse import unquote

from studio_runtime import model_integrity

_active = ContextVar("model_ledger", default=None)
_sampling = ContextVar("sampling", default=None)


def sampler(graph):
    steps = [node["inputs"]["steps"] for node in graph.values()
             if node.get("class_type") == "KSampler"]
    adapters = sorted({node["inputs"]["lora_name"] for node in graph.values()
                       if node.get("inputs", {}).get("lora_name")})
    return dict(steps=steps[0] if len(steps)==1 else steps, adapters=adapters)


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
    samples = _sampling.set({})
    try:
        yield
    finally:
        _sampling.reset(samples)
        _active.reset(token)


def capture(history, prompt_id):
    records = _active.get()
    prompt = history.get("prompt")
    if records is None or not isinstance(prompt, list) or len(prompt) < 3:
        return
    graph = prompt[2]
    if not isinstance(graph, dict):
        return
    if _sampling.get() is not None:
        _sampling.get()[str(prompt_id)] = dict(prompt_id=str(prompt_id), **sampler(graph))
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
    physical = {}
    for folder in _FOLDERS.get(slot, ()):
        try:
            file = (root / folder / relative).resolve()
            if file.is_relative_to(root.resolve()) and file.is_file():
                identity = _stat(file)
                physical = dict(relative_file=file.relative_to(root.resolve()).as_posix(),
                                size_bytes=identity[0], mtime_ns=identity[1])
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
    return {**physical, **({"observed_sha256": observations} if observations else {}), "file": name, "loader_input": slot, "prompt_ids": sorted(ids),
            "sha256": digest, "verification": status, "catalog_sha256": expected,
            "catalog_revision": rev, "catalog_url": url.replace("/main/", f"/{rev}/") if url else None,
            "license_scope": "model family" if licence else None,
            "declared_license": licence, "license_source": "Studio README" if licence else None}


def report(root, cutout_provider=None):
    records = dict(_active.get() or {})
    if cutout_provider:
        records["onnx", "BiRefNet-general-epoch_244.onnx"] = set()
    return {"scope": "batch", "source": "completed graph ancestors and cutout provider",
            "sampling": list((_sampling.get() or {}).values()),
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


def import_cells(root,project,images,sources,order):
    """Verify links on raw pixels before cleanup, keeping provenance in playback order."""
    from hashlib import sha256
    from PIL import Image
    from studio_runtime import refinement
    if sources is None:
        sources = [None]*len(images)
    if not isinstance(sources,list) or len(images)!=len(sources):
        raise ValueError("cell_sources needs one Studio parent or null per input cell")
    models, rows, missing = [], [], []
    for i in order if order is not None else range(len(images)):
        image,src=images[i],sources[i]
        pixel_hash=refinement._hash_rgba_image(image)
        row=dict(cell=len(rows),input_index=i,rgba_sha256=pixel_hash)
        rows.append(row)
        if src is None:
            row.update(status="unverified_external",human_review_required=True)
            missing.append(i)
            continue
        if not isinstance(src,dict):
            raise ValueError("Invalid cell source")
        job_id,file=src.get("job_id"),src.get("file")
        if not all(isinstance(s,str) and s and Path(s).name==s for s in (job_id,file)):
            raise ValueError("Invalid Studio parent")
        job=(root/job_id).resolve()
        path=(job/file).resolve()
        if job.parent!=root.resolve() or path.parent!=job or not file.lower().endswith(".png"):
            raise ValueError("Invalid Studio source path")
        manifest=json.loads((job/"manifest.json").read_text(encoding="utf-8-sig"))
        if (manifest.get("projectId") or manifest.get("project_id") or "") != (project or ""):
            raise ValueError("Choose a parent in the same project")
        asset,_=refinement._find_job_still_file(job,file)
        if src.get("asset_id") and src["asset_id"]!=asset:
            raise ValueError("Parent asset and file disagree")
        with Image.open(path) as original:
            if image.size!=original.size or refinement._hash_rgba_image(original)!=pixel_hash:
                raise ValueError("Imported cell does not match its Studio parent")
        parent=with_edits(job,asset,for_export(job))
        if not parent.get("models") or parent.get("history_incomplete") or parent.get("missing_receipts"):
            missing.append(i)
        row.update(job_id=job_id, asset_id=asset, file=file, status="linked",
                   sha256=sha256(path.read_bytes()).hexdigest(), model_ledger=parent, **job_review(job,asset))
        for model in parent.get("models",[]):
            if model not in models:
                models.append(model)
    return dict(scope="sheet_import",cell_sources=rows,models=models,missing_receipts=missing,
                lineage=[dict(action="import_cells",count=len(rows))])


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


def _seal(record):
    from hashlib import sha256
    return sha256(json.dumps(record, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def freeze_parent(src, jobs_root, folder):
    """Freeze input bytes and all earlier receipts. Never resolve a mutable parent on export."""
    hashes = {p.relative_to(folder).as_posix(): model_integrity.hash_file(p)
              for p in sorted((folder / "assets").rglob("*.png"))
              if p.is_file() and p.resolve().is_relative_to(folder.resolve())}
    data = dict(kit_id=src["id"], source_hashes=hashes,
                ledger=directional(src, jobs_root, folder))
    return dict(data, receipt_sha256=_seal(data))


def directional(kit, jobs_root, kit_dir=None):
    """Retain all stage receipts, including the earlier generation when one view is replaced."""
    from studio_runtime import refinement
    root = Path(jobs_root).resolve()
    source = kit.get("source_job_id")
    filename = kit.get("source_file")
    chain, models, missing, producers = [], [], [], {}
    ancestors = []
    if kit.get("cloned_from"):
        snap = dict(kit.get("parent_receipt") or {})
        seal = snap.pop("receipt_sha256", None)
        if not (snap.get("kit_id") == kit["cloned_from"] and seal == _seal(snap)
                and snap.get("source_hashes") and isinstance(snap.get("ledger"), dict)):
            missing.append("missing or changed clone receipt")
        else:
            parent = snap["ledger"]
            ancestors = list(parent.get("source_jobs", []))
            models.extend(parent.get("models", []))
            missing.extend(parent.get("missing_receipts", []))
            if not models or parent.get("history_incomplete"):
                missing.append("incomplete clone source")
            chain.extend(parent.get("lineage", []))
            producers.update(parent.get("component_jobs", {}))
            chain.append(dict(stage="clone", parent_kit=snap["kit_id"], source_hashes=snap["source_hashes"],
                              receipt_sha256=seal, edits=kit.get("clone_params", {})))
        # The parent includes the original still. Re-reading it could rewrite history.
        source = None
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
        operation = folder/"view_operation.json"
        if job != source and operation.is_file():
            try:
                details = json.loads(operation.read_text(encoding="utf8"))
                kind = details["operation"]
                if not details["directions"] or not details["anchor_sha256"]:
                    raise ValueError("Incomplete view receipt")
                chain.append(dict(stage=kind,job_id=job,**details))
                found = kind in ("planar_overhead_relight","pure_mirror") and anchor.is_file()
            except (ValueError, OSError, KeyError, TypeError):
                missing.append(job+"/view_operation")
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
                parent_id=kit.get("cloned_from") or source, source_file=filename,
                source_jobs=list(dict.fromkeys(ancestors + jobs)), lineage=chain,
                component_jobs=producers, models=models, missing_receipts=missing)


def review_evidence(source):
    """An approval applies to this revision only. Keep earlier holds and QA diagnostics."""
    state = source.get("review_state") or "pending"
    flags = set()
    held = state != "approved"
    def visit(row, inherited=False):
        nonlocal held
        if isinstance(row, list):
            for child in row:
                visit(child, inherited)
        if not isinstance(row, dict):
            return
        # A human decision on the derivative cannot clear a parent or
        # individual source-cell hold, even if the link has no state field.
        if ("review_state" in row and row["review_state"] != "approved") or (
                row.get("human_review_required") and (inherited or row is source or state != "approved")):
            held = True
        for flag in row.get("qa_flags") or []:
            if isinstance(flag, str):
                flags.add(flag)
        for name, child in row.items():
            visit(child, inherited or name in {
                "parent", "source_review", "lineage", "parents", "cell_sources", "model_ledger"})
    visit(source)
    return dict(review_state=state, human_review_required=held, qa_flags=sorted(flags))


def job_review(job, asset):
    def record(file):
        try:
            return json.loads((job/file).read_text(encoding="utf-8-sig"))["assets"][asset]
        except (OSError, ValueError, TypeError, KeyError):
            return {}
    return review_evidence(dict(review_state=record("review.json").get("state","pending"),
                                qa=record("qa_report.json"), parent=for_export(job)))


def material_review(ctx):
    if ctx["target_type"].startswith("job_"):
        return job_review(ctx["root_dir"],ctx["item_id"])
    kit = ctx.get("kit") or {}
    component = next((c for c in kit.get("components",[]) if c["id"]==ctx["item_id"]),kit)
    return review_evidence(component)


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
    parents = []
    for job in sorted(str(j) for j in sources if j):
        path = (root / job).resolve()
        if path.parent != root or path.name != job:
            continue
        jobs.append(job)
        ledger = for_export(path)
        records = ledger.get("models", [])
        parents.append({k:ledger[k] for k in ("lineage","history_incomplete","missing_receipts","cell_sources",
                                               "source_review","human_review_required","qa_flags") if k in ledger})
        if ledger.get("history_incomplete") or ledger.get("missing_receipts"):
            missing.append(job)
        if not records:
            missing.append(job)
        for record in records:
            if record not in models:
                models.append(record)
    procedural = (kind in {"ui_kit", "vfx_kit"} and not sources and not kit.get("surface_texture")
                  and bool(items) and set(items) <= set(kit.get("procedural_outputs", [])))
    return {"no_weights": procedural, "generator": "studio_procedural" if procedural else None,
            "scope": kind, "source": "parent asset and generation batches", "parent_id": parent_id,
            "parent_type": parent.get("target_type", kind), "items": sorted(set(items)),
            "source_jobs": jobs, "component_jobs": component_jobs,
            "missing_receipts": sorted(set(missing)), "parents": parents, "models": models}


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


# LFS SHA-256 values from the immutable ACE-Step/Ace-Step1.5 Hub revision.
# Kept independent of both the installed bytes and the loader observations.
ACE_REVISION = "19671f406d603126926c1b7e2adc169acbcade22"
ACE_PINS = {
    "Qwen3-Embedding-0.6B/model.safetensors": "0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd",
    "acestep-5Hz-lm-1.7B/model.safetensors": "f161689da73e5ecefa28ff780d51c2d92a00f056d021d7933c779ed5c6cd7db8",
    "acestep-v15-turbo/model.safetensors": "3f6e0797fad420a39bd33979eb6e840e30989e34a3794e843d23b60ec6e422d7",
    "acestep-v15-turbo/silence_latent.pt": "a778e9dd942f5e8b2c09c55370782d318834432b03dabbcdf70e6ed49ad6358b",
    "vae/diffusion_pytorch_model.safetensors": "da17edb604c40deaf09e9b24974e590d1ca83a374070e5d0884cfa4bed9a99b0"
}
ACE_REQUIRED = frozenset({
    "Qwen3-Embedding-0.6B/model.safetensors",
    "acestep-v15-turbo/model.safetensors",
    "vae/diffusion_pytorch_model.safetensors",
})


# LFS object IDs in the two trees at Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign.
VOICE_REVISION = "5ecdb67327fd37bb2e042aab12ff7391903235d3"
VOICE_PINS = {
    "model.safetensors": "391e8db219f292c515297cdceeb43e4eae67cdde35fa57e79a6a8a532fca0522",
    "speech_tokenizer/model.safetensors": "836b7b357f5ea43e889936a3709af68dfe3751881acefe4ecf0dbd30ba571258",
}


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
                             declared_license={"ace_step_1_5":"MIT","qwen3_tts_voicedesign":"Apache-2.0"}.get(engine),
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
    indexed = {(r["engine"], r["catalog_revision"], r["file"]): r for r in rows}
    revisions = {(r["engine"], r["file"]): r["catalog_revision"] for r in rows}
    for take in per_take:
        engine = take["engine"]
        if engine in builtin:
            take["declared_license"] = "CC0"
        for observed in take["weights"]:
            name = observed["file"]
            rev = observed.get("catalog_revision") or revisions.get((engine, name))
            key = engine, rev, name
            if key not in indexed:
                row = dict(engine=engine, file=name, catalog_revision=rev,
                           sha256=None, verification="unverified")
                indexed[key] = row
                rows.append(row)
            row = indexed[key]
            row["declared_license"] = take["declared_license"]
            row.setdefault("take_ids", []).append(take["id"])
            row.setdefault("executed_sha256", []).append(observed["sha256"])
            if not row.get("sha256") or row["sha256"] != observed["sha256"]:
                row.update(verification="mismatch", matches_installation=False)
            elif row.get("verification") != "mismatch":
                row.update(verification=observed["verification"], matches_installation=True)
    for row in rows:
        if row["engine"]=="qwen3_tts_voicedesign" and row.get("catalog_revision")==VOICE_REVISION:
            expected = VOICE_PINS.get(row["file"])
            if expected:
                row.update(catalog_sha256=expected,declared_license="Apache-2.0")
                if row.get("sha256")!=expected or row.get("verification")=="mismatch":
                    row["verification"]="mismatch"
                elif row.get("executed_sha256") and row["verification"]=="opened_during_engine_init":
                    row.update(verification="matched",usage="observed_open")
        if row["engine"] != "ace_step_1_5" or row.get("catalog_revision") != ACE_REVISION:
            continue
        expected = ACE_PINS.get(row["file"])
        if not expected:
            continue
        row.update(catalog_sha256=expected, declared_license="MIT",
                   usage="observed_open" if row.get("take_ids") else "inventory_only")
        if row["sha256"] and row["sha256"] != expected:
            row["verification"] = "mismatch"
        elif row["sha256"] == expected and row["verification"] != "mismatch":
            row["verification"] = "matched"
    for take in per_take:
        if take["engine"]=="qwen3_tts_voicedesign":
            observed={w["file"] for w in take["weights"] if w.get("verification")=="opened_during_engine_init"}
            if set(VOICE_PINS)-observed or take["execution"]!="worker":
                absent.append(f"{take['id']} missing VoiceDesign loader evidence")
        if take["engine"] == "ace_step_1_5":
            observed = {w.get("file") for w in take["weights"]
                        if w.get("verification") == "opened_during_engine_init"}
            missing = ACE_REQUIRED - observed
            if missing or take["execution"] != "worker":
                absent.append(f"{take['id']} missing ACE-Step loader evidence: {', '.join(sorted(missing))}")
    procedural = bool(engines) and engines == builtin
    return {"scope":"installed audio weights at export", "parent_id":kit["id"], "engines":engines,
            "takes":per_take,
            "models":rows, "missing_receipts":absent, "cc0_procedural":builtin, "no_weights":procedural,
            "declared_license":"CC0" if procedural else (per_take[0]["declared_license"] if len(engines)==1 else None)}
