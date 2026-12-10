"""Bounded synthetic PG diagnostic tokens; never publish raw driver messages."""
import re

CLASSES = frozenset({'OperationalError', 'DatabaseError', 'DBAPIError', 'InterfaceError',
                     'ProgrammingError', 'DataError', 'IntegrityError', 'InternalError',
                     'InvalidPassword', 'InvalidAuthorizationSpecification', 'InvalidCatalogName',
                     'InsufficientPrivilege', 'ConnectionTimeout', 'ConnectionException',
                     'ConnectionFailure', 'UndefinedTable', 'UndefinedObject', 'UndefinedFunction',
                     'FeatureNotSupported', 'TypeError', 'ValueError', 'AssertionError',
                     'JournalRecipeError', 'NotSupportedError', 'other', 'ok'})
CATEGORIES = (
    ('authentication_failed', ('password authentication failed', 'authentication failed', 'invalid password')),
    ('pg_hba', ('no pg_hba.conf entry',)),
    ('role_missing', ('role ', 'does not exist')),
    ('permission_denied', ('permission denied',)),
    ('database_missing', ('database ', 'does not exist')),
    ('connection_refused', ('connection refused',)),
    ('timeout', ('timeout expired', 'connection timeout', 'timed out')),
    ('tls', ('ssl error', 'certificate verify failed', 'tls error')),
)
STAGES = {'cloud4_client', 'cloud4_direct', 'cloud4_metadata', 'cloud4_hstore'} | {'cloud4_sql_version', 'cloud4_sql_schema', 'cloud4_sql_isolation', 'cloud4_sql_strings', 'cloud4_sql_identifier', 'cloud4_sql_other', 'cloud4_sql_missing'}


def diagnostic_line(stage, exc=None):
    if stage not in STAGES:
        raise ValueError('Unknown diagnostic stage')
    if exc is None:
        return 'DIAVIFIN_PG_DIAG ' + stage + ' ok ok none ok'
    driver = getattr(exc, 'orig', exc)
    outer = type(exc).__name__
    inner = type(driver).__name__
    state = getattr(driver, 'sqlstate', None)
    state = state if isinstance(state, str) and re.fullmatch(r'[0-9A-Z]{5}', state) else 'none'
    # Match fixed categories internally. Never return the error text itself.
    message = str(driver).lower()
    category = 'unknown'
    for name, phrases in CATEGORIES:
        matched = all(p in message for p in phrases) if name in {'role_missing', 'database_missing'} else any(p in message for p in phrases)
        if matched:
            category = name
            break
    return ' '.join(('DIAVIFIN_PG_DIAG', stage, outer if outer in CLASSES else 'other',
                     inner if inner in CLASSES else 'other', state, category))


def parse_diagnostics(stderr):
    allowed = {n for n, _ in CATEGORIES} | {'unknown', 'ok'}
    result = []
    for line in stderr.splitlines():
        parts = line.split(' ')
        if len(parts) != 6 or parts[0] != 'DIAVIFIN_PG_DIAG':
            continue
        _, stage, outer, inner, state, category = parts
        if stage not in STAGES or outer not in CLASSES or inner not in CLASSES or category not in allowed:
            continue
        if state != 'none' and not re.fullmatch(r'[0-9A-Z]{5}', state):
            continue
        result.append({'stage': stage, 'exception': outer, 'driver_exception': inner,
                       'sqlstate': None if state == 'none' else state, 'category': category})
    return result[-5:]
