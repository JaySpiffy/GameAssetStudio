"""Graph-only tests: paired CPU decode diagnostics must not change diffusion."""
import pytest
import inspect
from scripts import studio


def graph():
    return studio.build_wan22_phase_low_prompt('start.png', None, 'walk', 'flicker',
        'high.latent', 512, 512, 21, 16, 3.5, 8, True, 'review', wan_quant='nvfp4')


def test_default_wan_graph_preserves_existing_tiled_decode(monkeypatch):
    monkeypatch.delenv('STUDIO_WAN_DECODE_MODE', raising=False)
    monkeypatch.delenv('STUDIO_WAN_SAVE_FINAL_LATENT', raising=False)
    result = graph()
    assert result['8']['class_type'] == 'VAEDecodeTiled'
    assert not any(n['class_type'] == 'SaveLatent' for n in result.values())


def test_paired_decode_uses_same_final_latent_without_changing_sampler(monkeypatch):
    before = graph()
    monkeypatch.setenv('STUDIO_WAN_SAVE_FINAL_LATENT', '1')
    monkeypatch.setenv('STUDIO_WAN_DECODE_MODE', 'full')
    after = graph()
    assert after['58'] == before['58']
    assert after['8'] == {'class_type': 'VAEDecode', 'inputs': {'samples': ['58', 0], 'vae': ['39', 0]}}
    saved = [n for n in after.values() if n['class_type'] == 'SaveLatent']
    assert len(saved) == 1 and saved[0]['inputs']['samples'] == ['58', 0]
    assert saved[0]['inputs']['filename_prefix'] == 'review_final'


def test_invalid_decode_control_fails_before_queueing(monkeypatch):
    monkeypatch.setenv('STUDIO_WAN_DECODE_MODE', 'typo')
    with pytest.raises(ValueError, match='STUDIO_WAN_DECODE_MODE'):
        graph()


def test_strict_cpu_mode_changes_only_decoder(monkeypatch):
    monkeypatch.setenv('STUDIO_WAN_DECODE_MODE', 'tiled')
    before = graph()
    monkeypatch.setenv('STUDIO_WAN_DECODE_MODE', 'full_cpu_strict')
    after = graph()
    assert after['8']['class_type'] == 'StudioStrictCPUVAEDecode'
    assert after['8']['inputs'] == {'samples': ['58', 0], 'vae': ['39', 0]}
    assert {k:v for k,v in after.items() if k != '8'} == {k:v for k,v in before.items() if k != '8'}


@pytest.mark.parametrize('name', ['build_wan22_video_prompt', 'build_wan22_phase_low_prompt',
    'build_wan22_fun_control_prompt', 'build_wan22_fun_control_phase_low_prompt', 'build_wan_vace_prompt'])
def test_all_shared_wan_paths_use_strict_decoder(monkeypatch, name):
    monkeypatch.setenv('STUDIO_WAN_DECODE_MODE', 'full_cpu_strict')
    builder = getattr(studio, name)
    values = dict(start_name='start.png', end_name=None, ref_image_name='start.png',
        control_frame_names=['pose.png'], prompt_text='walk', negative_text='flicker',
        seed=1, width=512, height=512, frames=21, steps=16, cfg=3.5, shift=8,
        no_lightning=True, prefix='test', latent_input_name='high.latent',
        precomputed_pos_rel='positive.pt', precomputed_neg_rel='negative.pt')
    args = {k:values[k] for k,p in inspect.signature(builder).parameters.items()
        if p.default is inspect.Parameter.empty}
    result = builder(**args)
    assert result['8']['class_type'] == 'StudioStrictCPUVAEDecode'
