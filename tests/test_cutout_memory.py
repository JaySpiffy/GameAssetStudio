"""Normal Studio cutout workers must use the same budget as the hardware check."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import time

import numpy as np
from PIL import Image
import pytest

from studio_runtime import birefnet_cutout as bc, execution_policy as ep


@pytest.fixture
def worker(tmp_path, monkeypatch):
    model = tmp_path / "model.onnx"
    model.touch()
    calls = []
    monkeypatch.setenv("STUDIO_EXECUTION_POLICY", "legacy")
    monkeypatch.setattr(bc, "_device_policy", lambda: "auto")
    monkeypatch.setattr(bc, "_register_nvidia_dlls", lambda: None)
    monkeypatch.setattr(bc, "_CACHED_SESSIONS", {})
    monkeypatch.setattr(bc.ort, "get_available_providers", lambda: ["CUDAExecutionProvider", "CPUExecutionProvider"])

    def factory(path, *, providers, sess_options):
        calls.append((providers, sess_options))
        active = providers[0][0] if isinstance(providers[0], tuple) else providers[0]
        return SimpleNamespace(get_providers=lambda: [active], disable_fallback=lambda: None)
    monkeypatch.setattr(bc.ort, "InferenceSession", factory)
    return model, calls


def test_normal_worker_uses_qualified_settings_and_one_session(worker, monkeypatch):
    model, calls = worker
    monkeypatch.setattr(ep, "board_sample", lambda: ep.MemorySample(16303, 13670, 0, 0))
    session = bc.get_cached_session(model)
    monkeypatch.setattr(ep, "board_sample", lambda: pytest.fail("Rebudgeted live session"))
    assert bc.get_cached_session(model) is session
    assert len(calls) == 1
    providers, options = calls[0]
    assert providers[0] == ("CUDAExecutionProvider", ep.cuda_arena_options(8192, strategy="kNextPowerOfTwo"))
    assert options.use_deterministic_compute
    assert session._studio_cuda_cutout and not session._studio_strict_gpu

    active = 0
    maximum = 0
    def run(*args):
        nonlocal active, maximum
        active += 1
        maximum = max(active, maximum)
        time.sleep(.02)
        active -= 1
        return [np.ones((1, 1, 8, 8), np.float32)]
    session.run = run
    session.get_inputs = lambda: [SimpleNamespace(name="in", shape=[1, 3, 8, 8])]
    session.get_outputs = lambda: [SimpleNamespace(name="out")]
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: bc.predict_alpha_birefnet(Image.new("RGB", (8, 8)), session=session), range(4)))
    assert maximum == 1


@pytest.mark.parametrize("sample", [None, ep.MemorySample(16303, 8000, 0, 0), ep.MemorySample(24576, 18000, 0, 0)])
def test_no_cuda_load_without_headroom(worker, sample, monkeypatch):
    model, calls = worker
    def probe():
        if sample is None:
            raise FileNotFoundError("nvidia-smi")
        return sample
    monkeypatch.setattr(ep, "board_sample", probe)
    monkeypatch.setattr(bc, "_check_cpu_headroom", lambda: None)
    with pytest.raises(ep.MemoryReleaseError):
        bc.create_session(model, strict_gpu=True)
    assert not calls
    bc.create_session(model)
    providers, options = calls[0]
    assert providers == ["CPUExecutionProvider"]
    assert not options.enable_cpu_mem_arena and not options.enable_mem_pattern


def test_cpu_fallback_respects_container_limit(tmp_path):
    gib = 1024**3
    (tmp_path / "memory.current").write_text(str(2 * gib))
    (tmp_path / "memory.stat").write_text(f"inactive_file {gib}")
    for limit in (4, 6, 8):
        (tmp_path / "memory.max").write_text(str(limit * gib))
        with pytest.raises(RuntimeError, match="container RAM"):
            bc._check_cpu_headroom(tmp_path)
    for limit in (str(12 * gib), "max"):
        (tmp_path / "memory.max").write_text(limit)
        bc._check_cpu_headroom(tmp_path)


def test_clean_read_cache_after_model_hashes(tmp_path):
    """Both LRU lists can contain reclaimable file pages after hashing."""
    gib = 1024**3
    (tmp_path / "memory.max").write_text(str(10 * gib))
    (tmp_path / "memory.current").write_text(str(4 * gib))
    clean = f"file {3*gib}\ninactive_file {gib//2}\nactive_file {5*gib//2}\n"
    stat = tmp_path / "memory.stat"
    stat.write_text(clean)
    bc._check_cpu_headroom(tmp_path)
    for field in ("shmem", "file_mapped", "file_dirty", "file_writeback"):
        stat.write_text(clean + f"{field} {2*gib}\n")
        with pytest.raises(RuntimeError, match="container RAM"):
            bc._check_cpu_headroom(tmp_path)
    stat.write_text(clean)
    (tmp_path / "memory.current").write_text(str(6 * gib))
    with pytest.raises(RuntimeError, match="container RAM"):
        bc._check_cpu_headroom(tmp_path)
