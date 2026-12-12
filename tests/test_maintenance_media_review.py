import json
from pathlib import Path

import pytest
from PIL import Image


@pytest.mark.parametrize('identity', ['', 'unknown_backend'])
def test_audio_requires_known_identity_and_sanitizes_errors(tmp_path, identity):
    from studio_runtime import audio_kit
    from scripts import generate_audio_kit as worker
    kit = audio_kit.create_audio_kit(tmp_path, name='provenance', prompt='chime', variants=1)
    def http(url, payload, timeout):
        if url.endswith('/generate/sfx'):
            return {'ok': True, 'engine': identity, 'files': [{'fallback_reason': 'password=hidden'}]}
        return {'ok': True}
    with pytest.raises(RuntimeError):
        worker.run_audio_kit_generation(tmp_path, kit['id'], http_post_fn=http)
    saved = audio_kit.get_audio_kit(tmp_path, kit['id'])
    assert saved['status'] == 'failed' and 'hidden' not in saved['error']


def test_locked_voice_anchor_keeps_established_clone_workflow(tmp_path, monkeypatch):
    from studio_runtime import audio_kit, audio_post, voice_identity
    from scripts import generate_audio_kit as worker
    ref = tmp_path / 'reference.wav'; ref.write_bytes(b'stub')
    monkeypatch.setattr(voice_identity, 'get_voice_identity', lambda *a: {'reference_wav_rel': 'reference.wav'})
    monkeypatch.setattr(voice_identity, 'safe_voice_asset_path', lambda *a: ref)
    kit = audio_kit.create_audio_kit(tmp_path, name='anchor', prompt='hello', category='vo',
        engine='qwen3_tts_voicedesign', voice_id='locked', variants=1)
    def http(url, payload, timeout):
        if not url.endswith('/generate/tts'): return {'ok': True}
        assert payload['engine'] == 'qwen3_tts_clone'
        wave = audio_post.write_wav(Path(payload['out_dir']) / 'mock.wav',
            audio_post.synthesize_procedural_vo('hello', sample_rate=24000, seed=1), 24000)
        return {'ok': True, 'engine': 'qwen3_tts_clone', 'files': [{'raw_wav_path': str(wave)}]}
    result = worker.run_audio_kit_generation(tmp_path, kit['id'], http_post_fn=http)
    assert not result['fallback_used']
    take = result['takes'][0]
    assert take['requested_engine'] == 'qwen3_tts_voicedesign'
    assert take['effective_requested_engine'] == take['actual_engine'] == 'qwen3_tts_clone'


@pytest.mark.parametrize('response', [
    {'engine':'stable_audio_open_small', 'files':[{'engine':'stable_audio_open_small', 'actual_engine':'procedural_synth'}]},
    {'engine':'tangoflux', 'files':[{'raw_wav_path':'must-not-be-consumed.wav'}]},
])
def test_conflicting_or_unrequested_backend_output_is_discarded(tmp_path, response):
    from studio_runtime import audio_kit
    from scripts import generate_audio_kit as worker
    kit = audio_kit.create_audio_kit(tmp_path, name='discard', prompt='chime', duration_s=.2,
        variants=1, allow_procedural_fallback=True)
    def http(url, payload, timeout):
        return response if url.endswith('/generate/sfx') else {'ok':True}
    result = worker.run_audio_kit_generation(tmp_path, kit['id'], http_post_fn=http)
    assert result['takes'][0]['actual_engine'] == 'procedural_synth'
    assert result['takes'][0]['fallback_reason']


def test_animation_qa_cache_tracks_reference_metadata_and_board(tmp_path, monkeypatch):
    from studio_runtime import asset_qa as qa
    from studio_runtime import sprite_sheet_ingest as ingest
    job = tmp_path / 'job'; job.mkdir()
    frame = Image.new('RGBA', (64, 64), 'red')
    ingest.ingest_sprite_sheet_animation(job, None, anim_name='idle', pre_sliced_frames=[frame, frame], cleanup_preset='none')
    ref = job / 'source.png'; frame.save(ref)
    (job / 'manifest.json').write_text(json.dumps({'animations': [{'name': 'idle', 'start': 'source.png'}]}), encoding='utf-8')
    assets = [{'id': 'idle', 'kind': 'animation', 'name': 'idle', 'status': 'ready'}]
    count = []
    original = qa.analyze_animation_qa
    def analyze(*a, **k): count.append(1); return original(*a, **k)
    monkeypatch.setattr(qa, 'analyze_animation_qa', analyze)
    def run(): return qa.run_job_qa_sync(job, assets)['assets']['idle']
    first = run(); run(); assert len(count) == 1
    Image.new('RGBA', (64,64), 'blue').save(ref)
    run(); assert len(count) == 2
    meta = job / 'idle_animation.json'
    data = json.loads(meta.read_text()); data['face_focus'] = [.4, .2, .3]
    meta.write_text(json.dumps(data), encoding='utf-8')
    run(); assert len(count) == 3
    board = job / first['qa_metrics']['head_review']['review_file']; board.unlink()
    run(); assert len(count) == 4 and board.is_file()
    ref.unlink(); run(); assert len(count) == 5


@pytest.mark.asyncio
async def test_review_api_persists_explicit_crop_for_action_qa(tmp_path, monkeypatch):
    from aiohttp.test_utils import TestClient, TestServer
    from studio_ui import server as s
    from studio_runtime import sprite_sheet_ingest as ingest, asset_qa
    job = tmp_path / 'actionjob'; job.mkdir()
    frame = Image.new('RGBA', (64, 64), 'red')
    ingest.ingest_sprite_sheet_animation(job, None, anim_name='attack', pre_sliced_frames=[frame, frame], cleanup_preset='none')
    monkeypatch.setattr(s, 'JOBS_ROOT', tmp_path)
    monkeypatch.setattr(s, 'QUEUE_FILE', tmp_path / 'queue.json')
    monkeypatch.setattr(s, '_list_jobs_sync', lambda: [])
    app = s.build_app(s.StudioState()); app.on_startup.clear(); app.on_cleanup.clear()
    async with TestClient(TestServer(app)) as client:
        resp = await client.post('/api/jobs/actionjob/animation_review', json={
            'anim_name':'attack', 'face_focus':[.5,.2,.3], 'include_video':False, 'include_image':False})
        assert resp.status == 200, await resp.text()
    meta = json.loads((job / 'attack_qa_focus.json').read_text())
    assert meta['face_focus'] == [.5,.2,.3]
    result = asset_qa.run_job_qa_sync(job, [{'id':'attack','name':'attack','kind':'animation','status':'ready'}])
    assert result['assets']['attack']['qa_metrics']['head_review']['status'] != 'not_assessed'


@pytest.mark.parametrize('requested', ['attack', 'anim:attack'])
def test_review_crop_never_rewrites_clip_metadata_or_other_clip(tmp_path, requested):
    from studio_runtime import sprite_sheet_ingest as ingest
    job = tmp_path / 'job'; job.mkdir()
    frame = Image.new('RGBA', (64,64), 'red')
    ingest.ingest_sprite_sheet_animation(job, None, anim_name='attack', pre_sliced_frames=[frame,frame], cleanup_preset='none')
    meta = job / 'attack_animation.json'
    data = json.loads(meta.read_text()); data['name'] = 'other'
    meta.write_text(json.dumps(data), encoding='utf-8')
    other = job / 'other_animation.json'; other.write_text('{"preserve":true}', encoding='utf-8')
    before = meta.read_bytes()
    ingest.render_animation_review(tmp_path, 'job', requested, face_focus=[.5,.2,.3], include_video=False)
    assert meta.read_bytes() == before and other.read_text() == '{"preserve":true}'
    assert (job / 'attack_qa_focus.json').is_file()


def test_qa_uses_pinned_profile_when_source_changes(tmp_path, monkeypatch):
    from studio_runtime import asset_qa as qa
    profile = tmp_path / 'saved.json'; profile.write_text('{"pixelColors":200}', encoding='utf-8')
    (tmp_path / 'manifest.json').write_text(json.dumps({'defaults': {'profile':str(profile),
        'pixelArt':32, 'profileSnapshot': {'pixelColors':16}}}), encoding='utf-8')
    Image.new('RGBA', (64,64), 'red').save(tmp_path / 'test.png')
    calls = []
    def analyze(*a, **k):
        calls.append(k); return {'qa_score':100,'qa_grade':'pass','qa_flags':[], 'qa_metrics':{}}
    monkeypatch.setattr(qa, 'analyze_still_qa', analyze)
    qa.run_job_qa_sync(tmp_path, [{'id':'test','name':'test','kind':'still','file':'test.png','status':'ready'}])
    assert calls[0]['max_palette'] == 16
