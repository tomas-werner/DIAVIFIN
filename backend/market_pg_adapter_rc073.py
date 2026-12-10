"""RC07.3 strict PostgreSQL source -> certificate workpaper adapter.

No HTTP, no mutation, no role creation and no production connection. The
offline build function only validates the SQL result contract and calculates a
workpaper. The physical reader is limited to a local disposable Cloud4
database, an exact report-only role and an already-open caller transaction.
A snapshot hash identifies a preview; it is NOT an approval token, a proof
that source history is complete or a signature of the underlying document.
"""
from hashlib import sha256
import json
import os
import re

from . import market_certificate_rc073 as calc

SOURCE_SCHEMA='diavifin.market-certificate.pg-source.preview.v1'
RESULT_SCHEMA='diavifin.market-certificate.pg-adapter.preview.v1'
ROLE='diavifin_rc073_source_reader'
FUNCTION='market_rc073.certificate_source(bigint,bigint,integer)'
SQL='SELECT market_rc073.certificate_source(:company_id,:contract_id,:certificate_no)'
REQUEST_FIELDS='company_id contract_id certificate_no actor_id'
SOURCE_FIELDS=(
    'schema company_id contract_id certificate_no project_id party_id author_id '
    'actual_state row_version actor_id market_row_version document_evidence '
    'calculation_inputs recipe_only approval_authorized production_authorized'
)
MAX_BYTES=4*1024*1024
MAX_ROWS=10000


def _json(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf-8')


def request_scope(request):
    calc.shape(request,REQUEST_FIELDS)
    for key in REQUEST_FIELDS.split():
        calc.integer(request[key])
    calc.require(request['certificate_no']<=MAX_ROWS,'Numero de decompte hors limites')
    return request


def _source_docs(inputs):
    needed=set()
    count=0
    for r in calc.rows(inputs['revisions']):
        calc.shape(r,'revision_no effective_on reference document_id state items')
        needed.add(calc.integer(r['document_id']))
        count+=1+len(calc.rows(r['items']))
    for c in calc.rows(inputs['certificates']):
        calc.shape(c,'certificate_no revision_no measured_on period_start period_end reference document_id state lines adjustments')
        needed.add(calc.integer(c['document_id']))
        count+=1+len(calc.rows(c['lines']))+len(calc.rows(c['adjustments']))
        for a in c['adjustments']:
            calc.shape(a,'line_no kind advance_no amount_ht amount_tax settlement_ttc reason document_id')
            needed.add(calc.integer(a['document_id']))
    for a in calc.rows(inputs['advances']):
        calc.shape(a,'advance_no payment_id paid_on document_id amount_ttc')
        needed.add(calc.integer(a['document_id']))
        count+=1
    calc.require(count<=MAX_ROWS,'Source trop volumineuse pour une previsualisation')
    return needed


def build(request,source):
    """Offline contract and calculation, not authentication or completeness proof."""
    request_scope(request)
    calc.shape(source,SOURCE_FIELDS)
    calc.require(source['schema']==SOURCE_SCHEMA and source['recipe_only'] is True
                 and source['approval_authorized'] is False and source['production_authorized'] is False,
                 'Source de recette uniquement')
    for k in REQUEST_FIELDS.split():
        calc.require(calc.integer(source[k])==request[k],'Perimetre de lecture divergent')
    for k in ('project_id','party_id','author_id','market_row_version','row_version'):
        calc.integer(source[k])
    actual=source['actual_state']
    calc.require((actual,source['row_version']) in (('draft',1),('submitted',2)),
                 'Etat ou version de previsualisation invalide')
    if actual=='draft':
        calc.require(source['actor_id']==source['author_id'],'Auteur du brouillon divergent')
    inputs=calc.shape(source['calculation_inputs'],'revisions certificates advances cutoff currency')
    calc.require(inputs['currency']=='MAD','Source MAD requise')
    needed=_source_docs(inputs)
    certs=inputs['certificates']
    calc.require(len(certs)==request['certificate_no'] and bool(certs)
                 and certs[-1]['certificate_no']==request['certificate_no']
                 and certs[-1]['measured_on']==inputs['cutoff'],'Historique ou date de coupure divergent')
    seen=set()
    for doc in calc.rows(source['document_evidence']):
        calc.shape(doc,'document_id sha256')
        did=calc.integer(doc['document_id'])
        calc.require(did not in seen and isinstance(doc['sha256'],str)
                     and re.fullmatch('[0-9a-fA-F]{64}',doc['sha256']) is not None,
                     'Preuve documentaire invalide ou dupliquee')
        seen.add(did)
    calc.require(seen==needed,'Couverture des pieces justificatives divergente')
    try:
        raw=_json(source)
    except (TypeError,ValueError,UnicodeError) as exc:
        raise ValueError('Source JSON invalide') from exc
    calc.require(len(raw)<=MAX_BYTES,'Source JSON trop volumineuse')
    result=calc.calculate(**inputs)
    calc.require(result['production_authorized'] is False,'Moteur de recette requis')
    return dict(schema=RESULT_SCHEMA,company_id=source['company_id'],contract_id=source['contract_id'],
                certificate_no=source['certificate_no'],project_id=source['project_id'],party_id=source['party_id'],
                actor_id=source['actor_id'],author_id=source['author_id'],actual_state=actual,
                row_version=source['row_version'],source_snapshot_sha256=sha256(raw).hexdigest(),
                document_count=len(seen),report=result,source_completeness_verified=False,
                document_content_verified=False,approval_authorized=False,posting_authorized=False,
                production_authorized=False)



# The cross-check is a strict data contract, not a permission to submit.
# Both calculators must consume the same trusted server-side source in the
# eventual service. Never accept a caller-supplied report as approval evidence.
SQL_CHECK_SCHEMA='diavifin.market-certificate.sql-crosscheck.v1'
REVIEW_SCHEMA='diavifin.market-certificate.review-preview.v1'
TOTAL_KEYS=(
    'initial_contract_ht','initial_contract_tax','current_contract_ht','current_contract_tax',
    'current_contract_ttc','contract_change_ht','remaining_quantity_estimate_ht',
    'cumulative_base_ht','cumulative_certified_ht','cumulative_tax','cumulative_net_to_pay',
    'retention_outstanding','advance_outstanding',
)
CERTIFICATE_KEYS=(
    'certificate_no','base_ht','price_adjustment_ht','price_adjustment_tax','certified_ht',
    'tax','gross_ttc','net_to_pay','retention_withheld','retention_released',
    'retention_outstanding','advance_recovery','penalties','other_deduction','other_addition',
    'cumulative_base_ht','cumulative_certified_ht','cumulative_tax','cumulative_net_to_pay',
)


def _expected_crosscheck(inputs,report):
    lines=sum(len(c['lines']) for c in inputs['certificates'])
    return dict(schema=SQL_CHECK_SCHEMA,currency='MAD',arithmetic_only=True,
                approval_authorized=False,production_authorized=False,
                line_count=lines,matched_line_count=lines,
                **{k:report[k] for k in TOTAL_KEYS},
                certificates=[{k:c[k] for k in CERTIFICATE_KEYS} for c in report['certificates']])


def _check_amounts(inputs,report,sql_amounts):
    expected=_expected_crosscheck(inputs,report)
    calc.shape(sql_amounts,' '.join(expected))
    calc.require(type(sql_amounts['certificates']) is list
                 and len(sql_amounts['certificates'])==len(expected['certificates']),
                 'Nombre de de comptes divergent')
    # Compare scalar types as well as values: Python otherwise treats bools
    # as equal to 0/1. Numeric amounts must be exact two-decimal strings.
    def equal_scalars(a,b):
        calc.require(type(a) is dict and set(a)==set(b),'Champs du controle financier divergents')
        for key in b:
            calc.require(type(a[key]) is type(b[key]) and a[key]==b[key],
                         'Ecart SQL/Python: '+key)
    equal_scalars({k:v for k,v in sql_amounts.items() if k!='certificates'},
                  {k:v for k,v in expected.items() if k!='certificates'})
    for row,expected_row in zip(sql_amounts['certificates'],expected['certificates']):
        equal_scalars(row,expected_row)
    return expected


def compare_arithmetic(inputs,sql_amounts):
    """Pure comparison on one input; not evidence that SQL ran or was authorized."""
    report=calc.calculate(**inputs)
    _check_amounts(inputs,report,sql_amounts)
    return report


def build_review_preview(request,source,sql_amounts):
    """Offline review envelope, not a persisted seal or a submission token.

    The material fingerprint binds only the available source contract and
    arithmetic. It excludes the current actor, candidate lifecycle state and
    lifecycle version so an author and a reviewer can compare the same
    financial material. All three remain in the separate preview identity.
    Full historical seals, evidence bytes, independent trusted SQL execution
    and server-side concurrency controls are still mandatory before writes.
    """
    preview=build(request,source)
    amounts=_check_amounts(source['calculation_inputs'],preview['report'],sql_amounts)
    material={k:v for k,v in source.items() if k not in
              ('actor_id','actual_state','row_version')}
    # Hash domain is explicit and separate from source_snapshot_sha256.
    fingerprint=sha256(_json(dict(schema='diavifin.market-certificate.material-preview.v1',
                                  source=material,amounts=amounts))).hexdigest()
    return dict(schema=REVIEW_SCHEMA,preview=preview,material_preview_sha256=fingerprint,
                compared_totals=len(TOTAL_KEYS),
                compared_certificate_fields=len(CERTIFICATE_KEYS)*len(amounts['certificates']),
                arithmetic_agrees=True,sql_execution_verified=False,
                historical_seals_verified=False,source_completeness_verified=False,
                document_content_verified=False,submission_authorized=False,
                approval_authorized=False,posting_authorized=False,production_authorized=False)

def read_preview(conn,request):
    """Fixed, parameterized query; only local least-privilege recipe sessions.

    Caller owns and must roll back the transaction. Never opens a connection,
    never commits, never grants rights. The proposed role must be provisioned
    and tested separately before this physical path can run.
    """
    from sqlalchemy import text
    from . import normalized_pg_adapter as security
    request_scope(request)
    calc.require(os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1'
                 and conn.dialect.name=='postgresql' and conn.in_transaction(),
                 'Transaction PostgreSQL de recette requise')
    u=conn.engine.url
    calc.require(u.host=='127.0.0.1' and u.database=='diavifin_test_normalized_cloud4' and not u.query,
                 'Base locale jetable uniquement')
    calc.require(not any(os.getenv(k) and not os.getenv(k).startswith('sqlite:') for k in
        ('DATABASE_URL','DIAVIFIN_DATABASE_URL','DIAVIFIN_RESTORE_DATABASE_URL','DIAVIFIN_NORMALIZED_DATABASE_URL')),
        'Processus de recette distinct requis')
    identity=conn.execute(text(security.IDENTITY_SQL)).mappings().one()
    calc.require(identity['db']==u.database and identity['version']>=150000
                 and identity['login']==u.username==identity['active_role']
                 and identity['rolcanlogin'] and not any(identity[k] for k in
                 ('rolsuper','rolbypassrls','rolcreaterole','rolcreatedb','rolreplication'))
                 and identity['isolation'] in ('repeatable read','serializable') and identity['read_only']=='off',
                 'Identite ou isolation de recette invalide')
    calc.require(conn.execute(text(security.PARENTS_SQL)).scalars().all()==[ROLE],
                 'Role de lecture specialise requis')
    calc.require(not any(conn.execute(text(q)).scalar_one() for q in
        (security.PILOT_SQL,security.OWNER_SQL,security.SCHEMA_SQL,security.TABLE_SQL)),
        'Acces direct ou propriete interdits')
    oid=conn.execute(text(security.FUNC_SQL),{'signature':FUNCTION}).scalar_one()
    calc.require(oid is not None and set(conn.execute(text(security.ROUTINE_SQL)).scalars())=={oid},
                 'Droits de fonctions divergents')
    conn.execute(text("SET LOCAL statement_timeout='30s'"))
    conn.execute(text("SET LOCAL lock_timeout='2s'"))
    conn.execute(text('SET LOCAL search_path=pg_catalog'))
    source=conn.execute(text(SQL),{k:request[k] for k in
        ('company_id','contract_id','certificate_no')}).scalar_one()
    return build(request,source)
