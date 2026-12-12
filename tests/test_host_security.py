import asyncio
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from studio_ui import server as ui
from studio_audio import server as audio
from studio_runtime.http_security import allowed_request_host, request_host_is_allowed
from multidict import CIMultiDict


@pytest.mark.parametrize('host', ['', 'localhost:999999','localhost:bad','localhost:', 'localhost/evil',
    'attacker.invalid@localhost','localhost\\attacker.invalid','localhost,attacker.invalid','localhost?evil',
    'localhost#evil','local host','localhost\r\nX: y','[::1', '127.0.0.1.attacker.invalid'])
def test_malformed_and_spoofed_authorities_rejected(host):
    assert allowed_request_host(host) is False


def test_duplicate_missing_host_and_implicit_wildcards_rejected(monkeypatch):
    assert not request_host_is_allowed(CIMultiDict())
    assert not request_host_is_allowed(CIMultiDict([('Host','localhost'),('Host','attacker.invalid')]))
    monkeypatch.setenv('STUDIO_ALLOWED_HOSTS','*.example.test,*')
    assert not allowed_request_host('attacker.example.test')


@pytest.mark.parametrize('kind', ['ui','audio'])
def test_get_host_blocks_rebinding_and_keeps_explicit_clients(kind,monkeypatch):
    async def scenario():
        monkeypatch.setattr(audio,'_torch_cuda_stats',lambda:{})
        if kind=='ui':
            state=ui.StudioState();app=ui.build_app(state);path='/api/state'
        else:app=audio.build_audio_app();path='/health'
        app.on_startup.clear();app.on_cleanup.clear()
        async with TestClient(TestServer(app)) as client:
            assert (await client.get(path)).status==200
            assert (await client.get(path,headers={'Host':'attacker.invalid'})).status==403
            assert (await client.get(path,headers={'Host':'localhost.attacker.invalid'})).status==403
            assert (await client.get(path,headers={'Host':'attacker.invalid','X-Forwarded-Host':'localhost'})).status==403
            for host in ('localhost:8190','127.0.0.1:8190','[::1]:8190','192.168.1.20:8190','studio-ui:8190','studio-audio:8192'):
                assert (await client.get(path,headers={'Host':host})).status==200,host
            monkeypatch.setenv('STUDIO_ALLOWED_HOSTS','studio.example.test')
            assert (await client.get(path,headers={'Host':'STUDIO.EXAMPLE.TEST:8190'})).status==200
            assert (await client.get(path,headers={'Host':'studio.example.test.attacker.invalid'})).status==403
            monkeypatch.setenv('STUDIO_ALLOWED_ORIGINS','https://existing.example.test:8443')
            assert (await client.get(path,headers={'Host':'existing.example.test:8190'})).status==200
    asyncio.run(scenario())
