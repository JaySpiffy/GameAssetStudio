"""/api/state must not stat every job folder: thousands of jobs made each poll take 7-12 s."""
import os
from pathlib import Path

import studio_ui.server as ui_server


def _make_jobs(root: Path, count: int) -> None:
    for i in range(count):
        d = root / f"20261201_{i:06d}_job"
        d.mkdir(parents=True)
        (d / "batch_summary.json").write_text('{"stills_count": 1}', encoding="utf-8")
        os.utime(d, (1_700_000_000 + i, 1_700_000_000 + i))


def test_recent_job_dirs_limits_timestamp_jobs_and_keeps_others(tmp_path, monkeypatch):
    _make_jobs(tmp_path, 120)
    (tmp_path / "char3d_abc").mkdir()
    (tmp_path / "_internal").mkdir()
    monkeypatch.setattr(ui_server, "JOBS_ROOT", tmp_path)
    names = [n for n, _ in ui_server._recent_job_dirs()]
    assert len(names) == ui_server._RECENT_JOB_CANDIDATES + 1
    assert names[0] == "20261201_000119_job" and "char3d_abc" in names and "_internal" not in names
    assert "20261201_000000_job" not in names


def test_list_jobs_and_signature_only_stat_candidates(tmp_path, monkeypatch):
    _make_jobs(tmp_path, 120)
    monkeypatch.setattr(ui_server, "JOBS_ROOT", tmp_path)
    calls = []
    real_stat = os.stat
    monkeypatch.setattr(ui_server.os, "stat", lambda p, *a, **k: (calls.append(str(p)), real_stat(p, *a, **k))[1])
    listed = ui_server._list_jobs_sync()
    assert len(listed) == 40 and listed[0]["job_id"] == "20261201_000119_job"
    sig = ui_server._jobs_root_signature()
    assert len(sig[3]) == ui_server._RECENT_JOB_CANDIDATES
    assert not any("20261201_000000_job" in c for c in calls)


def test_jobs_cache_key_changes_when_a_new_job_finishes(tmp_path, monkeypatch):
    _make_jobs(tmp_path, 5)
    monkeypatch.setattr(ui_server, "JOBS_ROOT", tmp_path)
    before = ui_server._jobs_root_signature()
    new = tmp_path / "20261202_000000_new"
    new.mkdir()
    (new / "batch_summary.json").write_text("{}", encoding="utf-8")
    assert ui_server._jobs_root_signature() != before
