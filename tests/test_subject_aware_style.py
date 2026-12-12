import asyncio, json, time
from pathlib import Path
import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image, ImageDraw
import pytest
from studio_runtime import style_guide
from studio_mcp import server as mcp
@pytest.mark.parametrize('prompt',['ornate pedestal','a stone plinth','statue on a base','architectural prop','a ruined tower'])
def test_explicit_architecture_is_not_negated(prompt):
    out=style_guide.subject_aware_negatives('blurry, pedestal, plinth, stone base, platform, walls, extra limbs',prompt)
    assert out=='blurry, extra limbs'

@pytest.mark.parametrize('prompt',['female adventurer','base color texture for a barrel','hero without a pedestal','no stone base, isolated sword'])
def test_ordinary_and_negated_subjects_keep_anti_base_rules(prompt):
    assert style_guide.subject_aware_negatives('pedestal, blurry',prompt)=='pedestal, blurry'

def test_style_bible_compiles_subject_specific_guards_and_mcp_forwards_context(monkeypatch):
    project={'id':'p','style_guide':{'enabled':True,'art_direction':'hand painted fantasy'}}
    generic=style_guide.compile_style_directives(project,asset_category='world_prop',subject_prompt='barrel')
    specific=style_guide.compile_style_directives(project,asset_category='world_prop',subject_prompt='ornate stone pedestal')
    assert 'pedestal' in generic['negative_append'] and 'pedestal' not in specific['negative_append']
    calls=[]
    monkeypatch.setattr(mcp,'_http_json',lambda path:calls.append(path) or {})
    mcp._handle_tool_call('get_project_style_guide',{'project_id':'p','subject_prompt':'stone pedestal'})
    assert calls==['/api/projects/p/style_guide?category=still&subject_prompt=stone+pedestal']
