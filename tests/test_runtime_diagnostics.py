import asyncio, json, time
from pathlib import Path
import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image, ImageDraw
import pytest
from studio_runtime import runtime_diagnostics as diagnostics
from studio_runtime import video_workflow_adapters as video
def test_error_header_survives_tensor_tail_and_masks_credentials():
    lines = ["AttributeError: broken encoder api_key=sk-testsecret123456789", *["tensor([1, 2, 3])"] * 160]
    tail = diagnostics.readable_log_tail(lines)
    assert tail[0].startswith("AttributeError:") and len(tail) <= 30
    assert "sk-testsecret" not in tail[0]
    recent = diagnostics.readable_log_tail(['ValueError: {"api_key": "private-example-value"}', 'Authorization: Bearer private-auth-value'])
    assert "private-example-value" not in " ".join(recent)
    assert "private-auth-value" not in " ".join(recent)

def test_unprobed_video_status_is_unknown():
    result = video.list_video_workflows(probe_comfy=False)
    assert result["capabilities"]["comfy_reachable"] is None
    assert result["backends"][0]["ready"] is None

@pytest.mark.parametrize("shared", [True, False])
@pytest.mark.parametrize('models_present', [True, False])
def test_preflight_proves_shared_bytes_and_cleans_up(tmp_path, shared, models_present):
    async def scenario():
        output = tmp_path / "output"; inputs = tmp_path / "input"; models = tmp_path / "models"
        if models_present:
            (models / "vae").mkdir(parents=True); (models / "vae" / "model.safetensors").write_bytes(b"model")
        app = web.Application()
        async def stats(request): return web.json_response({"devices": []})
        async def view(request):
            path = (output if request.query["type"] == "output" else inputs) / request.query["filename"]
            if shared and path.is_file(): return web.Response(body=path.read_bytes(), content_type="image/png")
            raise web.HTTPNotFound()
        app.router.add_get('/queue', stats); app.router.add_get('/view', view)
        async with TestServer(app) as server, aiohttp.ClientSession() as session:
            result = await diagnostics.local_preflight(session, str(server.make_url('')).rstrip('/'), output, inputs, models)
        assert result["ok"] is shared
        assert not list(output.glob('studio_preflight_*')) and not list(inputs.glob('studio_preflight_*'))
    asyncio.run(scenario())

def test_video_probe_timeout_is_unknown_not_offline(monkeypatch):
    def timeout(*args, **kwargs): raise TimeoutError()
    monkeypatch.setattr(video, "_http_get_json", timeout)
    result = video.list_video_workflows()
    assert result["capabilities"]["comfy_reachable"] is None
    assert result["capabilities"]["probe_error"] == "TimeoutError"
    assert result["backends"][0]["ready"] is None

def test_build_fingerprint_detects_dirty_source(tmp_path):
    (tmp_path / "scripts").mkdir(); path = tmp_path / "scripts" / "studio.py"
    path.write_text("old")
    old = diagnostics.build_identity(tmp_path)
    path.write_text("new")
    assert old != diagnostics.build_identity(tmp_path)

def test_alternate_and_custom_models_are_not_rejected(tmp_path):
    for manifest in ({'stills':[{'model':'custom.safetensors'}]}, {'animations':[{'videoBackend':'custom_workflow'}]}):
        assert not any(c.get('blocking') for c in diagnostics.model_role_checks(tmp_path,manifest))


def test_expired_or_different_mounts_cannot_reuse_busy_proof(tmp_path):
    class Response:
        async def __aenter__(self): raise TimeoutError()
        async def __aexit__(self,*args): pass
    class Session:
        def get(self,*args,**kwargs): return Response()
    models=tmp_path/'models';(models/'vae').mkdir(parents=True);(models/'vae/x').touch()
    inputs=tmp_path/'input';outputs=tmp_path/'output'
    prior={'ok':True,'checked_at':time.time(),'identity':['http://engine',str(outputs.resolve()),str(inputs.resolve())]}
    def check(previous,busy=True):
        return asyncio.run(diagnostics.local_preflight(Session(),'http://engine',outputs,inputs,models,busy=busy,previous=previous))
    assert check(prior)['ok']
    assert not check(prior,False)['ok']
    assert not check({**prior,'checked_at':time.time()-301})['ok']
    assert not check({**prior,'checked_at':time.time()+301})['ok']
    assert not check({**prior,'identity':['different']})['ok']
    assert not list(outputs.glob('studio_preflight_*'))


@pytest.mark.asyncio
async def test_doctor_route_is_available_without_generation(tmp_path,monkeypatch):
    from aiohttp.test_utils import TestClient
    from studio_ui import server as ui
    async def preflight(*args,**kwargs): return {'ok':True,'checks':[{'check':'shared_output','ok':True}]}
    monkeypatch.setattr(diagnostics,'local_preflight',preflight)
    monkeypatch.setattr(ui,'QUEUE_FILE',tmp_path/'queue.json')
    state=ui.StudioState();app=ui.build_app(state)
    app.on_startup.clear();app.on_cleanup.clear()
    async with TestClient(TestServer(app)) as client:
        result=await (await client.get('/api/doctor')).json()
    assert result['ok'] and result['runtime_build']['server']['release_version']==diagnostics.RELEASE_VERSION
