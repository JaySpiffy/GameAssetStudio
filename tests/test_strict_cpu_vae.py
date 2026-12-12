"""CPU-only decoder contract: no Comfy installation, weights or inference needed."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import sys
import pytest

spec = importlib.util.spec_from_file_location("strict_vae", Path(__file__).resolve().parents[1] / "custom_nodes/studio_batch_nodes/strict_vae.py")
strict = importlib.util.module_from_spec(spec)
spec.loader.exec_module(strict)


class FakeVAE:
    device = output_device = "cpu"
    vae_dtype = "torch.float32"
    def decode_tiled(self):
        return "explicit tiled remains available"


@pytest.mark.parametrize("method", ["decode_tiled", "decode_tiled_", "decode_tiled_1d", "decode_tiled_3d", "_decode_tiled_owned"])
def test_fallback_is_blocked_without_mutating_shared_vae(method):
    original = FakeVAE()
    with pytest.raises(RuntimeError, match="stopped without substitution"):
        getattr(strict.guarded_cpu_vae(original), method)()
    assert original.decode_tiled() == "explicit tiled remains available"
    assert vars(original) == {}


@pytest.mark.parametrize("field,value", [("device", "cuda:0"), ("output_device", "cuda:0"), ("vae_dtype", "torch.float16")])
def test_incorrect_device_or_precision_fails_before_decode(field, value):
    vae = FakeVAE()
    setattr(vae, field, value)
    with pytest.raises(RuntimeError, match="requires"):
        strict.guarded_cpu_vae(vae)


def test_delegates_existing_decoder_and_preserves_result(monkeypatch):
    samples = {"samples": object()}
    result = (object(),)
    class Decoder:
        def decode(self, vae, received):
            assert received is samples
            assert vae is not original
            return result
    original = FakeVAE()
    monkeypatch.setitem(sys.modules, "nodes", SimpleNamespace(VAEDecode=Decoder))
    assert strict.StudioStrictCPUVAEDecode().decode(original, samples) is result


def test_oom_propagates_without_retry(monkeypatch):
    calls = []
    class Decoder:
        def decode(self, *args):
            calls.append(1)
            raise MemoryError("full decode exhausted RAM")
    monkeypatch.setitem(sys.modules, "nodes", SimpleNamespace(VAEDecode=Decoder))
    with pytest.raises(MemoryError):
        strict.StudioStrictCPUVAEDecode().decode(FakeVAE(), {})
    assert len(calls) == 1
