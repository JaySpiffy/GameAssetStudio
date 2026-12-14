"""Shared GPU-first candidate policy. No model imports, downloads or service restarts.

Enable explicitly with STUDIO_EXECUTION_POLICY=gpu_first for qualification.
Legacy remains the release default until the candidate is approved.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import os
import subprocess
import time

MIB = 1024 ** 2
EARLY_ABORT_MIB = 14500
HARD_STOP_MIB = 15500


class MemoryReleaseError(RuntimeError):
    pass


def gpu_first_enabled() -> bool:
    mode = os.environ.get('STUDIO_EXECUTION_POLICY', 'legacy').strip().lower()
    if mode not in {'legacy', 'gpu_first'}:
        raise ValueError('STUDIO_EXECUTION_POLICY must be legacy or gpu_first')
    return mode == 'gpu_first'


@dataclass(frozen=True)
class MemorySample:
    total_mib: float
    free_mib: float
    owned_reserved_mib: float
    owned_allocated_mib: float

    @property
    def used_mib(self):
        return self.total_mib - self.free_mib

    def validate(self):
        values = (self.total_mib, self.free_mib, self.owned_reserved_mib, self.owned_allocated_mib)
        if (not all(math.isfinite(v) and v >= 0 for v in values)
                or not 0 <= self.free_mib <= self.total_mib or self.total_mib <= 0
                or self.owned_allocated_mib > self.owned_reserved_mib):
            raise MemoryReleaseError('Invalid GPU memory telemetry; stage not admitted')
        if self.used_mib >= EARLY_ABORT_MIB:
            raise MemoryReleaseError('GPU early-abort threshold reached; stage not admitted')
        return self


def wait_for_release(probe, *, reserve_mib=0, timeout_s=10, clock=time.monotonic,
                     sleep=time.sleep, settled_s=0.5):
    """Require fresh stable measurements AND empty owner allocator, not a /free ACK.

    This is admission control, not an inference-time VRAM watchdog. The benchmark
    keeps its independent total-board early-abort/hard-stop monitor.
    """
    start = clock()
    settled = None
    last = None
    while clock() - start <= timeout_s:
        sample = probe().validate()  # Missing telemetry must fail closed.
        now = clock()
        ready = (sample.owned_reserved_mib <= 64 and sample.owned_allocated_mib <= 16
                 and sample.free_mib >= reserve_mib
                 and sample.used_mib + reserve_mib < EARLY_ABORT_MIB)
        if ready and (last is None or abs(last.used_mib - sample.used_mib) <= 128):
            if settled is None:
                settled = now
            if now - settled >= settled_s:
                return sample
        else:
            settled = None
        last = sample
        sleep(0.1)
    raise MemoryReleaseError('GPU memory was not released/stable before the next stage; no inference started')


def comfy_sample(http_json, base_url):
    stats = http_json(base_url.rstrip('/') + '/system_stats', timeout=2)
    devices = [d for d in stats.get('devices', []) if d.get('type') == 'cuda']
    # Multi-device routing needs an explicit owner/device contract, never guess.
    if len(devices) != 1:
        raise MemoryReleaseError('Expected one CUDA device in ComfyUI telemetry')
    d = devices[0]
    try:
        reserved = float(d['torch_vram_total']) / MIB
        return MemorySample(float(d['vram_total']) / MIB, (float(d['vram_free']) - float(d['torch_vram_free'])) / MIB,
                            reserved, reserved - float(d['torch_vram_free']) / MIB)
    except (KeyError, TypeError, ValueError) as exc:
        raise MemoryReleaseError('Incomplete ComfyUI allocator telemetry') from exc


def release_comfy(http_json, base_url, *, reserve_mib=0):
    http_json(base_url.rstrip('/') + '/free', data={'unload_models': True, 'free_memory': True}, timeout=10)
    result = wait_for_release(lambda: comfy_sample(http_json, base_url), reserve_mib=reserve_mib)
    print(f'[GPU lifecycle] Comfy released: board={result.used_mib:.0f} MiB reserved={result.owned_reserved_mib:.0f} MiB', flush=True)
    return result


def torch_sample(torch, device):
    free, total = torch.cuda.mem_get_info(device)
    return MemorySample(total / MIB, free / MIB, torch.cuda.memory_reserved(device) / MIB,
                        torch.cuda.memory_allocated(device) / MIB)


def cuda_arena_options(arena_mib=8192, *, strategy="kSameAsRequested", admission=None):
    if isinstance(arena_mib, bool) or not isinstance(arena_mib, int) or not 256 <= arena_mib < EARLY_ABORT_MIB or (arena_mib > 8192 and arena_mib % 256):
        raise ValueError('BiRefNet CUDA arena must be at least 256 MiB and below the board early-abort limit; larger adaptive requests must use 256 MiB increments')
    if arena_mib > 8192:
        validate_arena_admission(admission, arena_mib)
    if strategy not in {'kSameAsRequested', 'kNextPowerOfTwo'}:
        raise ValueError('Unsupported CUDA arena extension strategy')
    return {'gpu_mem_limit': str(arena_mib * MIB), 'cudnn_conv_use_max_workspace': '0',
            'cudnn_conv_algo_search': 'HEURISTIC', 'do_copy_in_default_stream': '1',
            'arena_extend_strategy': strategy}



def arena_board_sample():
    """Read physical used/free separately, including drivers with reserved VRAM."""
    from studio_runtime.gpu_select import smi_command
    result = subprocess.run([*smi_command(), '--query-gpu=uuid,memory.total,memory.used,memory.free',
                             '--format=csv,noheader,nounits'], capture_output=True,
                            text=True, timeout=3, check=True)
    lines = result.stdout.strip().splitlines()
    if len(lines) != 1:
        raise MemoryReleaseError('Adaptive arena requires one visible physical board')
    values = [v.strip() for v in lines[0].split(',')]
    if len(values) != 4:
        raise MemoryReleaseError('Incomplete adaptive GPU telemetry')
    return dict(uuid=values[0], total_mib=float(values[1]), used_mib=float(values[2]),
                free_mib=float(values[3]), monotonic_s=time.monotonic())


def admit_cuda_arena(arena_mib, *, probe=None, clock=time.monotonic, sleep=time.sleep):
    """One pre-load observation, no model load or retry. Existing <=8 GiB APIs stay compatible.

    The explicit larger candidate uses the approved provisional 1 GiB overhead
    allowance. This is not a qualified automatic production policy.
    """
    from studio_runtime.adaptive_memory import plan_arena
    probe = probe or arena_board_sample
    samples = [probe()]
    start = clock()
    while samples[-1]['monotonic_s'] - samples[0]['monotonic_s'] < 2:
        if clock() - start > 3:
            raise MemoryReleaseError('Adaptive baseline observation timed out')
        sleep(.1)
        samples.append(probe())
    now = clock()
    result = plan_arena(samples, now=now, expected_uuid=samples[0]['uuid'],
                        overhead_mib=1024, requested_mib=arena_mib)
    if not result['admitted']:
        raise MemoryReleaseError('Fresh GPU headroom does not admit the requested arena; no load or fallback')
    result.update(issued_monotonic_s=now, device_uuid=samples[0]['uuid'], samples=samples)
    return result


def validate_arena_admission(admission, arena_mib):
    if not isinstance(admission, dict):
        raise MemoryReleaseError('Larger arena requires fresh hardware admission')
    from studio_runtime.adaptive_memory import plan_arena
    now = time.monotonic()
    # Recompute from raw samples, not caller-supplied admitted/ceiling booleans.
    result = plan_arena(admission['samples'], now=now, expected_uuid=admission['device_uuid'],
                        overhead_mib=1024, requested_mib=arena_mib)
    if not result['admitted'] or admission['requested_mib'] != arena_mib:
        raise MemoryReleaseError('Adaptive arena admission does not match requested budget')
    return result


def board_sample():
    """Read-only single-board probe; no CUDA context or torch import is created."""
    from studio_runtime.gpu_select import smi_command
    result = subprocess.run([*smi_command(), '--query-gpu=memory.total,memory.free',
                             '--format=csv,noheader,nounits'], capture_output=True,
                            text=True, timeout=3, check=True)
    lines = result.stdout.strip().splitlines()
    if len(lines) != 1:
        raise MemoryReleaseError('Automatic policy requires one visible physical board')
    try:
        total, free = (float(v.strip()) for v in lines[0].split(','))
    except ValueError as exc:
        raise MemoryReleaseError('Invalid nvidia-smi telemetry') from exc
    # No claim of allocator ownership; consumers verify their own sessions too.
    return MemorySample(total, free, 0, 0).validate()


def choose_full_decode(sample, *, required_mib, cpu_only=False):
    """Choose before inference; never turn an OOM into a silent algorithm retry."""
    if cpu_only or sample is None:
        return 'cpu'
    sample.validate()
    if not math.isfinite(required_mib) or required_mib <= 0:
        raise ValueError('A positive decoder memory estimate is required')
    return ('cuda' if sample.free_mib >= required_mib
            and sample.used_mib + required_mib < EARLY_ABORT_MIB else 'cpu')


def release_host_cutout():
    """Release only an already imported owner; never import ORT for cleanup."""
    import sys
    module = sys.modules.get('studio_runtime.birefnet_cutout')
    if module is not None:
        module.release_cached_session()


def audio_device(torch, *, required_mib=8192):
    """Conservative pre-load estimate; actual engine qualification remains required."""
    policy = os.environ.get('STUDIO_AUDIO_DEVICE', 'auto').strip().lower()
    if policy not in {'auto', 'cpu', 'cuda'}:
        raise ValueError('STUDIO_AUDIO_DEVICE must be auto, cpu or cuda')
    if os.environ.get('STUDIO_CPU_ONLY') == '1' or policy == 'cpu':
        return 'cpu'
    if not torch.cuda.is_available():
        if policy == 'cuda':
            raise MemoryReleaseError('Explicit CUDA audio requested but unavailable')
        return 'cpu'
    # Each isolated audio profile can ship a different PyTorch wheel. Seeing
    # the driver does not imply that this wheel can run kernels on this GPU.
    if getattr(torch.version, "cuda", None):
        major, minor = torch.cuda.get_device_capability(0)
        archs = torch.cuda.get_arch_list()
        native = [int(a[3:]) for a in archs if a.startswith("sm_") and a[3:].isdigit()]
        if native and max(native) // 10 < major and not any(a.startswith("compute_") for a in archs):
            reason = (f"Audio PyTorch build supports up to sm_{max(native)}, "
                      f"but this GPU requires sm_{major}{minor}")
            if policy == 'cuda':
                raise MemoryReleaseError(reason + "; select auto or CPU audio")
            print(f'[GPU lifecycle] audio selected=cpu; {reason}', flush=True)
            return 'cpu'
    if not gpu_first_enabled():
        return 'cuda'
    sample = torch_sample(torch, torch.device('cuda:0'))
    choice = choose_full_decode(sample, required_mib=required_mib)
    if policy == 'cuda' and choice != 'cuda':
        raise MemoryReleaseError('Insufficient headroom for explicitly requested CUDA audio')
    print(f'[GPU lifecycle] audio selected={choice}; reserve={required_mib} MiB', flush=True)
    return choice
