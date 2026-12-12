"""Slim profile advertisement, discovery, native results, and stdio CLI contracts."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from studio_mcp import server as mcp

SCRIPT = Path(mcp.__file__).resolve()


def call(name, arguments, profile='slim'):
    return mcp._handle_request({'jsonrpc':'2.0','id':1,'method':'tools/call',
        'params':{'name':name,'arguments':arguments}}, profile)['result']


def test_profile_sizes_and_full_registry_unchanged():
    assert mcp.tools_for_profile() is mcp.TOOLS
    full = {t['name'] for t in mcp.TOOLS}
    slim = mcp.tools_for_profile('slim')
    assert len(slim) == len(mcp.SLIM_CORE_TOOLS) + 2
    assert len({t['name'] for t in slim}) == len(slim)
    assert set(mcp.SLIM_CORE_TOOLS) <= full
    assert 'call_studio_tool' not in full
    with pytest.raises(ValueError): mcp.tools_for_profile('invalid')


def test_discovery_is_bounded_and_every_tool_is_discoverable():
    index = mcp.discover_studio_tools()
    assert sum(index['categories'].values()) == len(mcp.TOOLS)
    assert 'tools' not in index
    for tool in mcp.TOOLS:
        result = mcp.discover_studio_tools(tool['name'])
        found = result['tools'][0]
        assert found['name'] == tool['name']
        assert found['inputSchema'] == tool['inputSchema']
    for category in mcp.TOOL_CATEGORIES:
        result = mcp.discover_studio_tools(category=category)
        assert len(result['tools']) <= 20
        assert all(t['category'] == category for t in result['tools'])
    assert mcp.discover_studio_tools('no_such_tool_xyz')['tools'] == []
    assert all(t['category']=='audio' for t in mcp.discover_studio_tools('music', 'audio')['tools'])
    with pytest.raises(ValueError): mcp.discover_studio_tools(category='not-real')


def test_meta_call_preserves_native_image_and_structured_content(monkeypatch):
    seen = []
    original = {'ok':True,'_mcp_image_b64':'aW1hZ2U=', '_mcp_image_mime':'image/png', 'asset_id':'sprite'}
    def handler(name, args):
        seen.append((name,args)); return original
    monkeypatch.setattr(mcp, '_handle_tool_call', handler)
    native = call('render_animation_review', {'job_id':'demo'}, 'full')
    progressive = call('call_studio_tool', {'tool_name':'render_animation_review','arguments':{'job_id':'demo'}})
    assert progressive == native
    assert progressive['content'][1] == {'type':'image','data':'aW1hZ2U=','mimeType':'image/png'}
    assert '_mcp_image_b64' not in progressive['structuredContent']
    assert '_mcp_image_b64' in original
    assert seen == [('render_animation_review',{'job_id':'demo'})]*2


@pytest.mark.parametrize('args', [
    {'tool_name':'call_studio_tool','arguments':{}},
    {'tool_name':'discover_studio_tools','arguments':{}},
    {'tool_name':'__import__','arguments':{}},
    {'tool_name':'list_jobs','arguments':[]},
    {'tool_name':'list_jobs'},
    {'tool_name':[], 'arguments':{}},
])
def test_invalid_meta_calls_never_dispatch(args, monkeypatch):
    monkeypatch.setattr(mcp, '_handle_tool_call', lambda *a: pytest.fail('Invalid call dispatched'))
    assert call('call_studio_tool', args)['isError']


def test_errors_and_unadvertised_calls(monkeypatch):
    def error(*args): raise ValueError('Expected tool failure')
    monkeypatch.setattr(mcp, '_handle_tool_call', error)
    assert call('call_studio_tool', {'tool_name':'list_jobs','arguments':{}}) == call('list_jobs',{},'full')
    assert call('render_animation_review', {})['isError']
    assert call('list_jobs', [])['isError']
    assert call('discover_studio_tools', {'category':[]})['isError']


@pytest.mark.parametrize(('argv','env_profile','expected'), [
    ([],None,len(mcp.TOOLS)), (['--profile','full'],None,len(mcp.TOOLS)),
    (['--profile','slim'],None,len(mcp.SLIM_CORE_TOOLS)+2), ([], 'slim',len(mcp.SLIM_CORE_TOOLS)+2),
    (['--profile','full'],'slim',len(mcp.TOOLS)), (['--profile','slim'],'invalid',len(mcp.SLIM_CORE_TOOLS)+2),
])
def test_real_stdio_profile_selection(argv, env_profile, expected):
    env = dict(os.environ); env.pop('GAME_ASSET_STUDIO_MCP_PROFILE',None)
    if env_profile is not None: env['GAME_ASSET_STUDIO_MCP_PROFILE']=env_profile
    messages = [
        {'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-06-18'}},
        {'jsonrpc':'2.0','method':'notifications/initialized'},
        {'jsonrpc':'2.0','id':2,'method':'tools/list'},
    ]
    proc = subprocess.run([sys.executable,str(SCRIPT),*argv],input='\n'.join(map(json.dumps,messages))+'\n',
        text=True,capture_output=True,env=env,timeout=15)
    assert proc.returncode == 0, proc.stderr
    replies = [json.loads(line) for line in proc.stdout.splitlines()]
    assert len(replies)==2 and replies[0]['result']['protocolVersion']=='2025-06-18'
    assert len(replies[1]['result']['tools'])==expected
    assert not proc.stderr


@pytest.mark.parametrize('argv', [[],['--profile','unknown']])
def test_invalid_configuration_fails_before_stdio(argv):
    proc = subprocess.run([sys.executable,str(SCRIPT),*argv],capture_output=True,text=True,timeout=15,
        env={**os.environ,'GAME_ASSET_STUDIO_MCP_PROFILE':'unknown'})
    assert proc.returncode == 2 and not proc.stdout
    assert 'profile' in proc.stderr
