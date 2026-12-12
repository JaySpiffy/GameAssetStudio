"""Shared pure GPU admission calculation; no model or device imports.

All quantities are MiB. A proposal is not a memory reservation or GPU approval.
Fresh release/ownership proofs and an independent watchdog remain mandatory.
"""
import math

EARLY_ABORT = 14500
HARD_STOP = 15500
SAFETY_HEADROOM = 512
PHYSICAL_HEADROOM = 512
QUANTUM = 256


def positive(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ValueError(f'Invalid {name}')
    return value


def plan_arena(samples, *, now, expected_uuid, overhead_mib, requested_mib):
    """Evaluate an explicit qualification target, never retry/select CPU silently.

    Caller supplies the matching measured/conservative non-arena overhead envelope.
    GPU model footprint is inside the arena and must not be subtracted again.
    Session load/reuse and GPU qualification are deliberately outside this helper.
    """
    positive(now, 'clock')
    positive(overhead_mib, 'overhead')
    positive(requested_mib, 'request')
    if not isinstance(requested_mib, int) or requested_mib % QUANTUM:
        raise ValueError('Request must be an integer multiple of 256 MiB')
    if len(samples) < 3 or not expected_uuid:
        raise ValueError('Missing fresh device telemetry')
    previous = None
    total = None
    for s in samples:
        t = positive(s['monotonic_s'], 'timestamp')
        capacity = positive(s['total_mib'], 'total')
        for name in ['used_mib', 'free_mib']:
            value=s[name]
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not 0 <= value <= capacity:
                raise ValueError('Invalid memory telemetry')
        # Some drivers report unavailable/reserved memory separately. Do not
        # replace reported free with total-used or count that reservation twice.
        if s['used_mib'] + s['free_mib'] > capacity + 2:
            raise ValueError('Contradictory memory telemetry')
        if s['uuid'] != expected_uuid or (total is not None and capacity != total):
            raise ValueError('Device changed')
        if t > now or (previous is not None and not 0 < t-previous <= .5):
            raise ValueError('Stale or nonmonotonic telemetry')
        previous, total = t, capacity
    if now-samples[-1]['monotonic_s'] > .25 or samples[-1]['monotonic_s']-samples[0]['monotonic_s'] < 2:
        raise ValueError('Fresh two-second baseline required')
    used=max(s['used_mib'] for s in samples)
    free=min(s['free_mib'] for s in samples)
    if used-min(s['used_mib'] for s in samples) > 128 or max(s['free_mib'] for s in samples)-free > 128:
        raise ValueError('Unstable baseline')
    if used >= EARLY_ABORT:
        raise ValueError('Early-abort threshold reached')
    room=min(free-PHYSICAL_HEADROOM, EARLY_ABORT-SAFETY_HEADROOM-used)
    ceiling=max(0, math.floor((room-overhead_mib)/QUANTUM)*QUANTUM)
    return dict(arena_ceiling_mib=ceiling, requested_mib=requested_mib,
                admitted=requested_mib <= ceiling, baseline_used_mib=used,
                baseline_free_mib=free, overhead_mib=overhead_mib,
                predicted_board_bound_mib=used+requested_mib+overhead_mib,
                remaining_physical_mib=free-requested_mib-overhead_mib,
                early_abort_mib=EARLY_ABORT, hard_stop_mib=HARD_STOP,
                safety_headroom_mib=SAFETY_HEADROOM,
                reason='headroom_permits_target' if requested_mib <= ceiling else 'insufficient_headroom_for_requested_target')
