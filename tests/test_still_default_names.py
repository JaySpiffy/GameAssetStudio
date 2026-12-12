"""Still file names follow the profile: a chest from a prop profile is not "creature_01"."""
import json
from pathlib import Path

import studio_ui.server as ui_server

PROFILES = Path(__file__).resolve().parents[1] / "profiles"


def _prefix(profile: str) -> str:
    return ui_server._default_name_prefix(json.loads((PROFILES / profile).read_text(encoding="utf-8")))


def test_default_names_follow_profile_category():
    assert _prefix("hd2d_monster_sprite.json") == "creature"  # character profiles unchanged
    assert _prefix("world_prop_sprite.json") == "prop"
    assert _prefix("arcade_stage_backdrop.json") == "backdrop"
    assert _prefix("custom_ui_icon.json") == "icon"
    assert _prefix("topdown_scifi_rts.json") == "asset"
    assert ui_server._default_name_prefix([]) == "asset"


def test_explicit_names_and_numbering_still_win():
    items = ui_server._parse_prompt_lines("wooden chest\nbarrel: an oak barrel\nwooden chest", "prop")
    assert [name for name, _ in items] == ["prop_01", "barrel", "prop_03"]
    assert ui_server._parse_prompt_lines("a wolf")[0][0] == "creature_01"
