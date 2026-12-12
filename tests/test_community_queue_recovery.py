import asyncio, json, time
from pathlib import Path
import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image, ImageDraw
import pytest
from unittest.mock import AsyncMock
from studio_runtime.profile_snapshots import pin_manifest_profiles
@pytest.mark.asyncio
async def test_admission_pins_profiles_before_restart_or_profile_deletion(tmp_path,monkeypatch):
    from studio_ui import server as s
    profiles=tmp_path/'profiles';profiles.mkdir();path=profiles/'saved.json'
    path.write_text(json.dumps({'stylePrefix':'saved look','steps':17}))
    monkeypatch.setattr(s,'PROFILES_DIR',profiles);monkeypatch.setattr(s,'QUEUE_FILE',tmp_path/'queue.json')
    monkeypatch.setattr(s,'_list_jobs_sync',lambda:[])
    state=s.StudioState();state.http=None
    state._save_queue_state_async=AsyncMock();state.broadcast=AsyncMock()
    manifest=tmp_path/'manifest.json'
    manifest.write_text(json.dumps({'defaults':{'profile':str(path)},'stills':[{'name':'test','prompt':'chest','out':str(tmp_path/'images')}]}))
    await state.enqueue_batch_job('test','stills',1,manifest,tmp_path/'summary.json',[])
    saved=json.loads(manifest.read_text());path.unlink()
    assert saved['defaults']['profileSnapshot']['steps']==17
    assert not pin_manifest_profiles(saved,tmp_path,profiles)  # restart does not re-read lost source
    # Exercise the actual CLI's profile resolution with no source file present.
    from scripts import studio
    _,prep,_=studio._prepare_batch_image_item(saved['stills'][0],saved['defaults'],tmp_path,0,{},'stills')
    assert prep  # preparation succeeds using the pinned profile
    with pytest.raises(ValueError,match='missing or unreadable'):
        pin_manifest_profiles({'defaults':{'profile':str(path)}},tmp_path,profiles)
