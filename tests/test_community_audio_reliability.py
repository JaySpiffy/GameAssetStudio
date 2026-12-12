import asyncio, json, time
from pathlib import Path
import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image, ImageDraw
import pytest
from studio_runtime import audio_kit, audio_post
from scripts import generate_audio_kit as worker

@pytest.mark.parametrize('name,args', [
    ('generate_sfx', {'name':'a','prompt':'bell'}),
    ('batch_generate_sfx', {'name':'a','cues':[]}),
    ('generate_voice_line', {'name':'a','text':'Hello'}),
    ('batch_generate_dialogue', {'name':'a','lines':[]}),
    ('generate_music_track', {'name':'a','prompt':'calm'}),
])
def test_all_audio_tools_forward_explicit_fallback(name, args, monkeypatch):
    from studio_mcp import server as mcp
    tool=next(t for t in mcp.TOOLS if t['name']==name)
    assert tool['inputSchema']['properties']['allow_procedural_fallback']['default'] is False
    monkeypatch.setattr(mcp,'_http_json',lambda path,method='GET',body=None:body)
    assert mcp._handle_tool_call(name,{**args,'allow_procedural_fallback':True})['allow_procedural_fallback'] is True

@pytest.mark.parametrize('response',['exception','empty','substitution'])
def test_neural_audio_default_fails_on_missing_or_substituted_output(tmp_path,response):
    kit=audio_kit.create_audio_kit(tmp_path,name='Fidelity',prompt='relic chime',variants=1)
    calls=[]
    def http(url,payload,timeout):
        calls.append(url)
        if not url.endswith('/generate/sfx'):return {'ok':True}
        assert payload['allow_procedural_fallback'] is False
        if response=='exception':raise RuntimeError('Selected engine weights missing')
        if response=='empty':return {'ok':True,'engine':kit['engine'],'files':[]}
        return {'ok':True,'engine':'procedural_synth','files':[{'fallback_reason':'weights missing'}]}
    with pytest.raises(RuntimeError):worker.run_audio_kit_generation(tmp_path,kit['id'],http_post_fn=http)
    saved=audio_kit.get_audio_kit(tmp_path,kit['id'])
    assert saved['status']=='failed' and saved['requested_engine']=='stable_audio_open_small'
    assert calls[-1].endswith('/unload')

def test_opt_in_fallback_preserves_reason_and_requested_engine(tmp_path):
    kit=audio_kit.create_audio_kit(tmp_path,name='Opt in',prompt='chime',variants=1,allow_procedural_fallback=True)
    def http(url,payload,timeout):
        if not url.endswith('/generate/sfx'):return {'ok':True}
        arr=audio_post.synthesize_procedural_sfx('chime',duration_s=.2,seed=1)
        wav=audio_post.write_wav(Path(payload['out_dir'])/'mock.wav',arr,44100)
        return {'ok':True,'engine':'procedural_synth','files':[{'raw_wav_path':str(wav),'fallback_reason':'weights not installed'}]}
    done=worker.run_audio_kit_generation(tmp_path,kit['id'],http_post_fn=http)
    assert done['delivery_status']=='fallback'
    assert done['fallbacks'][0]['reason']=='weights not installed'
    assert done['takes'][0]['requested_engine']=='stable_audio_open_small'
    assert done['takes'][0]['actual_engine']=='procedural_synth'
