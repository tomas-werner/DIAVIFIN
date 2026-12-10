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
EXECUTION_STAGES = frozenset({'cloud4_connect','cloud4_search_path','cloud4_statement_timeout',
                              'cloud4_lock_timeout','cloud4_identity_guard','cloud4_pilot_guard',
                              'cloud4_sql_command','cloud4_commit'})
STAGES |= EXECUTION_STAGES

# Public schema identifiers only. Never copy an arbitrary object name from an error.
PERMISSION_OBJECTS = {
    'schema': frozenset({'cloud4','core','accounting','audit','pg_catalog','public','treasury','operations','ledger_projection'}),
    'table': frozenset({'pg_roles','pg_authid','pg_class','pg_namespace','login_scope','submission',
                        'period_closure','journal_entry','journal_line','journal','account',
                        'company','app_user','company_access','organization_member','organization',
                        'period','fiscal_year','change_log','business_proposal'}),
    'function': frozenset({'submit','actor','lock_company','rc261_lock','require_open','validate_lines',
                           'inspect','amend','decide','close_period','capture_row','check_posting',
                           'freeze_posted_lines','rc261_posting_checks'}),
    'parameter': frozenset({'search_path','statement_timeout','lock_timeout'}),
    'sequence': frozenset({'journal_entry_id_seq','journal_line_id_seq','change_log_id_seq'}),
}
PERMISSION_CATEGORIES = frozenset(
    'permission_'+kind+'_'+name
    for kind,names in PERMISSION_OBJECTS.items() for name in names|{'other'}
)


def execution_stage(exc):
    stage=getattr(exc,'recipe_stage',None)
    return stage if isinstance(stage,str) and stage in EXECUTION_STAGES else 'cloud4_sql_missing'


def permission_category(driver):
    if getattr(driver,'sqlstate',None)!='42501':
        return None
    primary=getattr(getattr(driver,'diag',None),'message_primary',None)
    if not isinstance(primary,str):
        return None
    # Match a narrow error form and emit only predeclared tokens.
    match=re.fullmatch(r'permission denied for (schema|table|relation|function|parameter|sequence) (.+)',primary.strip().lower())
    if not match:
        return None
    kind,name=match.groups()
    kind='table' if kind=='relation' else kind
    name=name.split('.')[-1].strip('"')
    return 'permission_'+kind+'_'+(name if name in PERMISSION_OBJECTS[kind] else 'other')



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
    if category=='permission_denied':
        category=permission_category(driver) or category
    return ' '.join(('DIAVIFIN_PG_DIAG', stage, outer if outer in CLASSES else 'other',
                     inner if inner in CLASSES else 'other', state, category))


def parse_diagnostics(stderr):
    allowed = {n for n, _ in CATEGORIES} | {'unknown', 'ok'} | PERMISSION_CATEGORIES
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
