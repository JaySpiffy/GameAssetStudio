"""Edition-specific packaging contract; shared regression tests live separately."""
import importlib.util
import pytest

# Community packaging contract. A Pro build installs the private modules and is
# covered by tests/test_pro_edition_composition.py instead.
pytestmark = pytest.mark.skipif(importlib.util.find_spec('studio_runtime.character_3d_pipeline') is not None,
                                reason='Pro edition build; see test_pro_edition_composition.py')
import json
from pathlib import Path
from studio_mcp import server as mcp


def test_community_registry_has_only_baseline_plus_diagnostics():
    baseline=json.loads((Path(__file__).parent/'fixtures/community_v120_tools.json').read_text())
    assert {t['name'] for t in mcp.TOOLS} == {t['name'] for t in baseline} | {'run_readiness_diagnostics'}
    assert len(mcp.TOOLS)==127
    assert len(mcp.tools_for_profile('slim'))==22
    assert '3d' not in mcp.TOOL_CATEGORIES
    for tool in mcp.TOOLS:
        assert not {'provider','provider_model','video_provider_model'} & tool['inputSchema'].get('properties',{}).keys()


def test_production_imports_do_not_load_private_modules():
    from studio_ui import server
    import sys
    assert not any(name.startswith(('studio_runtime.character_3d','studio_runtime.mesh_3d','studio_runtime.online_',
                                     'studio_ui.character_3d','studio_ui.mesh_3d','studio_ui.online_')) for name in sys.modules)
    routes={resource.canonical for resource in server.build_app(server.StudioState()).router.resources()}
    assert not any('/characters_3d' in route or '/mesh_3d' in route or '/providers' in route for route in routes)
