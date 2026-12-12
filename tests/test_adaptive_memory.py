import pytest
from studio_runtime.adaptive_memory import plan_arena


def rows(total=16303, used=2538, free=13458):
    return [dict(uuid='gpu',total_mib=total,used_mib=used,free_mib=free,
                 monotonic_s=10+i*.2) for i in range(12)]


def plan(samples=None, **kw):
    opts=dict(now=12.25,expected_uuid='gpu',overhead_mib=1024,requested_mib=10240)
    opts.update(kw)
    return plan_arena(rows() if samples is None else samples, **opts)


def test_recorded_baseline_permits_ten_gib():
    p=plan()
    assert p['admitted'] and p['arena_ceiling_mib']==10240
    assert p['predicted_board_bound_mib']==13802
    assert p['early_abort_mib']==14500 and p['hard_stop_mib']==15500


def test_no_universal_eight_or_ten_gib_ceiling():
    p=plan(rows(24576,1000,23000),requested_mib=11776)
    assert p['admitted'] and p['arena_ceiling_mib']==11776


def test_low_memory_uses_actual_free_and_does_not_fake_a_smaller_gpu_pass():
    p=plan(rows(8192,1000,6000))
    assert not p['admitted'] and p['arena_ceiling_mib']==4352
    assert p['requested_mib']==10240  # no hidden downsizing/CPU retry


def test_driver_reserved_memory_not_counted_twice():
    assert plan()['admitted']  # used+free < total is valid


def test_larger_measured_overhead_and_busy_board_reduce_budget():
    assert not plan(overhead_mib=1536)['admitted']
    assert not plan(rows(16303,3500,12496))['admitted']


@pytest.mark.parametrize('used,admitted',[(2724,True),(2725,False)])
def test_exact_ten_gib_admission_boundary(used,admitted):
    assert plan(rows(16303,used,15996-used))['admitted'] is admitted


@pytest.mark.parametrize('field,value',[('used_mib',float('nan')),('free_mib',float('inf')),
 ('used_mib',True),('free_mib',-1),('free_mib',16000),('total_mib',0),('uuid','another')])
def test_bad_telemetry_is_rejected(field,value):
    data=rows();data[-1][field]=value
    with pytest.raises(ValueError):plan(data)


@pytest.mark.parametrize('kwargs',[dict(now=13),dict(now=12),dict(overhead_mib=-1),
 dict(overhead_mib=float('nan')),dict(requested_mib=True),dict(requested_mib=10241)])
def test_bad_or_stale_parameters_fail(kwargs):
    with pytest.raises(ValueError):plan(**kwargs)


def test_unstable_and_missing_samples_fail():
    data=rows();data[-1]['used_mib']+=129;data[-1]['free_mib']-=129
    with pytest.raises(ValueError):plan(data)
    with pytest.raises(ValueError):plan(rows()[3:])
    with pytest.raises(ValueError):plan(rows()[::3])
    with pytest.raises(ValueError):plan([])


def test_rounds_down_never_up():
    p=plan(rows(16303,2600,13396))
    assert p['arena_ceiling_mib']==10240
    assert p['baseline_used_mib']+p['arena_ceiling_mib']+p['overhead_mib']+512 <= 14500
