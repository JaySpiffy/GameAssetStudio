"""Local inference policy. Model installation belongs to the explicit setup command."""
from __future__ import annotations

import os
import sys


def enable_offline_loading() -> None:
    """Set before importing backend frameworks; also handle an already imported HF hub."""
    for name in ('HF_HUB_OFFLINE', 'TRANSFORMERS_OFFLINE', 'HF_DATASETS_OFFLINE'):
        os.environ[name] = '1'
    constants = sys.modules.get('huggingface_hub.constants')
    if constants is not None:
        constants.HF_HUB_OFFLINE = True


def local_ace_handler(handler_type, checks):
    """Keep upstream inference, replacing only its automatic download/write hooks."""
    required = ('_ensure_models_present', '_sync_model_code_if_needed')
    if not all(callable(getattr(handler_type, name, None)) for name in required):
        raise RuntimeError('ACE-Step dependency version lacks the audited local-only initialization hooks; repair the audio installation.')

    class LocalHandler(handler_type):
        def _ensure_models_present(self, *, checkpoint_path, config_path,
                                   prefer_source=None, vae_variant=None):
            missing = []
            if not checks.check_main_model_exists(checkpoint_path):
                missing.append('main model, text encoder or VAE')
            if not checks.check_model_exists(config_path, checkpoint_path):
                missing.append(config_path)
            if vae_variant and not checks.check_vae_exists(vae_variant, checkpoint_path):
                missing.append(vae_variant)
            if missing:
                return ('Missing local ACE-Step components: ' + ', '.join(missing)
                        + '. Complete setup explicitly; generation does not download weights.', False)
            return None

        @staticmethod
        def _sync_model_code_if_needed(config_path, checkpoint_path):
            mismatch = checks._check_code_mismatch(config_path, checkpoint_path)
            if mismatch:
                raise RuntimeError('ACE-Step model code mismatch: ' + ', '.join(mismatch)
                                   + '. Repair a separate model installation explicitly; shared model files were not changed.')

    return LocalHandler()
