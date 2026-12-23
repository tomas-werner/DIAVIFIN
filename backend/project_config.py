"""Runtime configuration contract. Public data is an explicit, fixed allowlist.
No credentials, file paths, hostnames or user data may enter the frontend.
"""
import os
import re
from pathlib import Path
from .cloud_config import ConfigError, ROOT, database_url
from .cloudinary_storage import config as mirror_config
from .release import RELEASE
from .db_runtime import runtime_limits

PUBLIC_LABELS = {'recette': 'Recette', 'developpement': 'Developpement', 'demonstration': 'Demonstration'}
FLAG_NAMES = ('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST', 'DIAVIFIN_REQUIRE_MFA',
              'DIAVIFIN_REQUIRE_READ_POLICY', 'DIAVIFIN_REQUIRE_WRITE_POLICY',
              'DIAVIFIN_ENABLE_NORMALIZED_RECIPE', 'DIAVIFIN_ENABLE_LEDGER_PROJECTION')


def public_label(env=None):
    env = os.environ if env is None else env
    label = env.get('DIAVIFIN_PUBLIC_ENV_LABEL', 'recette')
    if label not in PUBLIC_LABELS:
        raise ConfigError('DIAVIFIN_PUBLIC_ENV_LABEL invalide (recette, developpement, demonstration).')
    return PUBLIC_LABELS[label]


def public_config(scope, env=None):
    """Safe by construction: never serialize settings or os.environ."""
    if scope == 'tls-registry':
        return {'app': 'DIAVIFIN', 'release': RELEASE, 'environment_label': 'Registre privé',
                'scope': scope, 'api_base_path': '/api', 'production_authorized': False}
    if scope not in {'local-only', 'tls-pilot'}:
        raise ConfigError('Profil public inconnu.')
    return {'app': 'DIAVIFIN', 'release': RELEASE, 'environment_label': public_label(env),
            'scope': scope, 'api_base_path': '/api', 'production_authorized': False}


def budget_limits(env):
    mode=env.get('DIAVIFIN_BUDGET_LIMIT_MODE','warn')
    percent=env.get('DIAVIFIN_BUDGET_WARNING_PERCENT','100')
    if mode not in ('warn','block') or not isinstance(percent,str) or not re.fullmatch(r'[1-9][0-9]?|100',percent):
        raise ConfigError('Configuration du seuil budgétaire invalide.')
    return mode,int(percent)


def validate_runtime(env=None):
    """Validate configuration without network, database creation or key creation."""
    env = os.environ if env is None else env
    public_label(env)
    runtime_limits(env)
    budget_limits(env)
    if env.get('DIAVIFIN_DEPLOYMENT_MODE', 'local') != 'local':
        raise ConfigError('Le lanceur .env est reserve au profil local. Utiliser le lanceur TLS dedie.')
    for name in FLAG_NAMES:
        if env.get(name, '0') not in {'0', '1'}:
            raise ConfigError(name + ' doit valoir 0 ou 1.')
    try:
        port = int(env.get('DIAVIFIN_PORT', '8080'))
        if not 1024 <= port <= 65535:
            raise ValueError
    except (ValueError, TypeError):
        raise ConfigError('DIAVIFIN_PORT doit etre compris entre 1024 et 65535.') from None
    # An accidental hosting DSN must not be ignored when SQLite is selected.
    if env.get('DIAVIFIN_DB_MODE', 'auto').strip().lower() == 'sqlite' and env.get('DATABASE_URL', '').strip():
        raise ConfigError('DATABASE_URL presente avec le mode SQLite : choisir explicitement la source.')
    url = database_url(env)
    if url and url.startswith('postgresql+'):
        from sqlalchemy.engine import make_url
        if '-pooler' in make_url(url).host.lower():
            raise ConfigError('Endpoint PostgreSQL direct requis pour la recette DIAVIFIN.')
    cfg = mirror_config(env)
    for flag, setting in [('DIAVIFIN_ENABLE_NORMALIZED_RECIPE', 'DIAVIFIN_NORMALIZED_READER_CONFIG'),
                          ('DIAVIFIN_ENABLE_LEDGER_PROJECTION', 'DIAVIFIN_LEDGER_READER_CONFIG')]:
        if env.get(flag) == '1' and not env.get(setting, '').strip():
            raise ConfigError(setting + ' manquant pour la projection activee.')
    return port, url, cfg


def configuration_report(env=None, *, dotenv_loaded=False):
    env = os.environ if env is None else env
    port, url, mirror = validate_runtime(env)
    def key_ready(name, default):
        p = Path(env.get(name, str(ROOT / 'data' / default)))
        if not p.is_absolute():
            p = ROOT / p
        try:
            st = p.stat()
            return p.is_file() and st.st_size == 32 and (os.name != 'posix' or not st.st_mode & 0o077)
        except OSError:
            return False
    return {'release': RELEASE, 'configuration_valid': True, 'dotenv_loaded': bool(dotenv_loaded),
            'deployment_mode': 'local', 'bind': 'loopback', 'port': port,
            'database': 'postgresql' if url and url.startswith('postgresql+') else 'sqlite',
            'cloudinary_configured': bool(mirror), 'archive_key_available': key_ready('DIAVIFIN_ARCHIVE_KEY_FILE', 'archive.key'),
            'backup_key_available': key_ready('DIAVIFIN_BACKUP_KEY_FILE', 'backup.key'),
            'public_config': public_config('local-only', env), 'network_checked': False,
            'database_limits': vars(runtime_limits(env)),
            'production_authorized': False}
