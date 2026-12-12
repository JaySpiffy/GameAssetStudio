import pytest
from studio_runtime.audio_readiness import known_checkpoint_security, engine_readiness


@pytest.mark.parametrize('version,count', [('2.4.0+cu121',2), ('2.6.0',1), ('2.9.1',1),
    ('2.10.0+cu128',0), ('2.14.1+cu130',1), ('2.14.2',1), ('2.15.0',0)])
def test_known_advisories_distinguished_from_import_success(version, count):
    result = known_checkpoint_security({'torch':version})
    assert len(result['advisories']) == count
    assert result['status'] == ('known_vulnerability' if count else 'no_listed_advisory_match')


def test_missing_version_never_claims_security_clearance():
    assert known_checkpoint_security({})['status'] == 'unverified'


def test_legacy_profile_receipt_remains_compatible_but_warns(tmp_path):
    deps = {'status':'cpu_imports_verified','missing':[],'conflicts':[],'versions':{'torch':'2.6.0'}}
    report = engine_readiness('chatterbox', {'license_tier':'mit','local_subdir':'chatterbox'}, tmp_path, deps)
    assert report['dependencies'] is deps
    assert report['status'] == 'requires_attention'
    assert 'known_dependency_security_vulnerability' in report['issues']
    assert report['security']['advisories'] == ['GHSA-63cw-57p8-fm3p']


def test_procedural_engine_does_not_inherit_unused_torch_warning(tmp_path):
    deps = {'status':'available_not_import_tested','missing':[],'conflicts':[],'versions':{'torch':'2.4.0'}}
    report = engine_readiness('procedural_synth', {'license_tier':'cc0_procedural'}, tmp_path, deps)
    assert report['security']['status'] == 'not_applicable'
    assert report['status'] == 'ready_for_load_check'
