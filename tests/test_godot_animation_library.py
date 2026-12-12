"""Load the existing Community rig export in Godot, without a renderer or GPU."""
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from studio_runtime import animation_rig, modular_character_exporters


def test_godot_imported_rig_library_contains_playable_walk(tmp_path):
    executable = os.environ.get('GODOT_BIN') or shutil.which('godot')
    if not executable:
        pytest.skip('Set GODOT_BIN to run the native, headless Godot export regression')
    rig = animation_rig.BUILTIN_RIGS['humanoid_standard']
    resource = modular_character_exporters._build_godot_rig_animation_library_tres(
        rig, 160, {bone['id']: 'Skeleton2D/' + bone['id'] for bone in rig['bones']})
    (tmp_path / 'rig.tres').write_text(resource, encoding='utf-8')
    (tmp_path / 'project.godot').write_text('config_version=5\n', encoding='utf-8')
    (tmp_path / 'check.gd').write_text('''extends SceneTree
func _init():
    var library = load("res://rig.tres") as AnimationLibrary
    if library == null or not library.has_animation("walk"):
        printerr("Missing exported walk animation")
        quit(2)
        return
    var walk = library.get_animation("walk")
    if walk.length <= 0 or walk.get_track_count() == 0:
        quit(3)
        return
    print("GODOT_COMMUNITY_WALK_OK tracks=", walk.get_track_count())
    quit(0)
''', encoding='utf-8')
    run = subprocess.run([executable, '--headless', '--path', str(tmp_path),
                          '--script', 'check.gd', '--quit-after', '120'],
                         capture_output=True, text=True, timeout=30)
    assert run.returncode == 0 and 'GODOT_COMMUNITY_WALK_OK' in run.stdout, run.stdout + run.stderr
