"""Bounded document limits, shared by deposit, migration and encrypted storage.

Only new deposits use the explicit runtime limit. Reading and migrating an
already accepted document must remain possible if the operator returns to
the default. No change to per-workspace quota or to parsing/OCR limits.
"""
import os

MIB = 1024 * 1024
DEFAULT_DOCUMENT_BYTES = 20 * MIB
MAX_DOCUMENT_BYTES = 24 * MIB


def deposit_limit(env=None):
    env = os.environ if env is None else env
    value = env.get('DIAVIFIN_VAULT_MAX_MIB', '20')
    if value not in ('20', '24'):
        raise ValueError('DIAVIFIN_VAULT_MAX_MIB doit valoir 20 ou 24.')
    return int(value) * MIB
