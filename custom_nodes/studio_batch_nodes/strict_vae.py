"""Opt-in full CPU decoding; an OOM must never silently change the algorithm."""
from copy import copy


def guarded_cpu_vae(vae):
    """Keep guards local to this decode, preserving explicit tiled consumers."""
    if str(getattr(vae, "device", None)) != "cpu" or str(getattr(vae, "output_device", None)) != "cpu":
        raise RuntimeError("Strict full CPU VAE decoding requires --cpu-vae and CPU output")
    if str(getattr(vae, "vae_dtype", None)) != "torch.float32":
        raise RuntimeError("Strict full CPU VAE decoding requires float32 VAE weights")
    guarded = copy(vae)

    def forbidden(*args, **kwargs):
        raise RuntimeError("Strict full CPU VAE decode attempted tiled fallback; stopped without substitution")

    for name in ("decode_tiled", "decode_tiled_", "decode_tiled_1d", "decode_tiled_3d", "_decode_tiled_owned"):
        setattr(guarded, name, forbidden)
    return guarded


class StudioStrictCPUVAEDecode:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"samples": ("LATENT",), "vae": ("VAE",)}}

    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "decode"
    CATEGORY = "Studio/diagnostics"

    def decode(self, vae, samples):
        from nodes import VAEDecode
        return VAEDecode().decode(guarded_cpu_vae(vae), samples)
