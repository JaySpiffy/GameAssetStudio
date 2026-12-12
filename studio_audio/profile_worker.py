"""One persistent subprocess for mutually incompatible audio dependency stacks.

All synthesis remains in AudioEngineManager. Only the Python environment changes;
there is no second inference implementation or network-facing worker service.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import signal
import subprocess
import sys
import threading
import time

ENGINE_PROFILES = {
    'stable_audio_open_small':'stable', 'tangoflux':'tangoflux',
    'qwen3_tts_clone':'qwen', 'qwen3_tts_custom':'qwen', 'qwen3_tts_voicedesign':'qwen',
    'chatterbox':'chatterbox', 'chatterbox_turbo':'chatterbox', 'ace_step_1_5':'ace',
    'procedural_synth':None, 'procedural_vo':None, 'procedural_music':None,
}
PROFILE_IMPORTS = {
    'qwen':['torch','torchaudio','qwen_tts'],
    'stable':['torch','torchaudio','torchvision','stable_audio_tools.models.factory','stable_audio_tools.inference.generation'],
    'chatterbox':['torch','torchaudio','chatterbox.tts','chatterbox.tts_turbo'],
    'tangoflux':['torch','torchaudio','torchvision','tangoflux.model'],
    'ace':['torch','torchaudio','torchvision','acestep.handler','acestep.inference'],
}


def profile_for_engine(engine: str) -> str | None:
    if engine not in ENGINE_PROFILES:
        raise ValueError(f'Unsupported audio engine: {engine!r}')
    return ENGINE_PROFILES[engine]


def profile_dependency_report(root: Path, engine: str) -> dict:
    """Read the image's build receipt, without launching a worker during polling."""
    profile = profile_for_engine(engine)
    path = Path(root)/str(profile)/'installation.json'
    common = {'profile':profile, 'missing':[], 'conflicts':[], 'model_load_verified':False,
              'gpu_verified':False, 'scope':'Image-build CPU import and pip-check receipt; rerun verify_audio_environment.py after changing packages.'}
    if not path.is_file() or not (path.parent/'bin/python').is_file():
        return {**common, 'status':'missing_dependencies', 'missing':[f'{profile} dependency environment / build receipt']}
    try:
        if path.stat().st_size > 1024*1024:
            raise ValueError('Oversized dependency receipt')
        report = json.loads(path.read_text(encoding='utf-8'))
        valid = (report.get('schema_version') == 1 and report.get('profile') == profile
                 and report.get('ok') is True and report.get('pip_check_exit') == 0
                 and report.get('imports') and all(row.get('ok') is True for row in report['imports']))
        valid = valid and set(PROFILE_IMPORTS[profile]).issubset({row.get('module') for row in report['imports']})
        if not valid:
            raise ValueError('Dependency/import verification failed or receipt is invalid')
        versions=report.get('versions', {})
        relevant={'torch','torchaudio','torchvision','numpy','transformers','diffusers',
                  'accelerate','qwen-tts','stable-audio-tools','chatterbox-tts','tangoflux'}
        return {**common, 'status':'cpu_imports_verified',
                'versions':{name:value for name,value in versions.items() if name.lower().replace('_','-') in relevant},
                'verified_distribution_count':len(versions),
                'versions_scope':'Runtime packages only; complete inventory retained in the image build receipt.'}
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        return {**common, 'status':'incompatible_dependencies', 'conflicts':[str(exc)]}


class AudioProfileWorker:
    def __init__(self, python, models_dir, allowed_roots, profile, timeout_s=1200):
        self.timeout_s = timeout_s
        self.profile = profile
        self._lock = threading.RLock()
        self._lifecycle_lock = threading.RLock()
        self._replies = queue.Queue()
        self._closed = False
        self._group_owned = os.name == 'posix'
        root = Path(__file__).resolve().parents[1]
        self.process = subprocess.Popen([str(python), '-B', '-u', '-m', 'studio_audio.profile_worker'],
            cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf-8',
            start_new_session=(os.name == 'posix'),
            env={**os.environ, 'STUDIO_AUDIO_ENV_ROOT':'', 'STUDIO_AUDIO_PROFILE_CHILD':'1',
                 'HF_HUB_OFFLINE':'1', 'TRANSFORMERS_OFFLINE':'1', 'HF_DATASETS_OFFLINE':'1'})
        def read():
            try:
                for line in self.process.stdout:
                    self._replies.put(line)
            finally:
                self._replies.put(None)
        threading.Thread(target=read, daemon=True).start()
        try:
            self.request('initialize', {'models_dir':str(models_dir),
                'allowed_roots':[str(p) for p in allowed_roots]})
        except BaseException:
            self.close()
            raise

    def request(self, operation, params=None):
        with self._lock:
            if not self.is_alive():
                raise RuntimeError(f'Audio {self.profile} worker exited ({self.process.returncode}); inspect its dependency/import log.')
            self.process.stdin.write(json.dumps({'operation':operation,'params':params or {}})+'\n')
            self.process.stdin.flush()
            try:
                line = self._replies.get(timeout=self.timeout_s)
            except queue.Empty:
                self.close()
                raise TimeoutError(f'Audio {self.profile} worker exceeded {self.timeout_s}s and was stopped; no retry was started.') from None
            if line is None:
                raise RuntimeError(f'Audio {self.profile} worker closed without a result; inspect its import/runtime log.')
            try:
                reply = json.loads(line)
            except ValueError as exc:
                raise RuntimeError(f'Invalid reply from audio {self.profile} worker') from exc
            if reply.get('error'):
                kind = {'ValueError':ValueError, 'FileNotFoundError':FileNotFoundError}.get(reply.get('type'), RuntimeError)
                raise kind(reply['error'])
            return reply['result']

    def is_alive(self):
        """Observe without reaping the POSIX group leader; its PID reserves ownership."""
        with self._lifecycle_lock:
            if self._closed:
                return False
            if os.name != 'posix':
                return self.process.poll() is None
            try:
                return os.waitid(os.P_PID, self.process.pid,
                    os.WEXITED | os.WNOHANG | os.WNOWAIT) is None
            except ChildProcessError:
                # Someone else reaped it: never signal a potentially recycled PGID.
                self._group_owned = False
                return False

    def _wait_for_exit(self, seconds):
        deadline = time.monotonic() + seconds
        while self.is_alive() and time.monotonic() < deadline:
            time.sleep(0.05)
        return not self.is_alive()

    def close(self):
        with self._lock:
            if self._closed:
                return
            if self.is_alive():
                self.process.stdin.close()
                if not self._wait_for_exit(5):
                    self._terminate_group(signal.SIGTERM)
                    if not self._wait_for_exit(5):
                        self._terminate_group(signal.SIGKILL if os.name == 'posix' else signal.SIGTERM, force=True)
            with self._lifecycle_lock:
                if self._group_owned:
                    # Signal descendants before reaping the leader and releasing its PID.
                    self._terminate_group(signal.SIGKILL, force=True)
                self._group_owned = False
                self.process.wait(timeout=5)
                self._closed = True
            if self.process.stdout:
                self.process.stdout.close()

    def _terminate_group(self, sig, force=False):
        if os.name == 'posix' and self._group_owned:
            try: os.killpg(self.process.pid, sig)
            except ProcessLookupError: pass
        elif os.name != 'posix' and self.process.poll() is None:
            (self.process.kill if force else self.process.terminate)()


def protocol_output():
    """Reserve a non-inheritable control fd; native stdout also goes to stderr."""
    sys.stdout.flush()
    channel = os.fdopen(os.dup(sys.stdout.fileno()), 'w', encoding='utf-8', buffering=1)
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    sys.stdout = sys.stderr
    return channel


def main():
    # Backend diagnostics go to stderr, never into the JSON result stream.
    output = protocol_output()
    from studio_audio.server import AudioEngineManager
    manager = None
    try:
        for line in sys.stdin:
            try:
                request = json.loads(line)
                operation, params = request['operation'], request.get('params', {})
                if operation == 'initialize' and manager is None:
                    manager = AudioEngineManager(Path(params['models_dir']),
                        tuple(Path(p) for p in params['allowed_roots']))
                    result = {'ok':True}
                elif manager is None:
                    raise ValueError('Audio worker must be initialized first')
                elif operation == 'status': result = manager.status_snapshot()
                elif operation == 'unload': result = manager.unload_sync()
                elif operation in {'sfx', 'tts', 'music'}:
                    result = getattr(manager, '_generate_'+operation+'_sync')(params)
                    result['_profile_loaded_model'] = manager.active_model_name
                    result['_profile_stats'] = manager.runtime_stats()
                else:
                    raise ValueError(f'Unsupported audio worker operation: {operation!r}')
                reply = {'result':result}
            except Exception as exc:
                reply = {'error':str(exc),'type':type(exc).__name__}
            output.write(json.dumps(reply)+'\n');output.flush()
    finally:
        if manager is not None:
            manager.unload_sync()


if __name__ == '__main__':
    main()
