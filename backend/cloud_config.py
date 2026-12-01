"""Explicit cloud recipe configuration; never imports .env during test/CLI imports."""
import os
from pathlib import Path
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parent.parent


class ConfigError(ValueError):
    """Messages contain no credentials."""


def load_project_env(path=None):
    from dotenv import load_dotenv
    # OS/hosting secrets take precedence, and $ in passwords is literal.
    return load_dotenv(path or ROOT / '.env', override=False, interpolate=False)


def database_url(env=None):
    env = os.environ if env is None else env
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
