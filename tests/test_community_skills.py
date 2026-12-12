from pathlib import Path
import importlib.util
import re
import pytest
from studio_mcp import server as mcp

ROOT=Path(__file__).resolve().parents[1]


def test_skill_entry_points_and_reference_links_resolve():
    for name in ('game-asset-studio','2d-game-art-direction','godot4-2d-polish-and-shaders'):
        entry=ROOT/'skills'/name/'SKILL.md'
        text=entry.read_text(encoding='utf-8')
        assert text.startswith('---\nname: '+name+'\n') and 'description:' in text.split('---')[1]
        files=[entry,*entry.parent.glob('references/*.md')]
        for path in files:
            for target in re.findall(r'\]\(([^)]+)\)',path.read_text(encoding='utf-8')):
                if '://' not in target and not target.startswith('#') and ' ' not in target:
                    assert (path.parent/target.split('#')[0]).is_file(), (path,target)


def test_modular_skill_is_small_and_documents_current_arguments():
    folder=ROOT/'skills/game-asset-studio'
    entry=(folder/'SKILL.md').read_text(encoding='utf-8')
    assert len(entry.encode()) < 4000
    assert 'release_version' in entry and 'older servers' in entry
    registry={t['name']:t for t in mcp.TOOLS}
    for tool,arg in [('get_job_status','include_history'),('get_studio_status','queue_limit'),
                     ('import_sprite_sheet_animation','pingpong'),('generate_voice_line','allow_procedural_fallback')]:
        assert arg in registry[tool]['inputSchema']['properties']


@pytest.mark.skipif(importlib.util.find_spec('studio_runtime.character_3d_pipeline') is not None,
                    reason='Pro edition documents its own tools; see test_pro_edition_composition.py')
def test_community_skill_docs_do_not_mention_pro_tools():
    folder=ROOT/'skills/game-asset-studio'
    combined='\n'.join(p.read_text(encoding='utf-8') for p in folder.rglob('*.md'))
    for forbidden in ('generate_3d_asset','bake_2d_sprites_from_3d','generate_3d_character','list_providers'):
        assert forbidden not in combined
