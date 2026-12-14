"""Deterministic Audio QA checks (silence, onset snap, clipping, loudness, seamless loop)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np

try:
    from studio_runtime import audio_post
except ImportError:
    import audio_post  # type: ignore[no-redef]


def energy_lulls(samples, sr):
    """Measure sustained relative drops, including gaps above the silence floor."""
    block = max(1, round(.1*sr))
    n = len(samples)//block
    if n < 16:
        return []
    chunks = samples[:n*block].reshape(n,-1).astype(np.float32)
    db = 10*np.log10(np.maximum(1e-12, np.mean(chunks**2, axis=1)))
    active = db[db > max(-55, float(np.percentile(db,95))-18)]
    if not len(active):
        return []
    median = float(np.median(active))
    bounds = np.flatnonzero(np.diff(np.r_[False, db < median-18, False])).reshape(-1,2)
    gaps = [dict(start_s=round(float(i*block/sr),3), end_s=round(float(j*block/sr),3),
                 drop_db=round(median-float(np.median(db[i:j])),2))
            for i,j in bounds if (j-i)*block >= 1.5*sr]
    # Also check a window aligned to the loop seam. Quiet tails can contain
    # short transients that break every run of 100 ms blocks.
    quarter = max(1, round(.25*sr))
    if len(samples) >= 12*quarter and not any(g["end_s"] >= len(samples)/sr-.15 for g in gaps):
        ends = samples[-6*quarter:].reshape(6, -1).astype(np.float32)
        levels = 10*np.log10(np.maximum(1e-12, np.mean(ends**2, axis=1)))
        drop = median - float(np.median(levels))
        if drop > 18 and max(levels) < median-15:
            gaps.append(dict(start_s=round((len(samples)-6*quarter)/sr,3),
                             end_s=round(len(samples)/sr,3), drop_db=round(drop,2)))
    return gaps


def analyze_audio_file(
    wav_path: str | Path,
    *,
    category: str = "sfx",
    loop: bool = False,
    target_lufs: float | None = None,
) -> dict[str, Any]:
    """Evaluate WAV technical health and return deterministic score + pass/fail breakdown."""
    cat = str(category or "sfx").strip().lower()
    expected_lufs = (
        float(target_lufs)
        if target_lufs is not None
        else float(audio_post.TARGET_LUFS_BY_CATEGORY.get(cat, -12.0))
    )
    arr, sr = audio_post.read_wav(wav_path)
    n = int(arr.shape[0])
    ch = int(arr.shape[1]) if arr.ndim == 2 else 1
    duration_s = round(n / max(1, sr), 4)

    if n == 0:
        return {
            "ok": False,
            "score": 0,
            "recommendation": "reject",
            "checks": {
                "non_silent": False,
                "no_clipping": True,
                "snappy_onset": False,
                "loudness_ok": False,
                "loop_seamless": not loop,
            },
            "metrics": {
                "duration_s": 0.0,
                "sample_rate": sr,
                "channels": ch,
                "rms_db": -100.0,
                "lufs_est": -100.0,
                "peak_linear": 0.0,
                "peak_dbtp": -100.0,
                "leading_silence_ms": 0.0,
                "trailing_silence_ms": 0.0,
                "loop_seam_delta": 0.0,
            },
            "issues": ["Audio file has zero frames"],
        }

    peak_lin = float(np.max(np.abs(arr)))
    peak_dbtp = round(audio_post.linear_to_db(peak_lin), 2)
    rms_val = float(math.sqrt(float(np.mean(arr.astype(np.float64) ** 2))))
    rms_db = round(audio_post.linear_to_db(rms_val), 2)
    lufs_est = float(audio_post.estimate_lufs(arr, sr))

    # Leading silence: time until amplitude exceeds -45 dBFS
    env = np.max(np.abs(arr), axis=1)
    onset_thresh = audio_post.db_to_linear(-45.0)
    idx = np.flatnonzero(env >= onset_thresh)
    if idx.size == 0:
        leading_silence_ms = round(duration_s * 1000.0, 2)
    else:
        leading_silence_ms = round((int(idx[0]) / max(1, sr)) * 1000.0, 2)

    silent_samples = n - 1 - int(idx[-1]) if idx.size else n
    tail_ms = round(1000.0 * silent_samples / max(1, sr), 2)
    has_dead_tail = loop and tail_ms >= 250.0
    loop_seam_delta = 0.0
    if loop and n >= 16:
        sample_jump = float(np.max(np.abs(arr[-1] - arr[0])))
        win = min(8, n // 8)
        rms_edge = float(math.sqrt(float(np.mean((arr[-win:].astype(np.float64) - arr[:win].astype(np.float64)) ** 2))))
        loop_seam_delta = round(min(sample_jump, rms_edge) if sample_jump > 0.025 and rms_edge <= 0.025 else sample_jump, 5)

    non_silent = (rms_db > -55.0) and (duration_s >= 0.05) and (peak_lin > 0.003)
    no_clipping = peak_dbtp <= -0.92
    snappy_onset = True if (cat != "sfx" or loop) else (leading_silence_ms <= 15.0)
    loudness_ok = bool(non_silent and abs(lufs_est - expected_lufs) <= 4.5)
    lulls = energy_lulls(arr, sr) if loop and cat in ("music", "ambient") else []
    loop_seamless = not loop or (loop_seam_delta <= 0.025 and not has_dead_tail and not lulls)

    issues: list[str] = []
    score = 100
    if not non_silent:
        issues.append(f"Near-silent or empty audio (RMS {rms_db} dB, duration {duration_s}s)")
        score -= 55
    if not no_clipping:
        issues.append(f"Peak exceeds -1.0 dBTP limiter ceiling ({peak_dbtp} dBTP)")
        score -= 30
    if not snappy_onset:
        issues.append(f"Delayed SFX onset ({leading_silence_ms} ms > 15 ms leading dead air)")
        score -= 20
    if not loudness_ok and non_silent:
        issues.append(f"Loudness {lufs_est} LUFS outside target {expected_lufs} +/- 4.5 LUFS")
        score -= 15
    for gap in lulls:
        issues.append(f"Sustained energy lull {gap['start_s']}–{gap['end_s']} s ({gap['drop_db']} dB below active RMS)")
    if lulls and not has_dead_tail:
        score -= 25
    if has_dead_tail:
        issues.append(f"Trailing silence ({tail_ms} ms below -45 dBFS) breaks the loop")
        score -= 25
    if loop and loop_seam_delta > 0.025:
        issues.append(f"Loop boundary discontinuity ({loop_seam_delta:.4f} > 0.025)")
        score -= 25

    score = max(0, min(100, int(score)))
    ok = non_silent and no_clipping and snappy_onset and loop_seamless and (loudness_ok or cat == "sfx")
    if ok and score >= 80:
        rec = "approve"
    elif score >= 50:
        rec = "needs_review"
    else:
        rec = "reject"

    return {
        "ok": bool(ok),
        "score": score,
        "recommendation": rec,
        "checks": {
            "non_silent": bool(non_silent),
            "no_clipping": bool(no_clipping),
            "snappy_onset": bool(snappy_onset),
            "loudness_ok": bool(loudness_ok),
            "loop_seamless": bool(loop_seamless),
        },
        "metrics": {
            "duration_s": duration_s,
            "sample_rate": sr,
            "channels": ch,
            "rms_db": rms_db,
            "lufs_est": lufs_est,
            "peak_linear": round(peak_lin, 5),
            "peak_dbtp": peak_dbtp,
            "leading_silence_ms": leading_silence_ms,
            "trailing_silence_ms": tail_ms,
            "energy_lulls": lulls,
            "loop_seam_delta": loop_seam_delta,
            "target_lufs": expected_lufs,
        },
        "issues": issues,
    }


def duplicate_warnings(files, previous_files=()):
    """Compare aligned onsets even when tails, levels or file lengths differ."""
    signals, warnings = [], []
    from itertools import chain
    for current, (label, path) in chain(((True, f) for f in files), ((False, f) for f in previous_files)):
        if not path.is_file():
            continue
        audio, sr = audio_post.read_wav(path)
        mono = audio_post.ensure_2d_audio(audio).mean(axis=1)
        start = np.flatnonzero(abs(mono) > .001)
        if not start.size:
            continue
        mono = mono[start[0]:start[0] + sr * 2]
        for other, rate, previous in signals:
            n = min(len(mono), len(previous))
            if rate != sr or n < .06 * sr or n < .7 * max(len(mono), len(previous)):
                continue
            a, b = mono[:n], previous[:n]
            similarity = float(np.sum(a * b)) / max(1e-12, float(np.sqrt(np.sum(a*a) * np.sum(b*b))))
            if similarity > .995:
                warnings.append(f"Near-duplicate effects: {other} and {label} ({similarity:.4f})")
        if current:
            signals.append((label, sr, mono))
    return warnings


def effect_warnings(root, kit, takes):
    from studio_runtime import audio_kit

    def paths(owner, rows):
        for t in rows:
            if t.get("wav_rel"):
                path = audio_kit.safe_audio_asset_path(root, owner["id"], t["wav_rel"])
                yield f"{owner['id']}/{t['cue_id']}", path

    def previous():
        if kit.get("project_id"):
            for other in audio_kit.list_audio_kits(root, kit["project_id"]):
                if other["id"] != kit["id"] and other.get("category") == "sfx" and other.get("status") == "ready":
                    yield from paths(other, other.get("takes") or [])

    return duplicate_warnings(paths(kit, takes), previous())
