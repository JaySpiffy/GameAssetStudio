#!/usr/bin/env python3
"""Cross-platform model & workflow downloader for GameAssetStudio (Windows / Linux / macOS).

Uses Python standard library only (zero pip dependencies) with HTTP Range resume
and byte-exact verification.

Presets:
  starter   (~37 GB) : RTX 30/40/50 12 GB+ VRAM starter pack (Qwen-2512 Q4_K_M + Qwen-Edit Q4_K_M +
                       8-step/4-step Lightning LoRAs + Qwen TE/VAE + BiRefNet RGBA cutout).
  blackwell (~35 GB) : RTX 50-series native FP4 pack (Qwen-2512 NVFP4 + Qwen-Edit NVFP4 +
                       8-step/4-step Lightning LoRAs + Qwen TE/VAE + BiRefNet RGBA cutout).
  anim       (+35 GB) : Wan 2.2 14B FP8 sprite & VFX flipbook animation models (Apache 2.0).
  minimax_h3 (+39 GB) : Official Comfy-Org MiniMax H3 FL2VA + 32 kHz Stereo Audio + 8-step Turbo LoRA
                        (Opt-in only. MiniMax H3 Community License excludes EU, UK, US & South Korea
                        without separate MiniMax authorization; use Apache 2.0 Wan 2.2 in those regions).
  full      (~145 GB) : Starter + AA Q6_K + Blackwell NVFP4 + FLUX.2 Klein + Wan 2.2 animations.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any
import urllib.request

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
from studio_runtime.model_integrity import pin_downloads, verify_file

DOWNLOADS: list[dict[str, Any]] = [
    # --- Core Qwen-Image-Edit-2511 & shared Qwen TE/VAE (Apache 2.0) ---
    {
        "id": "edit_q4",
        "group": "core",
        "presets": {"starter", "full"},
        "name": "Qwen-Image-Edit-2511 Q4_K_M GGUF (Apache 2.0)",
        "url": "https://huggingface.co/unsloth/Qwen-Image-Edit-2511-GGUF/resolve/main/qwen-image-edit-2511-Q4_K_M.gguf",
        "rel_dest": "unet/qwen-image-edit-2511-Q4_K_M.gguf",
        "expected_bytes": 12842830432,
    },
    {
        "id": "qwen_te",
        "group": "core",
        "presets": {"starter", "blackwell", "full"},
        "name": "Qwen 2.5 VL 7B FP8 Scaled Text Encoder (Apache 2.0)",
        "url": "https://huggingface.co/Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors",
        "rel_dest": "text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors",
        "expected_bytes": 9384670680,
    },
    {
        "id": "qwen_vae",
        "group": "core",
        "presets": {"starter", "blackwell", "full"},
        "name": "Qwen Image VAE (Apache 2.0)",
        "url": "https://huggingface.co/Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/vae/qwen_image_vae.safetensors",
        "rel_dest": "vae/qwen_image_vae.safetensors",
        "expected_bytes": 253806246,
    },
    {
        "id": "edit_lora4",
        "group": "core",
        "presets": {"starter", "blackwell", "full"},
        "name": "Qwen-Image-Edit-2511 Lightning 4-Steps LoRA (Apache 2.0)",
        "url": "https://huggingface.co/lightx2v/Qwen-Image-Edit-2511-Lightning/resolve/main/Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors",
        "rel_dest": "loras/Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors",
        "expected_bytes": 849608296,
    },
    # --- AA Q6_K + 8-Step Lightning LoRAs (Apache 2.0) ---
    {
        "id": "edit_q6",
        "group": "aa",
        "presets": {"full"},
        "name": "Qwen-Image-Edit-2511 Q6_K GGUF (Apache 2.0)",
        "url": "https://huggingface.co/unsloth/Qwen-Image-Edit-2511-GGUF/resolve/main/qwen-image-edit-2511-Q6_K.gguf",
        "rel_dest": "unet/qwen-image-edit-2511-Q6_K.gguf",
        "expected_bytes": 17947757152,
    },
    {
        "id": "edit_lora8",
        "group": "aa",
        "presets": {"starter", "blackwell", "full"},
        "name": "Qwen-Image-Edit-2511 Lightning 8-Steps LoRA (Apache 2.0)",
        "url": "https://huggingface.co/lightx2v/Qwen-Image-Edit-2511-Lightning/resolve/main/Qwen-Image-Edit-2511-Lightning-8steps-V1.0-bf16.safetensors",
        "rel_dest": "loras/Qwen-Image-Edit-2511-Lightning-8steps-V1.0-bf16.safetensors",
        "expected_bytes": 849608296,
    },
    {
        "id": "concept_q6",
        "group": "aa",
        "presets": {"full"},
        "name": "Qwen-Image-2512 Q6_K GGUF Text-to-Image (Apache 2.0)",
        "url": "https://huggingface.co/unsloth/Qwen-Image-2512-GGUF/resolve/main/qwen-image-2512-Q6_K.gguf",
        "rel_dest": "unet/qwen-image-2512-Q6_K.gguf",
        "expected_bytes": 17948936736,
    },
    {
        "id": "concept_lora8",
        "group": "aa",
        "presets": {"starter", "blackwell", "full"},
        "name": "Qwen-Image-2512 Lightning 8-Steps LoRA (Apache 2.0)",
        "url": "https://huggingface.co/lightx2v/Qwen-Image-2512-Lightning/resolve/main/Qwen-Image-2512-Lightning-8steps-V1.0-bf16.safetensors",
        "rel_dest": "loras/Qwen-Image-2512-Lightning-8steps-V1.0-bf16.safetensors",
        "expected_bytes": 849608296,
    },
    # --- Portable Q4_K_M Concept (RTX 30/40/50 12GB+ VRAM) ---
    {
        "id": "concept_q4",
        "group": "fast_q4",
        "presets": {"starter", "full"},
        "name": "Qwen-Image-2512 Q4_K_M GGUF Text-to-Image (Apache 2.0)",
        "url": "https://huggingface.co/unsloth/Qwen-Image-2512-GGUF/resolve/main/qwen-image-2512-Q4_K_M.gguf",
        "rel_dest": "unet/qwen-image-2512-Q4_K_M.gguf",
        "expected_bytes": 13299575328,
    },
    # --- Blackwell Native NVFP4 (RTX 50-series) ---
    {
        "id": "concept_nvfp4",
        "group": "fast_nvfp4",
        "presets": {"blackwell", "full"},
        "name": "Qwen-Image-2512 NVFP4 Blackwell Native (Apache 2.0)",
        "url": "https://huggingface.co/Hippotes/Qwen-Image-2512-quants/resolve/main/qwen-image-2512-nvfp4.safetensors",
        "rel_dest": "diffusion_models/qwen-image-2512-nvfp4.safetensors",
        "expected_bytes": 11640471482,
    },
    {
        "id": "edit_nvfp4",
        "group": "fast_nvfp4",
        "presets": {"blackwell", "full"},
        "name": "Qwen-Image-Edit-2511 NVFP4 Blackwell Native (Apache 2.0)",
        "url": "https://huggingface.co/naxneri/Qwen_image_edit_2511_nvfp4/resolve/main/qwen_image_edit_2511_nvfp4.safetensors",
        "rel_dest": "diffusion_models/qwen_image_edit_2511_nvfp4.safetensors",
        "expected_bytes": 11640471562,
    },
    # --- MIT BiRefNet Cutout ---
    {
        "id": "birefnet",
        "group": "birefnet",
        "presets": {"starter", "blackwell", "full"},
        "name": "BiRefNet General Epoch 244 ONNX (MIT License)",
        "url": "https://github.com/danielgatis/rembg/releases/download/v0.0.0/BiRefNet-general-epoch_244.onnx",
        "rel_dest": "birefnet/BiRefNet-general-epoch_244.onnx",
        "expected_bytes": 972666916,
    },
    # --- Fast FLUX.2 [klein] 4B (Apache 2.0) ---
    {
        "id": "flux_klein",
        "group": "flux",
        "presets": {"full"},
        "name": "FLUX.2 [klein] 4B Diffusion Model (Apache 2.0)",
        "url": "https://huggingface.co/black-forest-labs/FLUX.2-klein-4B/resolve/main/flux-2-klein-4b.safetensors",
        "rel_dest": "diffusion_models/flux-2-klein-4b.safetensors",
        "expected_bytes": 7751105712,
    },
    {
        "id": "flux_te",
        "group": "flux",
        "presets": {"full"},
        "name": "Qwen 3 4B Text Encoder for FLUX.2 Klein (Apache 2.0)",
        "url": "https://huggingface.co/Comfy-Org/z_image_turbo/resolve/main/split_files/text_encoders/qwen_3_4b.safetensors",
        "rel_dest": "text_encoders/qwen_3_4b.safetensors",
        "expected_bytes": 8044982048,
    },
    {
        "id": "flux_vae",
        "group": "flux",
        "presets": {"full"},
        "name": "FLUX.2 VAE (Apache 2.0)",
        "url": "https://huggingface.co/Comfy-Org/flux2-dev/resolve/main/split_files/vae/flux2-vae.safetensors",
        "rel_dest": "vae/flux2-vae.safetensors",
        "expected_bytes": 336213556,
    },
    # --- Wan 2.2 14B FP8 Animation Suite (Apache 2.0) ---
    {
        "id": "wan_hi_fp8",
        "group": "anim",
        "presets": {"anim", "full"},
        "name": "Wan 2.2 I2V/FLF2V 14B High-Noise FP8 Scaled (Apache 2.0)",
        "url": "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors",
        "rel_dest": "diffusion_models/wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors",
        "expected_bytes": 14294742832,
    },
    {
        "id": "wan_lo_fp8",
        "group": "anim",
        "presets": {"anim", "full"},
        "name": "Wan 2.2 I2V/FLF2V 14B Low-Noise FP8 Scaled (Apache 2.0)",
        "url": "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
        "rel_dest": "diffusion_models/wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
        "expected_bytes": 14294742832,
    },
    {
        "id": "wan_lora_hi",
        "group": "anim",
        "presets": {"anim", "full"},
        "name": "Wan 2.2 I2V LightX2V 4-Steps LoRA High-Noise (Apache 2.0)",
        "url": "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
        "rel_dest": "loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
        "expected_bytes": 1226977424,
    },
    {
        "id": "wan_lora_lo",
        "group": "anim",
        "presets": {"anim", "full"},
        "name": "Wan 2.2 I2V LightX2V 4-Steps LoRA Low-Noise (Apache 2.0)",
        "url": "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
        "rel_dest": "loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
        "expected_bytes": 1226977424,
    },
    {
        "id": "wan_te",
        "group": "anim",
        "presets": {"anim", "full"},
        "name": "Wan UMT5-XXL FP8 Scaled Text Encoder (Apache 2.0)",
        "url": "https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
        "rel_dest": "text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
        "expected_bytes": 6735906897,
    },
    {
        "id": "wan_vae",
        "group": "anim",
        "presets": {"anim", "full"},
        "name": "Wan 2.1 Video VAE (Apache 2.0)",
        "url": "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan_2.1_vae.safetensors",
        "rel_dest": "vae/wan_2.1_vae.safetensors",
        "expected_bytes": 253815318,
    },
    # --- Optional Blackwell Wan 2.2 NVFP4 ---
    {
        "id": "wan_hi_nvfp4",
        "group": "anim_nvfp4",
        "presets": set(),
        "name": "Wan 2.2 I2V 14B High-Noise NVFP4 Mixed",
        "url": "https://huggingface.co/GitMylo/Wan_2.2_nvfp4/resolve/main/wan2.2_i2v_high_noise_14B_nvfp4_mixed.safetensors",
        "rel_dest": "diffusion_models/wan2.2_i2v_high_noise_14B_nvfp4_mixed.safetensors",
        "expected_bytes": 10535921496,
    },
    {
        "id": "wan_lo_nvfp4",
        "group": "anim_nvfp4",
        "presets": set(),
        "name": "Wan 2.2 I2V 14B Low-Noise NVFP4 Mixed",
        "url": "https://huggingface.co/GitMylo/Wan_2.2_nvfp4/resolve/main/wan2.2_i2v_low_noise_14B_nvfp4_mixed.safetensors",
        "rel_dest": "diffusion_models/wan2.2_i2v_low_noise_14B_nvfp4_mixed.safetensors",
        "expected_bytes": 10535921496,
    },
    # --- Optional Motion/Depth Control ---
    {
        "id": "qwen_depth_control",
        "group": "control",
        "presets": set(),
        "name": "Qwen-Image Depth DiffSynth ControlNet Patch (Apache 2.0)",
        "url": "https://huggingface.co/Comfy-Org/Qwen-Image-DiffSynth-ControlNets/resolve/main/split_files/model_patches/qwen_image_depth_diffsynth_controlnet.safetensors",
        "rel_dest": "model_patches/qwen_image_depth_diffsynth_controlnet.safetensors",
        "expected_bytes": 2266838080,
    },
    {
        "id": "wan_fun_hi",
        "group": "control",
        "presets": set(),
        "name": "Wan 2.2 Fun Control 14B High-Noise FP8 Scaled (Apache 2.0)",
        "url": "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_fun_control_high_noise_14B_fp8_scaled.safetensors",
        "rel_dest": "diffusion_models/wan2.2_fun_control_high_noise_14B_fp8_scaled.safetensors",
        "expected_bytes": 14296064656,
    },
    {
        "id": "wan_fun_lo",
        "group": "control",
        "presets": set(),
        "name": "Wan 2.2 Fun Control 14B Low-Noise FP8 Scaled (Apache 2.0)",
        "url": "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_fun_control_low_noise_14B_fp8_scaled.safetensors",
        "rel_dest": "diffusion_models/wan2.2_fun_control_low_noise_14B_fp8_scaled.safetensors",
        "expected_bytes": 14296064656,
    },
    # --- Optional MiniMax H3 Video + Native 32 kHz Stereo Audio Suite (MiniMax H3 Community License) ---
    {
        "id": "h3_audio_vae",
        "group": "minimax_h3",
        "presets": {"minimax_h3"},
        "name": "MiniMax H3 Stereo Audio VAE FP32 (MiniMax H3 Community License)",
        "url": "https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/vae/minimax_h3_audio_vae_fp32.safetensors",
        "rel_dest": "vae/minimax_h3_audio_vae_fp32.safetensors",
        "expected_bytes": 605254808,
    },
    {
        "id": "h3_video_vae",
        "group": "minimax_h3",
        "presets": {"minimax_h3"},
        "name": "MiniMax H3 Video VAE INT8 ConvRot (MiniMax H3 Community License)",
        "url": "https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/vae/minimax_h3_video_vae_int8_convrot.safetensors",
        "rel_dest": "vae/minimax_h3_video_vae_int8_convrot.safetensors",
        "expected_bytes": 2811065184,
    },
    {
        "id": "h3_turbo_8step",
        "group": "minimax_h3",
        "presets": {"minimax_h3"},
        "name": "MiniMax H3 FL2V Turbo 8-Step LoRA BF16 (MiniMax H3 Community License)",
        "url": "https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
        "rel_dest": "loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
        "expected_bytes": 1956193000,
    },
    {
        "id": "h3_qwen3vl_nvfp4",
        "group": "minimax_h3",
        "presets": {"minimax_h3"},
        "name": "MiniMax H3 Qwen3-VL 32B NVFP4 AWQ Text/Vision Encoder (MiniMax H3 Community License)",
        "url": "https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
        "rel_dest": "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
        "expected_bytes": 15687142551,
    },
    {
        "id": "h3_fl2va_int8",
        "group": "minimax_h3",
        "presets": {"minimax_h3"},
        "name": "MiniMax H3 FL2VA Pruned INT8 ConvRot Diffusion Model (MiniMax H3 Community License)",
        "url": "https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        "rel_dest": "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        "expected_bytes": 20970379616,
    },
]

WORKFLOWS: list[dict[str, str]] = [
    {
        "name": "Official ComfyUI Qwen-Image-Edit-2511 Workflow Template",
        "url": "https://raw.githubusercontent.com/Comfy-Org/workflow_templates/refs/heads/main/templates/image_qwen_image_edit_2511.json",
        "dest": "workflows/image_qwen_image_edit_2511.json",
    },
    {
        "name": "Official ComfyUI Qwen-Image Concept Generation Workflow Template",
        "url": "https://raw.githubusercontent.com/Comfy-Org/workflow_templates/refs/heads/main/templates/image_qwen_image.json",
        "dest": "workflows/image_qwen_image.json",
    },
    {
        "name": "Official ComfyUI FLUX.2-klein-4B Image Edit Workflow Template",
        "url": "https://raw.githubusercontent.com/Comfy-Org/workflow_templates/refs/heads/main/templates/image_flux2_klein_image_edit_4b_distilled.json",
        "dest": "workflows/image_flux2_klein_image_edit_4b_distilled.json",
    },
    {
        "name": "Official ComfyUI Wan 2.2 14B First-Last Frame Video Workflow Template",
        "url": "https://raw.githubusercontent.com/Comfy-Org/workflow_templates/refs/heads/main/templates/video_wan2_2_14B_flf2v.json",
        "dest": "workflows/video_wan2_2_14B_flf2v.json",
    },
]

VALID_GROUPS = ("all", "core", "aa", "flux", "birefnet", "anim", "anim_nvfp4", "minimax_h3", "fast_q4", "fast_nvfp4", "control")
VALID_PRESETS = ("starter", "blackwell", "anim", "minimax_h3", "full")


pin_downloads(DOWNLOADS)


def select_items(preset: str | None, target: str | None) -> list[dict[str, Any]]:
    if preset:
        p = preset.strip().lower()
        return [it for it in DOWNLOADS if p in it["presets"]]
    t = (target or "starter").strip().lower()
    if t == "all":
        return [it for it in DOWNLOADS if it["group"] not in ("control", "minimax_h3")]
    return [it for it in DOWNLOADS if it["group"] == t]


@contextmanager
def _destination_lock(dest: Path):
    """Fail closed on concurrent/stale owners; never remove another owner's lock."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    lock = dest.with_name(dest.name + '.download-lock')
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise RuntimeError(f'Download destination is locked: {lock}. If interrupted, confirm its owner has stopped before removing this lock.') from exc
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write(str(os.getpid()))
        yield
    finally:
        lock.unlink(missing_ok=True)


def _download_local_file(url: str, dest: Path, expected_bytes: int = 0, sha256: str = "", *, cache_path: Path | None = None, rehash: bool = False) -> None:
    with _destination_lock(dest):
        _download_local_file_locked(url, dest, expected_bytes, sha256, cache_path=cache_path, rehash=rehash)


def _download_local_file_locked(url: str, dest: Path, expected_bytes: int = 0, sha256: str = "", *, cache_path: Path | None = None, rehash: bool = False) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    final = dest
    if final.is_file():
        result = verify_file(final, expected_bytes, sha256, cache_path=cache_path, rehash=rehash)
        if result['status'] not in {'verified', 'size_only', 'unverified'}:
            raise RuntimeError(f"Existing model was preserved: {result}. Move it aside explicitly before retrying.")
        print(f"[{result['status']}] Already present: {final.name}")
        return
    # Resume only our staging file, never modify a published weight in place.
    dest = final.with_name(final.name + '.part')
    if dest.is_symlink() or (dest.exists() and (not dest.is_file() or dest.stat().st_nlink != 1)):
        raise RuntimeError(f'Unsafe linked staging file preserved: {dest}')
    existing = dest.stat().st_size if dest.is_file() else 0
    if expected_bytes > 0 and existing > expected_bytes:
        raise RuntimeError(f"Oversized staging file preserved: {dest}; move it aside before retrying")

    headers = {"User-Agent": "GameAssetStudio-ModelDownloader/1.0"}
    mode = "wb"
    if existing > 0:
        print(f"[RESUME] {dest.name} from {existing / (1024 ** 2):.1f} MiB...")
        headers["Range"] = f"bytes={existing}-"
        mode = "ab"
    else:
        print(f"[DOWNLOAD] {dest.name}...")

    if not (expected_bytes > 0 and existing == expected_bytes):
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=120) as resp:
            if existing > 0 and getattr(resp, "status", 200) == 200:
                mode = "wb"
                existing = 0
            with dest.open(mode) as fh:
                shutil.copyfileobj(resp, fh, length=4 * 1024 * 1024)

    actual = dest.stat().st_size
    if expected_bytes > 0 and actual != expected_bytes:
        raise RuntimeError(f"Size mismatch for {dest}: got {actual} bytes, expected {expected_bytes}")
    result = verify_file(dest, expected_bytes, sha256, rehash=True)
    if result['status'] not in {'verified', 'size_only', 'unverified'}:
        raise RuntimeError(f"Downloaded staging file failed verification: {result}")
    # link is atomic and refuses to clobber a destination created by another downloader.
    os.link(dest, final)
    dest.unlink()
    print(f"[{result['status']}] {final.name} ({actual:,} bytes)")


def _download_in_docker(container: str, item: dict[str, Any]) -> None:
    dest = '/workspace/ComfyUI/models/' + str(item['rel_dest']).lstrip('/')
    lock = dest + '.download-lock'
    subprocess.run(['docker', 'exec', container, 'mkdir', '-p', dest.rsplit('/', 1)[0]], check=True)
    claim = subprocess.run(['docker', 'exec', container, 'mkdir', lock], capture_output=True)
    if claim.returncode:
        raise RuntimeError(f'Docker download destination is locked: {lock}. Confirm the owner has stopped before removing a stale lock.')
    try:
        _download_in_docker_locked(container, item)
    finally:
        subprocess.run(['docker', 'exec', container, 'rmdir', lock], check=True)


def _download_in_docker_locked(container: str, item: dict[str, Any]) -> None:
    rel = str(item["rel_dest"]).lstrip("/")
    docker_dest = f"/workspace/ComfyUI/models/{rel}"
    docker_parent = docker_dest.rsplit("/", 1)[0]
    expected = int(item["expected_bytes"])
    sha256 = str(item.get("sha256") or "")
    leaf = rel.rsplit("/", 1)[-1]

    subprocess.run(["docker", "exec", container, "mkdir", "-p", docker_parent], check=True)
    stat_res = subprocess.run(
        ["docker", "exec", container, "sh", "-c", f"stat -c %s '{docker_dest}' 2>/dev/null || echo -1"],
        capture_output=True,
        text=True,
        check=True,
    )
    existing = int(stat_res.stdout.strip() or "-1")
    if existing >= 0:
        if expected > 0 and existing == expected:
            result = _verify_docker_file(container, docker_dest, expected, sha256)
            if result['status'] not in {'size_only', 'verified'}:
                raise RuntimeError(f"Existing Docker model preserved: {result}")
            print(f"[{result['status']}] Already complete in Docker: {leaf}")
            return
        raise RuntimeError(f"Existing Docker model preserved: {docker_dest}; move it aside explicitly before retrying")
    final_dest = docker_dest
    docker_dest += '.part'
    # Refuse symlinks and multiply linked stages before curl can write them.
    stage_check = subprocess.run(['docker', 'exec', container, 'sh', '-c',
        'test ! -L "$1" && { test ! -e "$1" || { test -f "$1" && test "$(stat -c %h "$1")" = 1; }; }', 'sh', docker_dest])
    if stage_check.returncode:
        raise RuntimeError(f'Unsafe linked Docker staging file preserved: {docker_dest}')
    stage = _verify_docker_file(container, docker_dest, expected, sha256)
    if stage['status'] not in {'size_only', 'verified'}:
        subprocess.run(
        [
            "docker", "exec", container,
            "curl", "-L", "-C", "-", "--fail", "--retry", "3", "--retry-delay", "5",
            "-o", docker_dest, str(item["url"]),
        ],
            check=True,
        )
    verify_res = subprocess.run(
        ["docker", "exec", container, "stat", "-c", "%s", docker_dest],
        capture_output=True,
        text=True,
        check=True,
    )
    actual = int(verify_res.stdout.strip())
    if expected > 0 and actual != expected:
        raise RuntimeError(f"Docker size mismatch for {docker_dest}: got {actual}, expected {expected}")
    result = _verify_docker_file(container, docker_dest, expected, sha256)
    if result['status'] not in {'size_only', 'verified'}:
        raise RuntimeError(f"Docker staging file failed verification: {result}")
    subprocess.run(['docker','exec',container,'ln',docker_dest,final_dest],check=True)
    subprocess.run(['docker','exec',container,'rm','--',docker_dest],check=True)
    print(f"[{result['status']}] {leaf} ({actual:,} bytes)")


def _verify_docker_file(container: str, dest: str, expected_bytes: int, sha256: str = "") -> dict:
    stat = subprocess.run(['docker','exec',container,'stat','-c','%s:%y:%z:%i',dest], capture_output=True, text=True)
    if stat.returncode:
        return {'file':dest, 'status':'missing', 'cached':False}
    identity = stat.stdout.strip()
    size = int(identity.split(":",1)[0])
    if expected_bytes and size != expected_bytes:
        return {'file':dest, 'status':'size_mismatch', 'bytes':size, 'cached':False}
    if not sha256:
        return {'file':dest, 'status':'size_only' if expected_bytes else 'unverified', 'cached':False}
    hashed = subprocess.run(['docker','exec',container,'sha256sum',dest],capture_output=True,text=True,check=True)
    actual = hashed.stdout.split()[0].lower()
    after = subprocess.run(['docker','exec',container,'stat','-c','%s:%y:%z:%i',dest],capture_output=True,text=True,check=True)
    if after.stdout.strip() != identity:
        return {'file':dest, 'status':'changed_during_verification', 'cached':False}
    return {'file':dest, 'status':'verified' if actual == sha256.lower() else 'checksum_mismatch',
            'sha256':actual, 'cached':False}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Download GameAssetStudio models (Windows / Linux / macOS).")
    p.add_argument(
        "--preset",
        choices=VALID_PRESETS,
        default=None,
        help="Recommended bundle: starter (~37 GB), blackwell (~35 GB), anim (Wan 2.2 Apache 2.0 +35 GB), minimax_h3 (opt-in H3 +39 GB; excludes EU/UK/US/KR without MiniMax auth), full (Apache/MIT all).",
    )
    p.add_argument(
        "--target",
        choices=VALID_GROUPS,
        default=None,
        help="Individual model group when --preset is not used.",
    )
    p.add_argument(
        "--in-docker",
        action="store_true",
        help="Download directly into the running game-asset-studio Docker container volume.",
    )
    p.add_argument("--container", default="game-asset-studio", help="Docker container name for --in-docker.")
    p.add_argument("--models-dir", type=Path, default=ROOT_DIR / "models", help="Local destination models directory.")
    p.add_argument("--dry-run", action="store_true", help="Print selected files and total GB without downloading.")
    p.add_argument('--verify-only', action='store_true', help='Read selected installed files; never download, repair or replace weights.')
    p.add_argument('--verification', choices=('size','sha256'), default='size', help='SHA-256 requires a trusted digest; missing digests are reported, never passed.')
    p.add_argument('--checksum-manifest', type=Path, help='Trusted local JSON map of catalog relative paths to SHA-256 digests.')
    p.add_argument('--verification-cache', type=Path, default=ROOT_DIR/'output'/'_model_verification.json', help='Local metadata-keyed hash cache; Docker hashes are always fresh.')
    p.add_argument('--rehash', action='store_true', help='Bypass cached local SHA-256 results for an explicit audit.')
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    preset = args.preset if (args.preset or not args.target) else None
    if preset is None and args.target is None:
        preset = "starter"
    items = select_items(preset or ("starter" if not args.target else None), args.target)
    total_gb = sum(int(it["expected_bytes"]) for it in items) / (1024 ** 3)
    label = f"preset={preset or 'starter'}" if not args.target else f"target={args.target}"
    print(f"Selected {len(items)} model files ({total_gb:.2f} GiB) [{label}]")
    if any(str(it.get("group")) == "minimax_h3" for it in items):
        print(
            "[LICENSE NOTICE] MiniMax H3 is opt-in and governed by the MiniMax H3 Community License, "
            "and Acceptable Use Policy (Exhibit A). In the EU, UK, US and South Korea, you need your own "
            "authorisation from MiniMax. Studio permission does not transfer. "
            "https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/main/LICENSE "
            "Use --preset anim (Apache 2.0 Wan 2.2) in excluded territories."
        )

    if args.dry_run:
        for it in items:
            gb = int(it["expected_bytes"]) / (1024 ** 3)
            print(f"  - {it['rel_dest']} ({gb:.2f} GiB) [{it['group']}]")
        return 0

    checksums = {}
    if args.checksum_manifest:
        import re
        checksums = json.loads(args.checksum_manifest.read_text(encoding='utf-8'))
        if not isinstance(checksums, dict) or any(not isinstance(v,str) or not re.fullmatch('[a-fA-F0-9]{64}',v) for v in checksums.values()):
            raise ValueError('Checksum manifest must map catalog paths to 64-character SHA-256 digests')
        known = {item['rel_dest'] for item in DOWNLOADS}
        if set(checksums)-known:
            raise ValueError('Checksum manifest contains paths outside the Community model catalog')
    items = [{**item, 'sha256': checksums.get(item['rel_dest'], item.get('sha256','')) if args.verification=='sha256' else item.get('sha256', '')} for item in items]
    if args.verify_only:
        failed = False
        for item in items:
            result = (_verify_docker_file(args.container, '/workspace/ComfyUI/models/'+item['rel_dest'], int(item['expected_bytes']), item['sha256'])
                      if args.in_docker else verify_file(args.models_dir/item['rel_dest'], int(item['expected_bytes']), item['sha256'],
                                                        cache_path=args.verification_cache, rehash=args.rehash))
            print(json.dumps(result))
            failed |= result['status'] not in ({'verified'} if args.verification=='sha256' else {'verified','size_only'})
        return int(failed)
    if args.verification == 'sha256' and any(not item['sha256'] for item in items):
        raise ValueError('SHA-256 requested but trusted hashes are missing; provide --checksum-manifest or use --verification size')

    for wf in WORKFLOWS:
        wf_dest = ROOT_DIR / wf["dest"]
        _download_local_file(wf["url"], wf_dest, expected_bytes=0)

    for it in items:
        if args.in_docker:
            _download_in_docker(args.container, it)
        else:
            dest = Path(args.models_dir) / str(it["rel_dest"])
            _download_local_file(str(it["url"]), dest, int(it["expected_bytes"]), it["sha256"], cache_path=args.verification_cache, rehash=args.rehash)

    print("\nAll requested downloads completed with the selected verification level.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
