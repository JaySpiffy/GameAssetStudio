import hashlib
import json
from pathlib import Path
import pytest


def test_verification_cache_and_explicit_rehash(tmp_path, monkeypatch):
    from studio_runtime import model_integrity as integrity
    path = tmp_path / 'weight.bin'
    path.write_bytes(b'weights')
    expected = hashlib.sha256(b'weights').hexdigest()
    cache = tmp_path / 'cache.json'
    first = integrity.verify_file(path, 7, expected, cache_path=cache)
    assert first['status'] == 'verified' and not first['cached']
    original = integrity.hash_file
    monkeypatch.setattr(integrity, 'hash_file', lambda p: pytest.fail('Should use cache'))
    assert integrity.verify_file(path, 7, expected, cache_path=cache)['cached']
    monkeypatch.setattr(integrity, 'hash_file', original)
    assert not integrity.verify_file(path, 7, expected, cache_path=cache, rehash=True)['cached']
    path.write_bytes(b'corrupt')
    assert integrity.verify_file(path, 7, expected, cache_path=cache)['status'] == 'checksum_mismatch'
    assert path.read_bytes() == b'corrupt'


def test_missing_hash_size_and_corrupt_cache_are_honest(tmp_path):
    from studio_runtime.model_integrity import verify_file
    path = tmp_path / 'model'; path.write_bytes(b'data')
    assert verify_file(path, 4)['status'] == 'size_only'
    assert verify_file(path, 0)['status'] == 'unverified'
    assert verify_file(path, 3)['status'] == 'size_mismatch'
    assert verify_file(tmp_path/'missing', 3)['status'] == 'missing'
    cache=tmp_path/'cache';cache.write_text('invalid')
    assert verify_file(path, 4, hashlib.sha256(b'data').hexdigest(), cache_path=cache)['status']=='verified'


def test_verify_only_never_downloads_or_changes_weight(tmp_path, monkeypatch, capsys):
    from scripts import download_models as downloader
    path=tmp_path/'weight';path.write_bytes(b'abc')
    monkeypatch.setattr(downloader, 'select_items', lambda *a:[{'id':'test','rel_dest':'weight','expected_bytes':3,'group':'core'}])
    monkeypatch.setattr(downloader, '_download_local_file', lambda *a,**k:pytest.fail('download during verify'))
    assert downloader.main(['--verify-only','--models-dir',str(tmp_path)])==0
    assert 'size_only' in capsys.readouterr().out
    assert path.read_bytes()==b'abc'


def test_existing_wrong_size_is_never_deleted(tmp_path):
    from scripts.download_models import _download_local_file
    path=tmp_path/'weight';path.write_bytes(b'preserve me')
    with pytest.raises(RuntimeError): _download_local_file('http://invalid',path,3)
    assert path.read_bytes()==b'preserve me'


def test_docker_verification_detects_same_size_mutation_without_writes(monkeypatch):
    from types import SimpleNamespace
    from scripts import download_models as downloader
    calls=[]
    digest=hashlib.sha256(b'abc').hexdigest()
    replies=iter(['3:100:100:42',digest+'  weight','3:101:101:42'])
    def run(args,**kwargs):
        calls.append(args)
        assert args[3] in ('stat','sha256sum')
        return SimpleNamespace(returncode=0,stdout=next(replies))
    monkeypatch.setattr(downloader.subprocess,'run',run)
    assert downloader._verify_docker_file('isolated','/weight',3,digest)['status']=='changed_during_verification'
