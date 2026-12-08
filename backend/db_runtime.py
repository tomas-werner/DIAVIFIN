"""Bounded pilot DB resources; no automatic retries or production permission."""
import os
import sqlite3
from dataclasses import dataclass
from sqlalchemy.exc import DBAPIError, TimeoutError as PoolTimeout
from sqlalchemy.engine import make_url
from .cloud_config import ConfigError


@dataclass(frozen=True)
class Limits:
    pool_size: int
    max_overflow: int
    pool_timeout: int
    lock_timeout_ms: int
    statement_timeout_ms: int

    def engine_options(self, url):
        parsed = make_url(url)
        result = dict(pool_pre_ping=True, hide_parameters=True)
        # In-memory SQLite keeps its existing thread-local pool semantics.
        if parsed.get_backend_name() != 'sqlite' or parsed.database not in (None, '', ':memory:'):
            result.update(pool_size=self.pool_size, max_overflow=self.max_overflow,
                          pool_timeout=self.pool_timeout)
        if parsed.get_backend_name() == 'postgresql':
            result['connect_args'] = {'connect_timeout': 5, 'options':
                f'-c lock_timeout={self.lock_timeout_ms} -c statement_timeout={self.statement_timeout_ms}'}
        return result


def runtime_limits(env=None):
    env = os.environ if env is None else env

    def bounded(name, default, low, high):
        raw = env.get(name, str(default))
        if not isinstance(raw, str) or not raw.isascii() or not raw.isdecimal() or len(raw) > 6:
            raise ConfigError(name + ' invalide.')
        value = int(raw)
        if not low <= value <= high:
            raise ConfigError(name + f' doit etre compris entre {low} et {high}.')
        return value

    result = Limits(bounded('DIAVIFIN_DB_POOL_SIZE', 5, 1, 10),
                    bounded('DIAVIFIN_DB_MAX_OVERFLOW', 3, 0, 10),
                    bounded('DIAVIFIN_DB_POOL_TIMEOUT_SECONDS', 5, 1, 30),
                    bounded('DIAVIFIN_DB_LOCK_TIMEOUT_MS', 10000, 100, 30000),
                    bounded('DIAVIFIN_DB_STATEMENT_TIMEOUT_MS', 60000, 1000, 120000))
    if result.statement_timeout_ms < result.lock_timeout_ms:
        raise ConfigError('Le delai SQL doit etre au moins egal au delai de verrouillage.')
    return result


def failure_status(exc):
    """Classify only driver codes, never echo SQL, parameters or credentials.

    A lost connection may have an uncertain commit outcome; no automatic replay.
    """
    if isinstance(exc, PoolTimeout):
        return 503
    if isinstance(exc, DBAPIError):
        original = exc.orig
        state = getattr(original, 'sqlstate', None)
        if exc.connection_invalidated or (isinstance(state, str) and
                (state.startswith('08') or state in {'40001', '40P01', '55P03', '57014', '53300', '57P01', '57P02', '57P03'})):
            return 503
        code = getattr(original, 'sqlite_errorcode', None)
        if isinstance(code, int) and (code & 0xff) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return 503
    return 500
