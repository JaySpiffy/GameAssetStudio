"""Explicit CPU-only dependency/import verification; never load or download weights."""
import argparse
import importlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from studio_audio.profile_worker import PROFILE_IMPORTS as MODULES


def verify(profile):
    os.environ.update(CUDA_VISIBLE_DEVICES='-1',NVIDIA_VISIBLE_DEVICES='none',
        HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_DATASETS_OFFLINE='1')
    check=subprocess.run([sys.executable,'-m','pip','check'],capture_output=True,text=True)
    imports=[]
    for name in MODULES[profile]:
        try:
            importlib.import_module(name)
            imports.append({'module':name,'ok':True})
        except Exception as exc:
            imports.append({'module':name,'ok':False,'error':str(exc),'error_type':type(exc).__name__})
    names={d.metadata['Name'] for d in metadata.distributions() if d.metadata.get('Name')}
    versions={name:metadata.version(name) for name in sorted(names)}
    result={'kind':'audio_environment_verification','schema_version':1,'profile':profile,'python':sys.version,'pip_check_exit':check.returncode,
        'pip_check':check.stdout+check.stderr,'imports':imports,'versions':versions,'model_load_verified':False,
        'gpu_verified':False,'scope':'CPU imports and installed package requirements; not inference, weight completeness or CUDA execution.'}
    result['ok']=check.returncode==0 and all(row['ok'] for row in imports)
    return result


def write_receipt(path: Path, report: dict):
    path = Path(path)
    if path.suffix.lower() != '.json' or any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError('Receipt must be a JSON file outside model data and symlink paths')
    resolved = path.resolve()
    model_roots = [ROOT/'models', Path('/workspace/models'),
                   Path(os.environ.get('AUDIO_MODELS_DIR', '/workspace/models/audio'))]
    if any(resolved.is_relative_to(root.resolve()) for root in model_roots):
        raise ValueError('Receipt output cannot be inside model data')
    path.parent.mkdir(parents=True,exist_ok=True)
    # Cooperating writers serialize; a stale lock fails explicitly, never breaks
    # another verifier's lock. New targets are published atomically without clobber.
    lock = path.with_name(path.name+'.lock')
    lock_fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    temporary = None
    try:
        existed = path.exists()
        if existed:
            original = path.read_bytes()
            try: previous = json.loads(original)
            except (OSError, ValueError): previous = {}
            if not isinstance(previous, dict) or previous.get('kind') != 'audio_environment_verification' or previous.get('profile') != report['profile']:
                raise ValueError('Existing file is not a matching audio verification receipt; preserved unchanged')
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, suffix='.tmp', delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(report, handle, indent=2);handle.write('\n');handle.flush();os.fsync(handle.fileno())
        if existed:
            if path.is_symlink() or path.read_bytes() != original:
                raise ValueError('Receipt changed during verification publication; preserved unchanged')
            os.replace(temporary,path)
        else:
            os.link(temporary,path)
    finally:
        if temporary is not None: temporary.unlink(missing_ok=True)
        os.close(lock_fd)
        lock.unlink()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile',choices=MODULES,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    report=verify(args.profile)
    write_receipt(args.output,report)
    print(json.dumps(report,indent=2))
    raise SystemExit(0 if report['ok'] else 1)
