"""Collect installed dependency notices without importing frameworks or models.

Run at audio image build time and retain the resulting directory in the image.
An inventory is evidence for review, not a blanket licensing clearance.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as metadata
import json
from pathlib import Path
import re
import subprocess


def supplemental_notice(name: str, version: str, root: Path) -> dict | None:
    """Use a recovered notice only for its audited exact distribution version."""
    canonical = re.sub(r'[-_.]+', '-', name).lower()
    if canonical != 'gradio-client' or version != '2.2.0':
        return None
    folder = root / 'gradio-client-2.2.0'
    notice = folder / 'LICENSE'
    provenance = folder / 'PROVENANCE.json'
    if not notice.is_file() or not provenance.is_file():
        raise RuntimeError('Audited gradio-client 2.2.0 notice bundle is missing')
    receipt = json.loads(provenance.read_text(encoding='utf-8'))
    expected = 'c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4'
    if hashlib.sha256(notice.read_bytes()).hexdigest() != expected:
        raise RuntimeError('Audited gradio-client notice checksum mismatch')
    if receipt.get('package') != canonical or receipt.get('version') != version:
        raise RuntimeError('Audited gradio-client notice version mismatch')
    return {'source': notice, 'provenance': provenance, 'sha256': expected}


def collect(destination: Path) -> dict:
    destination.mkdir(parents=True, exist_ok=False)
    packages = []
    for dist in sorted(metadata.distributions(), key=lambda d: d.metadata.get('Name', '').lower()):
        name = dist.metadata.get('Name') or 'unknown'
        slug = re.sub(r'[^a-zA-Z0-9_.-]', '_', name + '-' + dist.version)
        notices = []
        for relative in dist.files or []:
            filename = Path(str(relative)).name.lower()
            if not (filename.startswith(('license', 'licence', 'copying', 'notice', 'copyright'))):
                continue
            source = Path(dist.locate_file(relative))
            if not source.is_file():
                continue
            data = source.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            target = destination / 'python' / slug / (digest[:12] + '-' + source.name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            notices.append({'path': target.relative_to(destination).as_posix(), 'sha256': digest})
        recovered = supplemental_notice(name, dist.version, Path(__file__).resolve().parent/'audio_notices')
        if recovered:
            target = destination/'python'/slug/'recovered-LICENSE'
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(recovered['source'].read_bytes())
            receipt = target.with_name('recovered-PROVENANCE.json')
            receipt.write_bytes(recovered['provenance'].read_bytes())
            notices.append({'path': target.relative_to(destination).as_posix(),
                'sha256': recovered['sha256'], 'provenance': receipt.relative_to(destination).as_posix()})
        packages.append({'name': name, 'version': dist.version,
            'license_expression': dist.metadata.get('License-Expression'),
            'license_metadata': dist.metadata.get('License'),
            'project_urls': dist.metadata.get_all('Project-URL') or [],
            'home_page': dist.metadata.get('Home-page'), 'notices': notices,
            'review_required': not bool(notices)})
    system = []
    docs = Path('/usr/share/doc')
    if docs.is_dir():
        for source in sorted(docs.glob('*/copyright')):
            if source.is_file():
                data = source.read_bytes()
                target = destination/'debian'/source.parent.name/'copyright'
                target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(data)
                system.append({'package_directory':source.parent.name,
                    'notice':target.relative_to(destination).as_posix(), 'sha256':hashlib.sha256(data).hexdigest()})
        run = subprocess.run(['dpkg-query','-W','-f=${binary:Package}\t${Version}\n'], capture_output=True, text=True, check=True)
        (destination/'debian-packages.tsv').write_text(run.stdout, encoding='utf-8')
    ace = Path('/opt/ACE-Step-1.5')
    source_notices = []
    if ace.is_dir():
        for source in ace.glob('LICENSE*'):
            if source.is_file():
                target = destination/'ace-step'/source.name
                target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(source.read_bytes())
                source_notices.append(target.relative_to(destination).as_posix())
    result = {'schema_version':1,'scope':'Installed Python and Debian redistribution notices; model licences are separate.',
        'packages':packages,'debian_notices':system,'ace_step_notices':source_notices,
        'missing_python_notice_files':[p['name'] for p in packages if p['review_required']],
        'licensing_clearance':'Requires human review of exceptions, source-offer obligations and model terms before binary distribution.'}
    (destination/'INDEX.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    return result


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    result=collect(args.output)
    print(json.dumps({'python_packages':len(result['packages']), 'debian_notices':len(result['debian_notices']),
        'missing_python_notice_files':result['missing_python_notice_files']}))
