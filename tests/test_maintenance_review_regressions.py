import hashlib
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest


def test_cache_never_replaces_another_weight_or_user_file(tmp_path):
    from studio_runtime.model_integrity import verify_file
    weight = tmp_path / 'weight'; weight.write_bytes(b'abc')
    for leaf, content in [('other.safetensors', b'weights'), ('settings.json', b'{"version":1,"entries":{}}')]:
        other = tmp_path / leaf; other.write_bytes(content)
        assert verify_file(weight, 3, hashlib.sha256(b'abc').hexdigest(), cache_path=other)['status'] == 'verified'
        assert other.read_bytes() == content


def test_downloader_serializes_destination_and_recovers_complete_stage(tmp_path, monkeypatch):
    from scripts import download_models as d
    target = tmp_path / 'weight'
    target.with_name('weight.part').write_bytes(b'abc')
    monkeypatch.setattr(d.urllib.request, 'urlopen', lambda *a, **k: pytest.fail('Complete staging file should not download again'))
    with d._destination_lock(target):
        with pytest.raises(RuntimeError, match='locked'):
            d._download_local_file('https://invalid', target, 3)
    d._download_local_file('https://invalid', target, 3)
    assert target.read_bytes() == b'abc'


def test_downloader_rejects_linked_stage(tmp_path):
    import os
    from scripts import download_models as d
    published = tmp_path / 'existing'; published.write_bytes(b'abc')
    os.link(published, tmp_path / 'weight.part')
    with pytest.raises(RuntimeError, match='linked'):
        d._download_local_file('https://invalid', tmp_path / 'weight', 3)
    assert published.read_bytes() == b'abc'


@pytest.mark.parametrize('line', ['password=hidden', 'access_token=hidden', 'Authorization: Basic hidden', 'Authorization: Bearer hidden'])
def test_common_credentials_redacted(line):
    from studio_runtime.log_summary import _redact_log_line
    assert 'hidden' not in _redact_log_line(line)


@pytest.mark.parametrize('line,secret', [('password="two words"', 'words'), ('{"api_key":"abc,def"}', 'def'), ("password='two words'", 'words')])
def test_entire_quoted_credentials_are_redacted(line, secret):
    from studio_runtime.log_summary import _redact_log_line
    assert secret not in _redact_log_line(line)


def test_summary_redacts_before_truncating_quoted_values():
    from studio_runtime.log_summary import error_summary
    line = 'ValueError: password="first ' + ('secret ' * 120) + 'last"'
    assert 'secret' not in ' '.join(error_summary([line]))


def test_wait_for_historical_job_redacts_persisted_errors(monkeypatch):
    from studio_mcp import server as m
    def http(path, **kwargs):
        if path.startswith('/api/job_state'):
            return {'queried_item': {'job_id': 'old', 'status': 'failed', 'error': 'password=hidden ' + 'x' * 2000}}
        return {'assets': [], 'error_summary': ['Error: access_token=hidden']}
    monkeypatch.setattr(m, '_http_json', http)
    result = m._handle_tool_call('wait_for_job', {'job_id': 'old', 'timeout_s': 1})
    assert 'hidden' not in json.dumps(result)
    assert len(result['error']) <= 1000


def test_queue_discovery_uses_fifo_and_complete_counts(tmp_path, monkeypatch):
    from studio_ui import server as s
    from studio_mcp import server as m
    monkeypatch.setattr(s, 'QUEUE_FILE', tmp_path / 'queue.json')
    monkeypatch.setattr(s, '_list_jobs_sync', lambda: [])
    state = s.StudioState()
    state.queue_items = [{'job_id': f'h{i}', 'status': 'complete'} for i in range(12)] + [
        {'job_id': f'q{i}', 'status': 'queued'} for i in range(100)]
    assert len(state.queue_snapshot()['items']) == 40  # unchanged dashboard contract
    snap = state.queue_snapshot(discovery=True)
    result = m._status_queue(snap, {'queue_limit': 1})
    assert result['items'][0]['queue_position'] == 1
    assert result['queued_items_omitted'] == 99
    assert result['history_items_omitted'] == 12
    assert len(m._status_queue(snap, {'queue_limit': 100})['items']) == 100


@pytest.mark.parametrize('override', [None, ''])
def test_explicit_empty_profile_clears_pinned_default(tmp_path, override):
    from scripts import studio
    raw = {'name': 'pedestal', 'prompt': 'stone pedestal', 'out': str(tmp_path), 'profile': override}
    defaults = {'profile': 'missing.json', 'profileSnapshot': {'steps': 37, 'stylePrefix': 'unwanted'}}
    _, prepared, _ = studio._prepare_batch_image_item(raw, defaults, tmp_path, 0, {}, 'stills')
    assert 'unwanted' not in str(prepared)


def test_profile_negatives_filtered_at_final_assembly_but_explicit_override_kept(tmp_path):
    from scripts import studio
    raw = {'name': 'pedestal', 'prompt': 'stone pedestal', 'out': str(tmp_path)}
    defaults = {'profileSnapshot': {'negativePrompt': 'pedestal, blurry'}}
    _, prepared, _ = studio._prepare_batch_image_item(raw, defaults, tmp_path, 0, {}, 'stills')
    assert prepared['negative_prompt'] == 'blurry'
    _, prepared, _ = studio._prepare_batch_image_item({**raw, 'negative': 'pedestal, blurry'}, defaults, tmp_path, 0, {}, 'stills')
    assert prepared['negative_prompt'] == 'pedestal, blurry'
