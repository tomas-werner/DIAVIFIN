"""RC07.3 transactional backend service, isolated local Cloud4 only.

The caller supplies a connection and authenticated request scope, never SQL,
a precomputed financial report or a role selection. The database binds the
actual session_user to the business actor. Each operation runs in a savepoint,
independently recalculates the exact workpaper in Python and validates the SQL
result. The caller owns the outer transaction and must roll it back on errors.
No HTTP route, connection provisioning, commit, production or document-byte
verification. DB credentials must remain server-side: a direct SQL login can
otherwise bypass the Python check. No production authorization is implied.
"""
import os
import re
from decimal import Decimal
from sqlalchemy import text
from . import market_certificate_rc073 as calc
from . import market_pg_adapter_rc073 as adapter
from . import normalized_pg_adapter as security

ROLE='diavifin_rc073_backend_recipe'
FUNCTIONS=(
    adapter.FUNCTION,
    'market_rc073.first_submission_material(bigint,bigint)',
    'market_rc073.submit_first_certificate(bigint,bigint,integer,text,jsonb,text)',
    'market_rc073.first_decision_material(bigint,bigint)',
    'market_rc073.decide_first_certificate(bigint,bigint,integer,text,jsonb,text,text)',
    'market_rc073.successive_material(bigint,bigint,integer,text)',
    'market_rc073.transition_successive(bigint,bigint,integer,integer,text,jsonb,text,text)',
    'market_rc073.save_certificate_draft(bigint,bigint,integer,text,jsonb)',
)
PREVIEWS={
    (True,'submit'):'SELECT market_rc073.first_submission_material(:company_id,:contract_id)',
    (True,'decide'):'SELECT market_rc073.first_decision_material(:company_id,:contract_id)',
    (False,'submit'):'SELECT market_rc073.successive_material(:company_id,:contract_id,:certificate_no,:stage)',
    (False,'decide'):'SELECT market_rc073.successive_material(:company_id,:contract_id,:certificate_no,:stage)',
}
TRANSITIONS={
    (True,'submit'):'SELECT market_rc073.submit_first_certificate(:company_id,:contract_id,:version,:proof,CAST(:amounts AS jsonb),:reason)',
    (True,'decide'):'SELECT market_rc073.decide_first_certificate(:company_id,:contract_id,:version,:proof,CAST(:amounts AS jsonb),:action,:reason)',
    (False,'submit'):'SELECT market_rc073.transition_successive(:company_id,:contract_id,:certificate_no,:version,:proof,CAST(:amounts AS jsonb),:action,:reason)',
    (False,'decide'):'SELECT market_rc073.transition_successive(:company_id,:contract_id,:certificate_no,:version,:proof,CAST(:amounts AS jsonb),:action,:reason)',
}
SAVE='SELECT market_rc073.save_certificate_draft(:company_id,:contract_id,:certificate_no,:proof,CAST(:payload AS jsonb))'
ENV_KEYS=('DATABASE_URL','DIAVIFIN_DATABASE_URL','DIAVIFIN_RESTORE_DATABASE_URL','DIAVIFIN_NORMALIZED_DATABASE_URL')


def _request(request):
    adapter.request_scope(request)
    calc.require(request['certificate_no']<=100,'Numero hors perimetre de recette')
    return request


def _proof(value,nullable=False):
    calc.require((nullable and value is None) or
                 (type(value) is str and re.fullmatch('[0-9a-f]{64}',value) is not None),
                 'Empreinte de recette invalide')
    return value


def _bounded_json(value,limit):
    try:
        raw=adapter._json(value)
    except (TypeError,ValueError,UnicodeError) as exc:
        raise ValueError('JSON invalide') from exc
    calc.require(len(raw)<=limit,'JSON hors limites')
    return raw.decode('utf-8')


def _runtime(conn):
    calc.require(os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1'
                 and conn.dialect.name=='postgresql' and conn.in_transaction()
                 and not conn.in_nested_transaction(),'Transaction PostgreSQL de recette requise')
    url=conn.engine.url
    calc.require(url.host=='127.0.0.1' and url.database=='diavifin_test_normalized_cloud4'
                 and not url.query and bool(url.username)
                 and not any(os.getenv(k) and not os.getenv(k).startswith('sqlite:') for k in ENV_KEYS),
                 'Processus Cloud4 local isole requis')
    conn.execute(text("SET LOCAL statement_timeout='30s'"))
    conn.execute(text("SET LOCAL lock_timeout='5s'"))
    conn.execute(text('SET LOCAL search_path=pg_catalog'))
    r=conn.execute(text(security.IDENTITY_SQL)).mappings().one()
    calc.require(r['db']==url.database and r['version']>=150000
                 and r['login']==url.username==r['active_role'] and r['rolcanlogin']
                 and not any(r[k] for k in ('rolsuper','rolbypassrls','rolcreaterole','rolcreatedb','rolreplication'))
                 and r['isolation']=='serializable' and r['read_only']=='off',
                 'Identite ou isolation interdite')
    calc.require(conn.execute(text(security.PARENTS_SQL)).scalars().all()==sorted((ROLE,adapter.ROLE)),
                 'Roles de recette exacts requis')
    calc.require(not any(conn.execute(text(q)).scalar_one() for q in
        (security.PILOT_SQL,security.OWNER_SQL,security.SCHEMA_SQL,security.TABLE_SQL)),
        'Acces direct ou propriete interdits')
    allowed={conn.execute(text(security.FUNC_SQL),{'signature':s}).scalar_one() for s in FUNCTIONS}
    calc.require(None not in allowed and len(allowed)==len(FUNCTIONS)
                 and set(conn.execute(text(security.ROUTINE_SQL)).scalars())==allowed,
                 'Droits de fonctions divergents')


def _query(conn,statement,params):
    return conn.execute(text(statement),params).scalar_one()


def _scope(request,record):
    for k in ('company_id','contract_id','certificate_no'):
        calc.require(calc.integer(record[k])==request[k],'Perimetre de relecture divergent')


def _flags(record,*extra):
    calc.require(record['recipe_only'] is True and record['production_authorized'] is False,
                 'Resultat de recette requis')
    for key in extra:
        calc.require(record[key] is False,'Autorisation inattendue')


def _preview(conn,request,stage):
    first=request['certificate_no']==1
    calc.require(stage in ('submit','decide'),'Etape de recette invalide')
    pg=_query(conn,PREVIEWS[first,stage],dict(request,stage=stage))
    common='schema company_id contract_id certificate_no author_id row_version source_sha256 material recipe_only production_authorized'
    if first and stage=='submit':
        calc.shape(pg,common+' approval_authorized')
        schema='initial-submission-preview'
        actor=pg['author_id']
        _flags(pg,'approval_authorized')
    elif first:
        calc.shape(pg,common+' reviewer_id posting_authorized')
        schema='initial-decision-preview'
        actor=pg['reviewer_id']
        _flags(pg,'posting_authorized')
    else:
        calc.shape(pg,common+' actor_id verified_prior_count posting_authorized')
        schema='successive-preview'
        actor=pg['actor_id']
        _flags(pg,'posting_authorized')
        calc.require(type(pg['verified_prior_count']) is int
                     and pg['verified_prior_count']==request['certificate_no']-1,'Historique incomplet')
    calc.require(pg['schema']==f'diavifin.market-certificate.{schema}.v1','Schema SQL divergent')
    _scope(request,pg)
    _proof(pg['source_sha256'])
    version=1 if stage=='submit' else 2
    calc.require(calc.integer(actor)==request['actor_id'] and calc.integer(pg['row_version'])==version,
                 'Acteur ou version divergents')
    author=calc.integer(pg['author_id'])
    calc.require((actor==author)==(stage=='submit'),'Separation des fonctions divergente')
    material=calc.shape(pg['material'],'schema source header revision item_metadata amounts')
    calc.require(material['schema']=='diavifin.market-certificate.pg-seal.v1','Domaine de preuve divergent')
    _bounded_json(material,adapter.MAX_BYTES)
    # Fetch the authorized relational source independently in the SAME
    # transaction. The material excludes only actor and lifecycle fields.
    source=_query(conn,adapter.SQL,request)
    verified=adapter.build(request,source)
    calc.require(source['actual_state']==('draft' if stage=='submit' else 'submitted')
                 and source['row_version']==version and source['author_id']==author,
                 'Source de relecture divergente')
    normalized={k:v for k,v in source.items() if k not in ('actor_id','actual_state','row_version')}
    calc.require(material['source']==normalized,'Materiau SQL divergent')
    header=material['header']
    _scope(request,header)
    candidate=source['calculation_inputs']['certificates'][-1]
    calc.require(all(header[k]==candidate[k] for k in ('revision_no','measured_on','reference','document_id')),
                 'Entete du decompte divergent')
    calc.require(material['revision']['revision_no']==candidate['revision_no'],'Avenant divergent')
    inputs=source['calculation_inputs']
    # Amounts below are produced by Python, never accepted from the caller.
    amounts=adapter._check_amounts(inputs,verified['report'],material['amounts'])
    return pg,verified,amounts


def preview(conn,request,stage='submit'):
    _request(request)
    _runtime(conn)
    with conn.begin_nested():
        pg,verified,_=_preview(conn,request,stage)
        return dict(schema='diavifin.market-certificate.backend-preview.v1',
                    source_sha256=pg['source_sha256'],workpaper=verified,
                    arithmetic_agrees=True,recipe_only=True,production_authorized=False)


def _check_saved_payload(payload,pg):
    header=pg['material']['header']
    candidate=pg['material']['source']['calculation_inputs']['certificates'][-1]
    calc.require(all(header[k]==payload[k] for k in ('period_id','measured_on','reference','document_id')),
                 'Saisie et entete divergentes')
    def decimal_equal(a,b):
        if a is None or b is None:
            return a is None and b is None
        return Decimal(str(a))==Decimal(str(b))
    calc.require(decimal_equal(header['physical_fraction'],payload['physical_fraction']),'Avancement divergent')
    a=sorted(payload['lines'],key=lambda x:x['item_code'])
    b=sorted(candidate['lines'],key=lambda x:x['item_code'])
    calc.require(len(a)==len(b) and all(x['item_code']==y['item_code'] and decimal_equal(x['period_quantity'],y['period_quantity'])
                 for x,y in zip(a,b)),'Lignes de saisie divergentes')
    a=sorted(payload['adjustments'],key=lambda x:x['line_no'])
    b=sorted(candidate['adjustments'],key=lambda x:x['line_no'])
    calc.require(len(a)==len(b) and all(
        all(x[k]==y[k] for k in ('line_no','kind','advance_no','reason','document_id')) and
        all(decimal_equal(x[k],y[k]) for k in ('amount_ht','amount_tax','settlement_ttc'))
        for x,y in zip(a,b)),'Ajustements de saisie divergents')


def save_draft(conn,request,expected_sha256,payload):
    """Atomic recipe save; any independent validation failure undoes SQL DML."""
    _request(request)
    _proof(expected_sha256,nullable=True)
    calc.shape(payload,'period_id measured_on reference document_id physical_fraction lines adjustments')
    raw=_bounded_json(payload,1048576)
    _runtime(conn)
    with conn.begin_nested():
        receipt=_query(conn,SAVE,dict(request,proof=expected_sha256,payload=raw))
        calc.shape(receipt,'schema company_id contract_id certificate_no author_id state row_version created source_sha256 preview recipe_only submission_authorized posting_authorized production_authorized')
        _scope(request,receipt)
        _flags(receipt,'submission_authorized','posting_authorized')
        calc.require(receipt['schema']=='diavifin.market-certificate.draft-save-receipt.v1'
                     and receipt['state']=='draft' and calc.integer(receipt['row_version'])==1
                     and calc.integer(receipt['author_id'])==request['actor_id']
                     and receipt['created'] is (expected_sha256 is None),'Recu de saisie divergent')
        pg,verified,_=_preview(conn,request,'submit')
        calc.require(receipt['preview']==pg and receipt['source_sha256']==pg['source_sha256'],
                     'Empreinte de saisie divergente')
        _check_saved_payload(payload,pg)
        return dict(receipt=receipt,workpaper=verified,arithmetic_agrees=True,production_authorized=False)


def transition(conn,request,expected_sha256,action,reason):
    """Submit/approve/reject with an independently recomputed workpaper."""
    _request(request)
    _proof(expected_sha256)
    calc.require(type(action) is str and action in ('submit','approve','reject'),'Action invalide')
    calc.text(reason,500)
    first=request['certificate_no']==1
    stage='submit' if action=='submit' else 'decide'
    _runtime(conn)
    with conn.begin_nested():
        pg,verified,amounts=_preview(conn,request,stage)
        calc.require(pg['source_sha256']==expected_sha256,'Preuve financiere obsolete')
        receipt=_query(conn,TRANSITIONS[first,stage],dict(request,
            version=1 if stage=='submit' else 2,proof=expected_sha256,
            amounts=_bounded_json(amounts,adapter.MAX_BYTES),action=action,reason=reason))
        common='schema company_id contract_id certificate_no author_id state row_version source_sha256 recipe_only posting_authorized production_authorized'
        if first and stage=='submit':
            calc.shape(receipt,common+' approval_authorized')
            schema='initial-submission-receipt'
            actor=receipt['author_id']
            _flags(receipt,'posting_authorized','approval_authorized')
        elif first:
            calc.shape(receipt,common+' reviewer_id')
            schema='initial-decision-receipt'
            actor=receipt['reviewer_id']
            _flags(receipt,'posting_authorized')
        else:
            calc.shape(receipt,common+' actor_id')
            schema='successive-receipt'
            actor=receipt['actor_id']
            _flags(receipt,'posting_authorized')
        _scope(request,receipt)
        calc.require(receipt['schema']==f'diavifin.market-certificate.{schema}.v1'
                     and calc.integer(receipt['author_id'])==pg['author_id']
                     and calc.integer(actor)==request['actor_id']
                     and receipt['source_sha256']==expected_sha256
                     and receipt['state']=={'submit':'submitted','approve':'validated','reject':'rejected'}[action]
                     and calc.integer(receipt['row_version'])==(2 if stage=='submit' else 3),
                     'Recu de transition divergent')
        return dict(receipt=receipt,workpaper=verified,arithmetic_agrees=True,production_authorized=False)
