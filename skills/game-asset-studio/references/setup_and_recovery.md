# Setup, integrity and recovery

On Windows, extract the archive and use **Setup Spiffy Asset Studio.cmd** with Docker
Desktop running. Select Standard for the audio service or Lite for images and
animation. A missing audio service is expected in Lite. Use **Start-Studio.cmd**
and **Stop-Studio.cmd** in the same folder for subsequent sessions. Rerun setup
to retry downloads. Leave existing shared model volumes and other installations alone.

Low Docker memory triggers a warning. The user can continue, though large jobs may
fail. Follow the README for WSL memory settings. Never shut down other WSL sessions
or change system settings without asking. Check the selected mode before diagnosing
an unavailable audio service.

Use Setup check or `run_readiness_diagnostics` for connection/storage and runtime
identity. It writes uniquely named temporary PNG probes and cleans up; it does
not generate, download weights or restart services. Presence is not integrity.
A timeout is unknown readiness, not proof that models are absent.

Setup checks are advisory by default. `STUDIO_PREFLIGHT_ENFORCE=1` opts into
storage/connection checks before local queue admission. Stock model-role hints
must not reject custom workflows or alternative compatible models. Recent proof
for the same mounts can permit admission during a busy-engine timeout; refused
connections remain failures. Server staleness is reported; an owned idle warm
worker refreshes before its next job, never during an active job.

Explicit read-only checks:

```
python scripts/download_models.py --preset starter --verify-only
python scripts/download_models.py --preset starter --verify-only --verification sha256 --checksum-manifest trusted-hashes.json
```

The checksum manifest maps catalog relative filenames to trusted SHA-256 digests.
Without a trusted digest, report size-only/unverified. Use `--rehash` for a fresh
read, bypassing the local cache. Cache keys include resolved path, file identity,
size, nanosecond timestamps and expected digest, with a 24-hour expiry. The cache
is a performance hint, not protection against a malicious local user. Docker
verification is fresh and read-only. Never automatically replace shared weights.

Only small, marked verification-cache JSON files are updated. Unrecognized,
malformed or linked cache targets are preserved; choose a new `.json` cache path
if caching is unavailable. Downloads serialize each destination through verified
publication. A stale `.download-lock` requires confirming its owner stopped
before explicit removal; never remove another session's lock or weight. Complete
staged downloads are verified and published without downloading them again.

Profiles are captured when jobs enter the queue. Later profile edits or removal
do not change admitted work. Old manifests without snapshots retain their legacy
resolution behavior. Interrupted jobs remain visible after restart. Use scoped
queue controls; preserve project ownership and active work.


Audio setup: distinguish `service_status`, `readiness.weights`, `readiness.dependencies` and `readiness.license` in the diagnostics result. An unreachable service makes installation state unknown. Built-in procedural SFX needs no weights; a successful voice job does not validate neural SFX. Use the audio downloader's `--verify-only` for a read-only presence/shard check, not an integrity claim. Missing/skipped downloads fail by default; `--allow-partial` must be explicit. Never replace existing weights or fetch a different model to conceal an unavailable engine. Obtain approval for additional model downloads.

For a custom DNS/reverse proxy, configure exact `STUDIO_ALLOWED_HOSTS` in both HTTP services; literal IP/localhost and stock service aliases remain supported. Host protection is not authentication. Never restart a shared service to repair another agent's environment.
