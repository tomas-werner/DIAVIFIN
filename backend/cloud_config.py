"""Explicit cloud recipe configuration; never imports .env during test/CLI imports."""
import os
import re
from pathlib import Path
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parent.parent


class ConfigError(ValueError):
    """Messages contain no credentials."""


def load_project_env(path=None):
    from dotenv.parser import parse_stream
    selected = Path(path or ROOT / '.env')
    # A synthetic test launcher must never load a real project's secrets.
    # Explicit temporary dotenv fixtures remain available for unit tests.
    if os.getenv('DIAVIFIN_RECIPE_NO_DOTENV') == '1' and selected.resolve() == (ROOT / '.env').resolve():
        return False
    # A malformed or duplicated setting must not quietly select another database.
    if selected.is_symlink():
        raise ConfigError('Le fichier .env doit etre un fichier ordinaire, non un lien.')
    if not selected.exists():
        return False
    if not selected.is_file():
        raise ConfigError('Le chemin .env doit etre un fichier ordinaire.')
    try:
        with selected.open(encoding='utf-8-sig') as handle:
            values = {}
            for binding in parse_stream(handle):
                if binding.error or (binding.key is not None and (binding.key in values or binding.value is None)):
                    raise ConfigError('Syntaxe ou variable dupliquee dans .env, ligne '+str(binding.original.line)+'.')
                if binding.key is not None:
                    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", binding.key) or "\x00" in binding.value:
                        raise ConfigError('Caractere non autorise dans .env.')
                    values[binding.key] = binding.value
        # OS/hosting secrets take precedence, and $ in passwords is literal.
        for key, value in values.items():
            os.environ.setdefault(key, value)
        return bool(values)
    except (OSError, UnicodeError):
        raise ConfigError('Fichier .env illisible ou encodage non UTF-8.') from None


def database_url(env=None):
    env = os.environ if env is None else env
    if env.get('DIAVIFIN_DEPLOYMENT_MODE')=='tls-registry' or env.get('DIAVIFIN_SERVICE_URL'):
        raise ConfigError('Utiliser le lanceur du registre privé. Aucun repli local.')
    mode = env.get('DIAVIFIN_DB_MODE', 'auto').strip().lower()
    if mode not in {'auto', 'sqlite', 'postgresql'}:
        raise ConfigError('DIAVIFIN_DB_MODE invalide (auto, sqlite, postgresql).')
    url = env.get('DIAVIFIN_DATABASE_URL', '').strip()
    alias = env.get('DATABASE_URL', '').strip()
    if mode == 'postgresql' and not url:
        url = alias
    elif mode == 'auto' and not url and alias:
        raise ConfigError('DATABASE_URL seule : definir DIAVIFIN_DB_MODE=postgresql ou DIAVIFIN_DATABASE_URL.')
    if not url:
        if mode == 'postgresql':
            raise ConfigError('URL Neon manquante : aucun repli SQLite autorise.')
        return None
    if url.startswith('postgres://'):
        url = 'postgresql+psycopg://' + url[len('postgres://'):]
    elif url.startswith('postgresql://'):
        url = 'postgresql+psycopg://' + url[len('postgresql://'):]
    try:
        parsed = make_url(url)
    except Exception:
        raise ConfigError('URL SQL invalide.') from None
    if parsed.drivername not in {'sqlite', 'postgresql+psycopg'}:
        raise ConfigError('Driver SQL non autorise.')
    if mode != 'auto' and parsed.get_backend_name() != mode:
        raise ConfigError('DIAVIFIN_DB_MODE et URL SQL incompatibles.')
    if parsed.drivername == 'postgresql+psycopg':
        if env.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST') != '1':
            raise ConfigError('PostgreSQL necessite DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1 et une base de recette isolee.')
        from .pg_recipe_url import recipe_url
        try:
            recipe_url(url)
        except ValueError as exc:
            raise ConfigError(str(exc)) from None
    return url
