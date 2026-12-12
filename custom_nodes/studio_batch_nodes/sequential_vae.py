"""Candidate full VAE stage with verified sequential ownership and no OOM retry."""
from copy import copy
import gc
import os
from pathlib import Path
import sys

# ComfyUI mounts this package beside /workspace/studio_runtime in Docker.
_workspace = Path(__file__).resolve().parents[3]
if (_workspace / 'studio_runtime').is_dir() and str(_workspace) not in sys.path:
    sys.path.insert(0, str(_workspace))


def guarded_full_vae(vae):
    guarded = copy(vae)
    def forbidden(*args, **kwargs):
        raise RuntimeError('Full VAE decode attempted tiled fallback; stopped without substitution')
    for name in ('decode_tiled', 'decode_tiled_', 'decode_tiled_1d', 'decode_tiled_3d', '_decode_tiled_owned'):
        setattr(guarded, name, forbidden)
    return guarded


class StudioSequentialVAEDecode:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'samples': ('LATENT',), 'vae': ('VAE',)}}
    RETURN_TYPES = ('IMAGE',)
    FUNCTION = 'decode'
    CATEGORY = 'Studio/decoding'

    def decode(self, vae, samples):
        import torch
        import comfy.model_management as mm
        from nodes import VAEDecode
        from studio_runtime import execution_policy as ep

        if str(vae.vae_dtype) != 'torch.float32':
            raise RuntimeError('Qualified full VAE candidate requires float32; configure --fp32-vae')
        use_cuda = os.environ.get('STUDIO_CPU_ONLY') != '1' and torch.cuda.is_available()
        device = mm.get_torch_device() if use_cuda else torch.device('cpu')
        if use_cuda and device.type != 'cuda':
            raise RuntimeError('Full GPU VAE candidate currently qualifies CUDA only')

        def release():
            mm.unload_all_models()
            gc.collect()
            if use_cuda:
                torch.cuda.synchronize(device)
                mm.soft_empty_cache(force=True)
                if mm.loaded_models():
                    raise ep.MemoryReleaseError('Comfy model ownership remains after unload')
                return ep.wait_for_release(lambda: ep.torch_sample(torch, device))
            return None

        before = release()  # Diffusion/conditioning must leave the device first.
        # Use Comfy's shape-aware estimator with model residency and a reserve.
        # The 6 GiB floor conservatively covers the qualified 512px/21-frame case.
        estimated = vae.memory_used_decode(samples['samples'].shape, vae.vae_dtype) + vae.model_size()
        required_mib = max(6144, estimated / ep.MIB + 1024)
        selected = ep.choose_full_decode(before, required_mib=required_mib, cpu_only=not use_cuda)
        local = guarded_full_vae(vae)
        local.patcher = vae.patcher.clone()
        local.device = device if selected == 'cuda' else torch.device('cpu')
        local.output_device = torch.device('cpu')  # Save frames without retaining GPU output tensors.
        local.patcher.load_device = local.device
        local.patcher.offload_device = torch.device('cpu')
        previous_patcher = getattr(vae.first_stage_model, 'current_patcher', None)
        local.first_stage_model.current_patcher = local.patcher
        print(f'[GPU lifecycle] full VAE selected={selected}; required={required_mib:.0f} MiB; no tiled fallback', flush=True)
        try:
            return VAEDecode().decode(local, samples)
        finally:
            del local
            try:
                release()
            finally:
                vae.first_stage_model.current_patcher = previous_patcher
            # release()  # BiRefNet must not overlap VAE residency, including error exits.
