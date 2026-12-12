"""Shared strict URL guard for isolated PostgreSQL recipe databases."""
import re
from sqlalchemy.engine import make_url

def supported_recipe_version(version):
    """Explicit compatibility allowlist; not authorization for a database."""
    return type(version) is int and version // 10000 in (16, 18)


def recipe_url(value):
    """No implicit runtime URL, multi-host, service, or search_path overrides."""
    try:
        u = make_url(value)
        if (u.drivername != 'postgresql+psycopg' or
                not re.fullmatch(r'diavifin_test_[a-z0-9_]{1,40}', u.database or '') or
                not u.username or not u.host or not u.password or
                not re.fullmatch(r'[A-Za-z0-9.:-]+', u.host) or
                set(u.query) - {'sslmode', 'sslrootcert', 'channel_binding'} or
                any(not isinstance(v, str) for v in u.query.values()) or
                ('channel_binding' in u.query and u.query['channel_binding'] != 'require') or
                (u.host not in {'127.0.0.1', '::1', 'localhost'} and u.query.get('sslmode') != 'verify-full')):
            raise ValueError
        return u
    except Exception:
        raise ValueError('URL de recette PostgreSQL invalide : base diavifin_test_*, hote explicite, TLS verifie hors loopback.') from None
