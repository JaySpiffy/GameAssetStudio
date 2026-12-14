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

# Hugging Face LFS SHA-256 at the given immutable commit. Key by repository
# and path so different publishers cannot accidentally share a digest.
_MODEL_PINS = {
    "https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors": (
        "4b53a35191437de05370da548e59aeabe2a5a09a",
        "e889202c41dafb67b10d67b97f0d8541508036a6090af23425a5c2615d03c47a",
    ),
    "https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors": (
        "4b53a35191437de05370da548e59aeabe2a5a09a",
        "2339acdf19bfe123f46b971ea35d367a84adb85de43627e1eceafa5a5b2b111e",
    ),
    "https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors": (
        "4b53a35191437de05370da548e59aeabe2a5a09a",
        "35a88d51044231fe332301d7a62aa81e3f2cba62febeb446e2c1e3e0ef76f2c6",
    ),
    "https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/vae/minimax_h3_audio_vae_fp32.safetensors": (
        "4b53a35191437de05370da548e59aeabe2a5a09a",
        "8e505d95dd1561d47abd43d4238fd40d9bb1ae9e147ed0a4cba778d76ae4db48",
    ),
    "https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/vae/minimax_h3_video_vae_int8_convrot.safetensors": (
        "4b53a35191437de05370da548e59aeabe2a5a09a",
        "52a2c8c73583c86e4f41cdcce3a6ad0ea562987bc0bf3d60a0cef5f5c8e60c0e",
    ),
    "https://huggingface.co/Comfy-Org/Qwen-Image-DiffSynth-ControlNets/resolve/main/split_files/model_patches/qwen_image_depth_diffsynth_controlnet.safetensors": (
        "5ad28a1b22cd0d947b59226c4b569d293eb695ef",
        "b3c6eb06c135887cc9083bdf3fad9ea190482a1b811b257a935625dc4b88ab31",
    ),
    "https://huggingface.co/Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors": (
        "1f12b17be14c89b026c51a91d67c32f84bb047bc",
        "cb5636d852a0ea6a9075ab1bef496c0db7aef13c02350571e388aea959c5c0b4",
    ),
    "https://huggingface.co/Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/vae/qwen_image_vae.safetensors": (
        "1f12b17be14c89b026c51a91d67c32f84bb047bc",
        "a70580f0213e67967ee9c95f05bb400e8fb08307e017a924bf3441223e023d1f",
    ),
    "https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors": (
        "d6258323e18f14c60d37899da97ca555f3118259",
        "c3355d30191f1f066b26d93fba017ae9809dce6c627dda5f6a66eaa651204f68",
    ),
    "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_fun_control_high_noise_14B_fp8_scaled.safetensors": (
        "5df3a4a3ed0628002308022198249dbbbd045d09",
        "aa2f6b6f4cfc8a75a273a075db31730530f93320a996b153b8825205c3a3c498",
    ),
    "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_fun_control_low_noise_14B_fp8_scaled.safetensors": (
        "5df3a4a3ed0628002308022198249dbbbd045d09",
        "0f83c7b1cd6d509ff3504a8f604ca9d9876a8b1ed04f6e05095c4a7ccb9009cd",
    ),
    "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors": (
        "5df3a4a3ed0628002308022198249dbbbd045d09",
        "6122e79d55e0f235698d11d657f3b196c5273c830da00b2b013c5a048d5e6a42",
    ),
    "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors": (
        "5df3a4a3ed0628002308022198249dbbbd045d09",
        "5471a457b6ac404202a5fbe6c11595a3d5641fc766b00f38763f72303fffc21e",
    ),
    "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors": (
        "5df3a4a3ed0628002308022198249dbbbd045d09",
        "d176c808d6fc461999b68e321efcb7501b20b8c3797523ed0df14f7d1deff11e",
    ),
    "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors": (
        "5df3a4a3ed0628002308022198249dbbbd045d09",
        "024f21de095bc8fad9809ded3e9e49a2e170dcf27075da8145ba7d60d8aab7f9",
    ),
    "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan_2.1_vae.safetensors": (
        "5df3a4a3ed0628002308022198249dbbbd045d09",
        "2fc39d31359a4b0a64f55876d8ff7fa8d780956ae2cb13463b0223e15148976b",
    ),
    "https://huggingface.co/Comfy-Org/flux2-dev/resolve/main/split_files/vae/flux2-vae.safetensors": (
        "9630c1b4b6e690497ae0c19bb6b1b35d4ebedcb7",
        "d64f3a68e1cc4f9f4e29b6e0da38a0204fe9a49f2d4053f0ec1fa1ca02f9c4b5",
    ),
    "https://huggingface.co/Comfy-Org/z_image_turbo/resolve/main/split_files/text_encoders/qwen_3_4b.safetensors": (
        "6fc90a3b1b653e935a0d175e260736de25b84df5",
        "6c671498573ac2f7a5501502ccce8d2b08ea6ca2f661c458e708f36b36edfc5a",
    ),
    "https://huggingface.co/GitMylo/Wan_2.2_nvfp4/resolve/main/wan2.2_i2v_high_noise_14B_nvfp4_mixed.safetensors": (
        "5735fdd42b5e0f2c3a73462937a7c25314023497",
        "5378a9ae4858d5d6f83086af0a92effa8944b7f01a308d281056204cbe42b0c6",
    ),
    "https://huggingface.co/GitMylo/Wan_2.2_nvfp4/resolve/main/wan2.2_i2v_low_noise_14B_nvfp4_mixed.safetensors": (
        "5735fdd42b5e0f2c3a73462937a7c25314023497",
        "31b07082bd14ddc4300cf04813fa7af72c28510b29067cf1301431131630cced",
    ),
    "https://huggingface.co/Hippotes/Qwen-Image-2512-quants/resolve/main/qwen-image-2512-nvfp4.safetensors": (
        "ae663314bac3d6a1e5142b284fe200815a98d2b1",
        "e2f742e97f340c29088db6b06bf278e9f78dee581ac417999c24614ada7b1fb5",
    ),
    "https://huggingface.co/black-forest-labs/FLUX.2-klein-4B/resolve/main/flux-2-klein-4b.safetensors": (
        "e7b7dc27f91deacad38e78976d1f2b499d76a294",
        "ec3d4e733a771f61c052fb4856c48b336c55eaf2c65487c2a1faeb9bbda7a343",
    ),
    "https://huggingface.co/lightx2v/Qwen-Image-2512-Lightning/resolve/main/Qwen-Image-2512-Lightning-8steps-V1.0-bf16.safetensors": (
        "4609161e308ce82018a42c2a0c9b107e865bb751",
        "b48fb1a8edd939354579c1cf0b403c92f28879b32dddbaaa91b9d424bfc72081",
    ),
    "https://huggingface.co/lightx2v/Qwen-Image-Edit-2511-Lightning/resolve/main/Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors": (
        "107d238d68b8387e32843d0b4a2e24ceb0d3ad86",
        "22226e8d05d354bb356627d428809f5afd7819399b077238a2b70a82883a904f",
    ),
    "https://huggingface.co/lightx2v/Qwen-Image-Edit-2511-Lightning/resolve/main/Qwen-Image-Edit-2511-Lightning-8steps-V1.0-bf16.safetensors": (
        "107d238d68b8387e32843d0b4a2e24ceb0d3ad86",
        "a9e81a58a78f260f67b337a6f615e8fa4cd3bc79847c77b7d61a581b789b1ba8",
    ),
    "https://huggingface.co/naxneri/Qwen_image_edit_2511_nvfp4/resolve/main/qwen_image_edit_2511_nvfp4.safetensors": (
        "e019a4bd5c2f06d167333d47024fcb85ecff9610",
        "a1145911a0f9ea598f21f40b50b0ac5c38589e2abc154fb89ec77f44eb280ab4",
    ),
    "https://huggingface.co/unsloth/Qwen-Image-2512-GGUF/resolve/main/qwen-image-2512-Q4_K_M.gguf": (
        "899597deea5b6e8593a021684b4571e06b59ebea",
        "134aa66a4cb27b46e7528486a37d87736a03e48cea6ba88e5de2068543ec6bcc",
    ),
    "https://huggingface.co/unsloth/Qwen-Image-2512-GGUF/resolve/main/qwen-image-2512-Q6_K.gguf": (
        "899597deea5b6e8593a021684b4571e06b59ebea",
        "05f541bf5c61590fe59cc0e9d9dfa7f75fa8042ab1ff47f22323f782e056d3d9",
    ),
    "https://huggingface.co/unsloth/Qwen-Image-Edit-2511-GGUF/resolve/main/qwen-image-edit-2511-Q4_K_M.gguf": (
        "52838251db242ddd8e8d0118de36c71006d7c397",
        "07951f61941a81e236cbd4a9b6f250d49626b3ba518f260135bf2e01a87cf1c8",
    ),
    "https://huggingface.co/unsloth/Qwen-Image-Edit-2511-GGUF/resolve/main/qwen-image-edit-2511-Q6_K.gguf": (
        "52838251db242ddd8e8d0118de36c71006d7c397",
        "5107c54a85d8e3ac76615612dee244268b53270d2091b525e325fc05cc84d8fd",
    ),
    # rembg v0.0.0, also checked against upstream MD5 7a35a0141cbbc80de11d9c9a28f52697.
    "https://github.com/danielgatis/rembg/releases/download/v0.0.0/BiRefNet-general-epoch_244.onnx": (
        "v0.0.0", "58f621f00f5d756097615970a88a791584600dcf7c45b18a0a6267535a1ebd3c",
    ),
}


def pin_downloads(items):
    """Resolve the download registry before listing, verifying or fetching files."""
    for item in items:
        url = item["url"]
        if url in _MODEL_PINS:
            revision, item["sha256"] = _MODEL_PINS[url]
            if revision:
                item["url"] = url.replace("/resolve/main/", f"/resolve/{revision}/")
        if "/resolve/main/" in item["url"] or not re.fullmatch("[a-f0-9]{64}", item.get("sha256", "")):
            raise ValueError(f"Missing trusted model pin for {item['id']}")
