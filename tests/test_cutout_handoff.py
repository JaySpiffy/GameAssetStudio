"""The cutout process cannot allocate memory still held by ComfyUI."""
import pytest

from scripts import studio


def stats(free=14000, reserved=6000, cached=4500):
    return {"devices": [{"type": "cuda", "vram_total": 16384 << 20,
                         "vram_free": free << 20, "torch_vram_total": reserved << 20,
                         "torch_vram_free": cached << 20}]}


def test_reclaimable_torch_memory_is_not_free_for_onnx(monkeypatch):
    monkeypatch.setattr(studio, "http_json", lambda *a, **k: stats())
    assert studio.get_comfy_free_vram_mb("http://test") == 9500
    monkeypatch.setattr(studio, "_host_has_onnxruntime", lambda: False)
    assert studio._should_unload_for_birefnet("http://test")
    # A different process still owns weights even if Comfy reports a large free pool.
    monkeypatch.setattr(studio, "http_json", lambda *a, **k: stats(12000, 4096, 512))
    assert studio._should_unload_for_birefnet("http://test")
    monkeypatch.setattr(studio, "http_json", lambda *a, **k: stats(14900, 128, 64))
    assert not studio._should_unload_for_birefnet("http://test")


def test_free_ack_does_not_start_cutout_while_weights_remain(monkeypatch):
    monkeypatch.delenv("STUDIO_EXECUTION_POLICY", raising=False)
    now = [0.0]
    posts = []
    def http(url, data=None, **kwargs):
        if url.endswith("/free"):
            posts.append(data)
            return {}
        assert url.endswith("/system_stats")
        return stats(15000, 128, 64) if now[0] >= 7 else stats(12000, 4100, 500)

    monkeypatch.setattr(studio, "http_json", http)
    monkeypatch.setattr(studio.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(studio.time, "sleep", lambda dt: now.__setitem__(0, now[0] + dt))
    studio.free_comfy_memory("http://test", unload_models=True)
    assert posts == [{"free_memory": True, "unload_models": True}]
    assert 7.2 <= now[0] < 7.5


@pytest.mark.parametrize("response", [stats(), {"devices": [{"vram_total": 1, "vram_free": 0}]}])
def test_release_wait_is_bounded_if_owner_stays_busy(response, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(studio, "http_json", lambda *a, **k: response)
    monkeypatch.setattr(studio.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(studio.time, "sleep", lambda dt: now.__setitem__(0, now[0] + dt))
    assert studio._wait_for_comfy_unload("http://test", timeout_s=1) is False
    assert 1 <= now[0] < 1.3


def test_empty_free_reply_still_waits_for_physical_release(monkeypatch):
    import io
    import json
    import urllib.request
    from studio_runtime import ai_inpaint

    monkeypatch.delenv("STUDIO_EXECUTION_POLICY", raising=False)
    calls = []
    samples = iter([None, stats(12000, 4096, 512), stats(14900, 128, 64), stats(14900, 128, 64)])

    def send(req, *args, **kwargs):
        calls.append(req.full_url)
        if req.full_url.endswith("/system_stats"):
            result = next(samples)
            if result is None:
                raise TimeoutError("busy unloading")
            return io.BytesIO(json.dumps(result).encode())
        return io.BytesIO(b"")

    monkeypatch.setattr(urllib.request, "urlopen", send)
    monkeypatch.setattr(studio.time, "sleep", lambda _: None)
    studio.free_comfy_memory("http://test", unload_models=True)
    assert calls == ["http://test/free"] + ["http://test/system_stats"] * 4
    for request in (studio.http_json, ai_inpaint._http_json):
        assert request("http://test/free", data={"unload_models": True}) == {}
        with pytest.raises(json.JSONDecodeError):
            request("http://test/history")


def test_wait_for_late_encoder_and_physical_memory_to_settle(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(studio, "http_json", lambda *a, **k: {})
    readings = iter([(7800, 8100)] * 75 + [(9500, 32), (13600, 32), (13610, 32)])
    monkeypatch.setattr(studio, "_comfy_vram_mb", lambda url: next(readings))
    monkeypatch.setattr(studio.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(studio.time, "sleep", lambda dt: now.__setitem__(0, now[0] + dt))
    assert studio._wait_for_comfy_unload("http://test") is True
    assert 15 < now[0] < 16


def test_busy_encoder_followed_by_missing_stats_does_not_confirm_release(monkeypatch):
    now = [0.0]
    readings = iter([(7800, 8100)] + [None] * 20)
    monkeypatch.setattr(studio, "_comfy_vram_mb", lambda url: next(readings))
    monkeypatch.setattr(studio.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(studio.time, "sleep", lambda dt: now.__setitem__(0, now[0] + dt))
    assert studio._wait_for_comfy_unload("http://test", timeout_s=2) is False


@pytest.mark.parametrize("queue,expected", [
    ({"queue_running": [], "queue_pending": []}, True),
    ({"queue_running": [1], "queue_pending": []}, False),
    ({"queue_running": [], "queue_pending": [1]}, False),
    ({}, False),
])
def test_retry_pending_release_only_once_when_idle(monkeypatch, queue, expected):
    now = [0.0]
    calls = []

    def http(url, **kwargs):
        calls.append(url)
        if url.endswith("/queue"):
            return queue
        assert kwargs["data"] == {"unload_models": True, "free_memory": True}
        return {}

    def sample(url):
        if "http://test/free" in calls and now[0] > 23:
            return (14500, 128)
        return (8021, 6912)

    monkeypatch.setattr(studio, "http_json", http)
    monkeypatch.setattr(studio, "_comfy_vram_mb", sample)
    monkeypatch.setattr(studio.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(studio.time, "sleep", lambda dt: now.__setitem__(0, now[0] + dt))
    assert studio._wait_for_comfy_unload("http://test/") is expected
    assert calls == ["http://test/queue"] + (["http://test/free"] if expected else [])
