"""Shared regression contract: additional edition tools are allowed."""
import json
from pathlib import Path
from studio_mcp import server as mcp


def test_all_legacy_tools_and_input_contracts_remain_available():
    baseline=json.loads((Path(__file__).parent/'fixtures/community_v120_tools.json').read_text())
    registry={tool['name']:tool for tool in mcp.TOOLS}
    assert len(registry)==len(mcp.TOOLS)
    for original in baseline:
        current=registry[original['name']]
        before=original['inputSchema'];after=current['inputSchema']
        assert after.get('required',[])==before.get('required',[])
        for key,value in before.get('properties',{}).items():
            now=dict(after['properties'][key])
            if key == "cell_size" and original["name"] in {"generate_directional_character", "batch_directional_characters"}:
                # Only the upper bound widened. All previously valid values remain valid.
                assert value["maximum"] == 384 and now["maximum"] == 512
                now["maximum"] = value["maximum"]
            if key == "design_system" and "properties" in now:
                options=now.pop("properties")
                assert set(options)=={"geometry_style"}
                from studio_runtime.ui_kit import ALLOWED_GEOMETRY_STYLES
                assert set(options["geometry_style"]["enum"])==ALLOWED_GEOMETRY_STYLES
                assert not now.get("required")
            if original["name"] == "animate_sprite" and key == "motion_control":
                assert "walkers" in now["description"]
                now["description"] = value["description"]
            if original["name"] == "batch_animate_sprites" and key == "items":
                # Optional per-item controls are additive. Compare every
                # previous field and the complete required list without mutation.
                item = dict(now["items"])
                fields = dict(item["properties"])
                assert fields.pop("body_type") == after["properties"]["body_type"]
                assert fields.pop("allow_identical_poses")["default"] is False
                now["items"] = {**item, "properties": fields}
            # An edition may add enum choices (e.g. Pro's online_api backend) but never remove one.
            if 'enum' in value and 'enum' in now:
                assert set(value['enum'])<=set(now['enum']), (original['name'],key)
                now['enum']=value['enum']
            assert now==value, (original['name'],key)
        assert mcp.discover_studio_tools(original['name'])['tools'][0]['name']==original['name']


def test_structured_setup_error_and_native_images_survive_dispatch(monkeypatch):
    def error(*args,**kwargs):
        raise mcp.StudioHTTPError(503,{'error':'local_preflight_failed','message':'wrong mount','retryable':True})
    monkeypatch.setattr(mcp,'_http_json',error)
    message={'id':1,'method':'tools/call','params':{'name':'call_studio_tool','arguments':{'tool_name':'generate_stills','arguments':{'prompts':['a barrel']}}}}
    result=mcp._handle_request(message,'slim')['result']
    assert result['isError'] and result['structuredContent']['http_status']==503
    assert result['structuredContent']['retryable']
