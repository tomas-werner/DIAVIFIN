"""Physical source SQL + Python calculation on the existing disposable Cloud4 profile.

First, the fixture is rolled back after session-identity and closure tests.
Second, a new synthetic fixture is committed ONLY in the disposable Cloud8
container to exercise independent least-privilege login connections through
read_preview(). The existing orchestrator removes its own container/volume.
No external database or production authorization.
"""
import os
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import market_pg_adapter_rc073 as adapter
from backend.market_certificate_rc073 import calculate
from copy import deepcopy
from test_market_certificate_rc073 import fixture as calculation_fixture


def main():
    import psycopg
    from psycopg import sql
    from psycopg.types.json import Jsonb
    env=os.environ
    if (env.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1'
        or env.get('PGHOST')!='127.0.0.1'
        or env.get('PGDATABASE')!='diavifin_test_normalized_cloud4'
        or env.get('PGUSER')!='diavifin_test'):
        raise RuntimeError('Dedicated local Cloud4 recipe required')
    port=int(env['PGPORT'])
    if not 1024<=port<=65535 or not env.get('PGPASSWORD'):
        raise RuntimeError('Invalid disposable recipe connection')
    def one(c,q,p=()):
        return c.execute(q,p).fetchone()[0]
    group='diavifin_rc073_source_reader'
    names={k:'rc073_source_'+k for k in ('author','reviewer','director','peer','outsider','unmapped')}
    docs=ROOT/'docs'/'v5_rc073'
    pre=(docs/'01_MODELE_MARCHES_DECOMPTES_PROPOSITION.sql').read_text(encoding='utf-8').strip()
    if not pre.startswith('-- RC07.3') or '\nBEGIN;\n' not in pre or not pre.endswith('\nROLLBACK;'):
        raise RuntimeError('Unexpected proposal boundaries')
    fragments=[pre.split('\nBEGIN;\n',1)[1].rsplit('\nROLLBACK;',1)[0]]
    for file in ('02_CONTROLES_VALIDATION_PROPOSITION.sql','03_SOURCE_POSTGRESQL_PROPOSITION.sql','04_PARITE_MONTANTS_PROPOSITION.sql'):
        fragments.append((docs/file).read_text(encoding='utf-8'))
    def compare_amounts(conn,inputs):
        # Python validates the full business input. SQL independently
        # cross-checks arithmetic as a private function; never grant it
        # to reader roles or treat agreement as financial authorization.
        expected=calculate(**inputs)
        actual=one(conn,'SELECT market_rc073.amounts_crosscheck(%s)',(Jsonb(dict(inputs,currency=inputs.get('currency','MAD'))),))
        assert actual['schema']=='diavifin.market-certificate.sql-crosscheck.v1'
        assert actual['currency']=='MAD' and actual['arithmetic_only'] is True
        assert actual['approval_authorized'] is False and actual['production_authorized'] is False
        lines=sum(len(c['lines']) for c in inputs['certificates'])
        assert actual['line_count']==actual['matched_line_count']==lines
        totals=('initial_contract_ht','initial_contract_tax','current_contract_ht','current_contract_tax',
                'current_contract_ttc','contract_change_ht','remaining_quantity_estimate_ht',
                'cumulative_base_ht','cumulative_certified_ht','cumulative_tax','cumulative_net_to_pay',
                'retention_outstanding','advance_outstanding')
        for key in totals:
            assert actual[key]==expected[key],('SQL/Python total mismatch',key,actual[key],expected[key])
        keys=('certificate_no','base_ht','price_adjustment_ht','price_adjustment_tax',
              'certified_ht','tax','gross_ttc','net_to_pay','retention_withheld','retention_released',
              'retention_outstanding','advance_recovery','penalties','other_deduction','other_addition',
              'cumulative_base_ht','cumulative_certified_ht','cumulative_tax','cumulative_net_to_pay')
        assert len(actual['certificates'])==len(expected['certificates'])
        for a,b in zip(actual['certificates'],expected['certificates']):
            assert set(a)==set(keys)
            for key in keys:
                assert a[key]==b[key],('SQL/Python certificate mismatch',b['certificate_no'],key,a[key],b[key])
        return expected

    def arithmetic_cases(conn):
        base=calculation_fixture()
        scenarios=[('base',base)]
        changed=deepcopy(base)
        changed['revisions'][1]['items'][0]['unit_price_ht']='1100'
        scenarios.append(('changed contract price',changed))
        rounding=deepcopy(base)
        for rev in rounding['revisions']:
            rev['items'].append(dict(item_code='B',contracted_quantity='50.125',unit_price_ht='12.3456',tax_fraction='0.1'))
        rounding['certificates'][0]['lines'].append(dict(item_code='B',period_quantity='1.001'))
        rounding['certificates'][1]['lines'].append(dict(item_code='B',period_quantity='2.005'))
        scenarios.append(('mixed rates and fractional quantities',rounding))
        adjusted=deepcopy(base)
        def adjustment(n,kind,ht=None,tax=None,cash=None):
            return dict(line_no=n,kind=kind,advance_no=None,amount_ht=ht,amount_tax=tax,
                        settlement_ttc=cash,reason='Synthetic adjustment',document_id=100+n)
        adjusted['certificates'][0]['adjustments']=[adjustment(1,'retention_withheld',cash='5000')]
        adjusted['certificates'][1]['adjustments'] += [
            adjustment(4,'price_increase',ht='125.45',tax='25.09'),
            adjustment(5,'price_decrease',ht='25.45',tax='5.09'),
            adjustment(6,'retention_released',cash='2000'),
            adjustment(7,'other_addition',cash='3.21'),
            adjustment(8,'other_deduction',cash='1.23')]
        scenarios.append(('all adjustment families',adjusted))
        empty=deepcopy(base)
        empty['certificates']=[]
        scenarios.append(('contract without certificates',empty))
        zero=deepcopy(base)
        for rev in zero['revisions']:
            rev['items'][0]['unit_price_ht']='0'
        zero['certificates']=[]
        zero['advances']=[]
        scenarios.append(('zero-price contract',zero))
        for label,case in scenarios:
            compare_amounts(conn,case)
        a=compare_amounts(conn,base)
        assert a['certificates'][1]['net_to_pay']=='205000.00'
        b=compare_amounts(conn,changed)
        assert b['certificates'][0]['base_ht']=='300000.00' and b['remaining_quantity_estimate_ht']=='660000.00'
        d=compare_amounts(conn,adjusted)
        assert d['retention_outstanding']=='13000.00'
        print(f'PASS RC07.3 exact SQL/Python arithmetic parity: {len(scenarios)} synthetic scenarios')

    def seed(conn,password=None,submission=False):
        for fragment in fragments:
            conn.execute(fragment,prepare=False)
        if submission:
            conn.execute((docs/'05_SOUMISSION_INITIALE_PROPOSITION.sql').read_text(encoding='utf-8'),prepare=False)
            conn.execute((docs/'06_DECISION_INITIALE_PROPOSITION.sql').read_text(encoding='utf-8'),prepare=False)
            conn.execute((docs/'07_HISTORIQUE_DECOMPTES_PROPOSITION.sql').read_text(encoding='utf-8'),prepare=False)
            conn.execute((docs/'08_DECOMPTES_SUCCESSIFS_PROPOSITION.sql').read_text(encoding='utf-8'),prepare=False)
            conn.execute((docs/'09_SAISIE_BROUILLONS_PROPOSITION.sql').read_text(encoding='utf-8'),prepare=False)
        assert not one(conn,"SELECT EXISTS(SELECT 1 FROM pg_proc p CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE p.oid='market_rc073.certificate_source(bigint,bigint,integer)'::regprocedure AND a.grantee=0 AND a.privilege_type='EXECUTE')")
        conn.execute(sql.SQL('CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(group)))
        conn.execute(sql.SQL('GRANT USAGE ON SCHEMA market_rc073 TO {}').format(sql.Identifier(group)))
        conn.execute(sql.SQL('GRANT EXECUTE ON FUNCTION market_rc073.certificate_source(bigint,bigint,integer) TO {}').format(sql.Identifier(group)))
        org=one(conn,"INSERT INTO core.organization(code,name) VALUES('RC073_SOURCE_TEST','Synthetic source test') RETURNING id")
        co=one(conn,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'A','Synthetic A') RETURNING id",(org,))
        foreign=one(conn,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'B','Synthetic B') RETURNING id",(org,))
        users={}
        for k,login in names.items():
            if password is None:
                conn.execute(sql.SQL('CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login)))
            else:
                conn.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            conn.execute(sql.SQL('GRANT {} TO {}').format(sql.Identifier(group),sql.Identifier(login)))
            if k=='unmapped':continue
            uid=one(conn,'INSERT INTO core.app_user(external_subject,email,display_name) VALUES(%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login));users[k]=uid
            conn.execute('INSERT INTO cloud4.login_scope VALUES(%s,%s)',(login,uid))
            role=k if k in ('reviewer','director') else 'analyst'
            conn.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,%s)',(org,uid,role))
            conn.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,%s)',(org,foreign if k=='outsider' else co,uid,role))
        fy=one(conn,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'Short 2024','2024-01-01','2024-02-29') RETURNING id",(co,))
        per=one(conn,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'January','month','2024-01-01','2024-01-31') RETURNING id",(co,fy))
        one(conn,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'February','month','2024-02-01','2024-02-29') RETURNING id",(co,fy))
        project=one(conn,"INSERT INTO core.project(company_id,code,name,validation_status) VALUES(%s,'P','Synthetic project','validated') RETURNING id",(co,))
        party=one(conn,"INSERT INTO operations.party(company_id,code,legal_name,is_supplier,validation_status) VALUES(%s,'F','Synthetic supplier',true,'validated') RETURNING id",(co,))
        doc=one(conn,"INSERT INTO documents.document(company_id,document_type,title,file_name,storage_key,sha256) VALUES(%s,'contract','Synthetic evidence','test.txt','rc073-source-fixture',repeat('a',64)) RETURNING id",(co,))
        ct=one(conn,"INSERT INTO operations.contract(company_id,party_id,reference,contract_type,start_date,currency_code,project_id,source_document_id,validation_status) VALUES(%s,%s,'M-01','purchase','2024-01-01','MAD',%s,%s,'validated') RETURNING id",(co,party,project,doc))
        conn.execute("INSERT INTO market_rc073.item VALUES(%s,%s,'A','Synthetic works','m2')",(co,ct))
        conn.execute("INSERT INTO market_rc073.revision(company_id,contract_id,revision_no,effective_on,reference,document_id,state) VALUES(%s,%s,1,'2024-01-01','M-01',%s,'validated')",(co,ct,doc))
        conn.execute("INSERT INTO market_rc073.revision_item VALUES(%s,%s,1,'A',1000,1000,0.2)",(co,ct))
        conn.execute("INSERT INTO market_rc073.certificate(company_id,contract_id,certificate_no,revision_no,period_id,measured_on,reference,document_id) VALUES(%s,%s,1,1,%s,'2024-01-31','D-1',%s)",(co,ct,per,doc))
        conn.execute("INSERT INTO market_rc073.certificate_review(company_id,contract_id,certificate_no,author_id) VALUES(%s,%s,1,%s)",(co,ct,users['author']))
        conn.execute("INSERT INTO market_rc073.certificate_line VALUES(%s,%s,1,1,'A',200)",(co,ct))
        conn.execute("INSERT INTO market_rc073.adjustment(company_id,contract_id,certificate_no,line_no,kind,settlement_ttc,reason,document_id) VALUES(%s,%s,1,1,'retention_withheld',10000,'Synthetic retention',%s)",(co,ct,doc))
        conn.execute('SET CONSTRAINTS ALL IMMEDIATE')
        conn.execute('SET CONSTRAINTS ALL DEFERRED')
        return co,foreign,users,fy,per,doc,ct
    conn=psycopg.connect(host='127.0.0.1',port=port,dbname=env['PGDATABASE'],
                         user=env['PGUSER'],password=env['PGPASSWORD'],connect_timeout=5)
    checks=0
    try:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ WRITE')
        conn.execute("SET LOCAL search_path=pg_catalog")
        conn.execute("SET LOCAL statement_timeout='45s'")
        conn.execute("SET LOCAL lock_timeout='5s'")
        assert one(conn,'SELECT current_database()')==env['PGDATABASE']
        assert one(conn,"SELECT to_regnamespace('market_rc073') IS NULL AND to_regprocedure('cloud4.actor(bigint,text[])') IS NOT NULL AND to_regclass('public.pilot_records') IS NULL")
        assert one(conn,"SELECT rolsuper FROM pg_roles WHERE rolname=session_user")
        co,foreign,users,fy,per,doc,ct=seed(conn)
        arithmetic_cases(conn)
        query='SELECT market_rc073.certificate_source(%s,%s,%s)'
        def scoped(name,q,params=()):
            conn.execute(sql.SQL('SET SESSION AUTHORIZATION {}').format(sql.Identifier(names[name])))
            try:
                with conn.transaction():
                    assert one(conn,'SELECT session_user')==names[name]
                    return one(conn,q,params)
            finally:
                conn.execute('RESET SESSION AUTHORIZATION')
        def denied(name,q=query,params=None,code='42501'):
            nonlocal checks
            try:scoped(name,q,(co,ct,1) if params is None else params)
            except psycopg.Error as exc:
                assert exc.sqlstate==code,exc.sqlstate
                checks+=1
                return
            raise AssertionError('Forbidden source access accepted')
        def build(name):
            request=dict(company_id=co,contract_id=ct,certificate_no=1,actor_id=users[name])
            source=scoped(name,query,(co,ct,1))
            report=adapter.build(request,source)
            assert compare_amounts(conn,source['calculation_inputs'])==report['report']
            return report
        report=build('author')
        assert report['actual_state']=='draft' and report['document_count']==1
        assert report['report']['certificates'][0]['net_to_pay']=='230000.00'
        assert report['report']['remaining_quantity_estimate_ht']=='800000.00'
        assert not report['approval_authorized'] and not report['production_authorized']
        checks+=1
        for name in ('reviewer','director','peer','outsider','unmapped'):denied(name)
        denied('author',params=(foreign,ct,1))
        denied('author',q='SELECT count(*) FROM market_rc073.certificate',params=())
        denied('author',q="SELECT market_rc073.amounts_crosscheck('{}'::jsonb)",params=())
        denied('author',q='SELECT cloud4.actor(%s,ARRAY[\'analyst\'])',params=(co,))
        # Scope and provenance refusals while the candidate is still draft.
        with conn.transaction() as sp:
            conn.execute("UPDATE documents.document SET sha256=NULL WHERE company_id=%s AND id=%s",(co,doc))
            denied('author',code='23514')
            conn.execute("UPDATE documents.document SET sha256=repeat('a',64) WHERE company_id=%s AND id=%s",(co,doc))
        # The existing V5 closure trigger forbids direct flag updates or
        # reopening. Exercise the real two-actor closing workflow in a
        # rollback-only savepoint rather than modifying that protection.
        assert one(conn,'SELECT closed FROM core.period WHERE (company_id,id)=(%s,%s)',(co,per)) is False
        with conn.transaction(force_rollback=True):
            for name in ('author','director'):
                conn.execute(sql.SQL('GRANT diavifin_v5_close_operator TO {}').format(sql.Identifier(names[name])))
            request_id='v5close_rc073_source_jan'
            submitted=scoped('author','SELECT cloud4.request_closing(%s,%s,%s,%s,%s,%s)',
                             (co,request_id,fy,per,'Synthetic monthly closing','RC073-SYNTHETIC'))
            assert submitted['state']=='submitted' and submitted['author_id']==users['author']
            approved=scoped('director','SELECT cloud4.decide_closing(%s,%s,%s,%s)',
                            (co,request_id,'approve','Synthetic director approval'))
            assert approved['state']=='approved' and approved['reviewer_id']==users['director']
            assert one(conn,'SELECT closed FROM core.period WHERE (company_id,id)=(%s,%s)',(co,per)) is True
            denied('author',code='23514')
        assert one(conn,'SELECT closed FROM core.period WHERE (company_id,id)=(%s,%s)',(co,per)) is False
        assert not one(conn,'SELECT EXISTS(SELECT 1 FROM cloud4.closing_request WHERE company_id=%s AND request_id=%s)',(co,request_id))
        checks+=1
        # Synthetic administrative submission; not a production decision service.
        conn.execute("UPDATE market_rc073.certificate_review SET submitted_sha256=repeat('b',64) WHERE (company_id,contract_id,certificate_no)=(%s,%s,1)",(co,ct))
        conn.execute("UPDATE market_rc073.certificate SET state='submitted',row_version=2 WHERE (company_id,contract_id,certificate_no)=(%s,%s,1)",(co,ct))
        conn.execute("INSERT INTO market_rc073.certificate_event(company_id,contract_id,certificate_no,version,action,author_id,actor_id,reason,source_sha256) VALUES(%s,%s,1,2,'submit',%s,%s,'Synthetic source review',repeat('b',64))",(co,ct,users['author'],users['author']))
        conn.execute('SET CONSTRAINTS ALL IMMEDIATE')
        conn.execute('SET CONSTRAINTS ALL DEFERRED')
        reviewed=build('reviewer')
        assert reviewed['actual_state']=='submitted' and reviewed['row_version']==2
        assert reviewed['report']==report['report'] and reviewed['actor_id']==users['reviewer']
        assert reviewed['source_snapshot_sha256']!=report['source_snapshot_sha256']
        checks+=1
        for name in ('peer','outsider','unmapped'):denied(name)
        assert not one(conn,'SELECT EXISTS(SELECT 1 FROM accounting.journal_entry WHERE company_id=%s)',(co,))
    finally:
        conn.rollback()
        conn.close()
    with psycopg.connect(host='127.0.0.1',port=port,dbname=env['PGDATABASE'],user=env['PGUSER'],password=env['PGPASSWORD'],connect_timeout=5) as verify:
        assert one(verify,"SELECT to_regnamespace('market_rc073') IS NULL")
        assert not one(verify,"SELECT EXISTS(SELECT 1 FROM core.organization WHERE code='RC073_SOURCE_TEST')")
        assert not one(verify,"SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=ANY(%s))",([group,*names.values()],))
    print(f'PASS RC07.3 physical SQL source + Python contract: {checks} checks, rollback verified')
    # The first fixture is gone. Independent connections cannot see an
    # uncommitted fixture, so persist a SECOND fixture in the disposable
    # orchestrator database only. Never run this outside its dedicated target.
    import secrets
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import URL
    from sqlalchemy.exc import DBAPIError
    from sqlalchemy.pool import NullPool
    password=secrets.token_hex(24)
    admin=dict(host='127.0.0.1',port=port,dbname=env['PGDATABASE'],
               user=env['PGUSER'],password=env['PGPASSWORD'],connect_timeout=5)
    with psycopg.connect(**admin) as c:
        assert one(c,'SELECT current_database()')==env['PGDATABASE']
        assert one(c,"SELECT to_regnamespace('market_rc073') IS NULL AND to_regprocedure('cloud4.actor(bigint,text[])') IS NOT NULL")
        assert one(c,"SELECT rolsuper FROM pg_roles WHERE rolname=session_user")
        co,foreign,users,fy,per,doc,ct=seed(c,password,submission=True)

    def live(name,override=None):
        request=dict(company_id=co,contract_id=ct,certificate_no=1,actor_id=users.get(name,users['author']))
        request.update(override or {})
        url=URL.create('postgresql+psycopg',username=names[name],password=password,
                       host='127.0.0.1',port=port,database=env['PGDATABASE'])
        engine=create_engine(url,poolclass=NullPool,hide_parameters=True,
                             isolation_level='REPEATABLE READ',connect_args={'connect_timeout':5})
        try:
            with engine.connect() as connection:
                tx=connection.begin()
                try:
                    return adapter.read_preview(connection,request)
                finally:
                    tx.rollback()
        finally:
            engine.dispose()

    def live_denied(name,override=None):
        try:
            live(name,override)
        except DBAPIError as exc:
            assert exc.orig.sqlstate=='42501',exc.orig.sqlstate
            return
        except ValueError as exc:
            # The only expected local refusal is a mismatched actor request.
            assert override=={'actor_id':users['reviewer']} and str(exc)=='Perimetre de lecture divergent'
            return
        raise AssertionError('Forbidden independent read accepted')

    result=live('author')
    assert result==live('author') and result['actual_state']=='draft'
    assert result['actor_id']==users['author']
    assert result['report']['certificates'][0]['net_to_pay']=='230000.00'
    assert result['report']['remaining_quantity_estimate_ht']=='800000.00'
    assert not result['approval_authorized'] and not result['posting_authorized'] and not result['production_authorized']
    for name in ('reviewer','director','peer','outsider','unmapped'):
        live_denied(name)
    live_denied('author',{'company_id':foreign})
    live_denied('author',{'actor_id':users['reviewer']})
    # A separate test-only group is provisioned in the disposable database.
    # It grants only the two prototype entry points, never direct table DML.
    # The existing read-only adapter is tested before and after membership.
    writer='diavifin_rc073_submit_recipe'
    first_query='SELECT market_rc073.first_submission_material(%s,%s)'
    submit_query='SELECT market_rc073.submit_first_certificate(%s,%s,%s,%s,%s,%s)'
    with psycopg.connect(**admin) as c:
        for signature in ('market_rc073.first_submission_material(bigint,bigint)',
                          'market_rc073.submit_first_certificate(bigint,bigint,integer,text,jsonb,text)'):
            assert not one(c,"SELECT EXISTS(SELECT 1 FROM pg_proc p CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE p.oid=%s::regprocedure AND a.grantee=0 AND a.privilege_type='EXECUTE')",(signature,))
        c.execute(sql.SQL('CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(writer)))
        c.execute(sql.SQL('GRANT USAGE ON SCHEMA market_rc073 TO {}').format(sql.Identifier(writer)))
        c.execute(sql.SQL('GRANT EXECUTE ON FUNCTION market_rc073.first_submission_material(bigint,bigint), market_rc073.submit_first_certificate(bigint,bigint,integer,text,jsonb,text) TO {}').format(sql.Identifier(writer)))
        for name in names.values():
            c.execute(sql.SQL('GRANT {} TO {}').format(sql.Identifier(writer),sql.Identifier(name)))

    def writer_call(name,q,params,commit=False,isolation='SERIALIZABLE'):
        with psycopg.connect(**{**admin,'user':names[name],'password':password}) as c:
            c.execute('SET TRANSACTION ISOLATION LEVEL '+isolation+' READ WRITE')
            c.execute("SET LOCAL statement_timeout='30s'")
            c.execute("SET LOCAL lock_timeout='5s'")
            assert one(c,'SELECT session_user')==names[name]
            value=one(c,q,params)
            c.execute('SET CONSTRAINTS ALL IMMEDIATE')
            if not commit:
                c.rollback()
            return value

    def snapshot():
        with psycopg.connect(**admin) as c:
            return one(c,"SELECT jsonb_build_object('header',to_jsonb(h),'review',to_jsonb(r),'events',(SELECT count(*) FROM market_rc073.certificate_event e WHERE (e.company_id,e.contract_id)=(h.company_id,h.contract_id)),'seals',(SELECT count(*) FROM market_rc073.submission_snapshot s WHERE (s.company_id,s.contract_id)=(h.company_id,h.contract_id)),'postings',(SELECT count(*) FROM accounting.journal_entry j WHERE j.company_id=h.company_id)) FROM market_rc073.certificate h JOIN market_rc073.certificate_review r USING(company_id,contract_id,certificate_no) WHERE (h.company_id,h.contract_id,h.certificate_no)=(%s,%s,1)",(co,ct))

    initial=snapshot()
    assert initial['header']['state']=='draft' and initial['review']['submitted_sha256'] is None
    assert initial['events']==initial['seals']==initial['postings']==0
    preview=writer_call('author',first_query,(co,ct))
    assert preview==writer_call('author',first_query,(co,ct))
    assert preview['author_id']==users['author'] and preview['row_version']==1
    assert preview['recipe_only'] is True and not preview['production_authorized']
    inputs=preview['material']['source']['calculation_inputs']
    expected=adapter.compare_arithmetic(inputs,preview['material']['amounts'])
    assert expected==result['report']
    projected=adapter._expected_crosscheck(inputs,expected)
    assert projected==preview['material']['amounts']
    assert projected['certificates'][0]['net_to_pay']=='230000.00'
    args=(co,ct,1,preview['source_sha256'],Jsonb(projected),'Synthetic controlled submission')
    rejects=0

    def refuse(name,q,params,code,isolation='SERIALIZABLE'):
        nonlocal rejects
        baseline=snapshot()
        try:
            writer_call(name,q,params,commit=True,isolation=isolation)
        except psycopg.Error as exc:
            assert exc.sqlstate==code,(exc.sqlstate,code)
        else:
            raise AssertionError('Forbidden submission operation accepted')
        assert snapshot()==baseline
        rejects+=1

    for name in ('reviewer','director','peer','outsider','unmapped'):
        refuse(name,first_query,(co,ct),'42501')
        refuse(name,submit_query,args,'42501')
    refuse('author',first_query,(foreign,ct),'42501')
    refuse('author',first_query,(co,ct),'25000',isolation='READ COMMITTED')
    refuse('author',submit_query,(co,ct,2,*args[3:]),'22023')
    refuse('author',submit_query,(co,ct,1,'0'*64,*args[4:]),'55000')
    incorrect=deepcopy(projected)
    incorrect['certificates'][0]['net_to_pay']='230000.01'
    refuse('author',submit_query,(*args[:4],Jsonb(incorrect),args[5]),'55000')
    refuse('author',submit_query,(*args[:5],''),'22023')
    refuse('author','SELECT count(*) FROM market_rc073.submission_snapshot',(),'42501')
    refuse('author','SELECT count(*) FROM market_rc073.certificate',(),'42501')
    assert snapshot()==initial

    # Changing a quantity or a document invalidates the displayed proof.
    # Restore the synthetic fixture only after checking the refusal.
    with psycopg.connect(**admin) as c:
        c.execute('UPDATE market_rc073.certificate_line SET period_quantity=201 WHERE (company_id,contract_id,certificate_no)=(%s,%s,1)',(co,ct))
    refuse('author',submit_query,args,'55000')
    with psycopg.connect(**admin) as c:
        c.execute('UPDATE market_rc073.certificate_line SET period_quantity=1001 WHERE (company_id,contract_id,certificate_no)=(%s,%s,1)',(co,ct))
    refuse('author',first_query,(co,ct),'23514')
    with psycopg.connect(**admin) as c:
        c.execute('UPDATE market_rc073.certificate_line SET period_quantity=200 WHERE (company_id,contract_id,certificate_no)=(%s,%s,1)',(co,ct))
        c.execute("UPDATE documents.document SET sha256=repeat('c',64) WHERE (company_id,id)=(%s,%s)",(co,doc))
    refuse('author',submit_query,args,'55000')
    with psycopg.connect(**admin) as c:
        c.execute("UPDATE documents.document SET sha256=repeat('a',64) WHERE (company_id,id)=(%s,%s)",(co,doc))
    assert preview==writer_call('author',first_query,(co,ct))

    # Successful transition with explicit transaction rollback, then commit
    # exactly once on the isolated fixture.
    rolled_back=writer_call('author',submit_query,args)
    assert rolled_back['state']=='submitted' and snapshot()==initial
    receipt=writer_call('author',submit_query,args,commit=True)
    assert receipt==rolled_back and receipt['source_sha256']==preview['source_sha256']
    assert receipt['state']=='submitted' and receipt['row_version']==2
    assert not receipt['approval_authorized'] and not receipt['posting_authorized'] and not receipt['production_authorized']
    final=snapshot()
    assert final['header']['state']=='submitted' and final['header']['row_version']==2
    assert final['events']==final['seals']==1 and final['postings']==0
    assert final['review']['submitted_sha256']==preview['source_sha256']
    refuse('author',submit_query,args,'42501')
    with psycopg.connect(**admin) as c:
        assert one(c,"SELECT material FROM market_rc073.submission_snapshot WHERE (company_id,contract_id,certificate_no)=(%s,%s,1)",(co,ct))==preview['material']
        for statement in ('UPDATE market_rc073.submission_snapshot SET material=material WHERE (company_id,contract_id,certificate_no)=(%s,%s,1)',
                          'DELETE FROM market_rc073.submission_snapshot WHERE (company_id,contract_id,certificate_no)=(%s,%s,1)'):
            try:
                with c.transaction():
                    c.execute(statement,(co,ct))
            except psycopg.Error as exc:
                assert exc.sqlstate=='55000'
                rejects+=1
            else:
                raise AssertionError('Immutable snapshot changed')
        for name in names.values():
            c.execute(sql.SQL('REVOKE {} FROM {}').format(sql.Identifier(writer),sql.Identifier(name)))
    assert snapshot()==final
    print(f'PASS RC07.3 initial submission: {rejects} denied operations, rollback then committed fixture seal, no postings')

    for name in ('author','reviewer','director'):
        reviewed=live(name)
        assert reviewed['actual_state']=='submitted' and reviewed['row_version']==2
        assert reviewed['actor_id']==users[name] and reviewed['report']==result['report']
    for name in ('peer','outsider','unmapped'):
        live_denied(name)
    with psycopg.connect(**admin) as c:
        assert one(c,'SELECT count(*) FROM market_rc073.certificate_event WHERE company_id=%s AND contract_id=%s',(co,ct))==1
        assert not one(c,'SELECT EXISTS(SELECT 1 FROM accounting.journal_entry WHERE company_id=%s)',(co,))
    print('PASS RC07.3 independent PostgreSQL logins: exact restricted adapter path, repeated reads, actor binding, company isolation, no postings; disposable fixture only')

    # Independent decision connections in the same disposable fixture.
    # The role is only for this test; no direct table privileges or production
    # grants. Give the author both business roles to exercise the explicit
    # self-approval prohibition independently of the coarse role check.
    decision_role='diavifin_rc073_decide_recipe'
    decision_preview='SELECT market_rc073.first_decision_material(%s,%s)'
    decide='SELECT market_rc073.decide_first_certificate(%s,%s,%s,%s,%s,%s,%s)'
    with psycopg.connect(**admin) as c:
        for signature in ('market_rc073.first_decision_material(bigint,bigint)',
                          'market_rc073.decide_first_certificate(bigint,bigint,integer,text,jsonb,text,text)'):
            assert not one(c,"SELECT EXISTS(SELECT 1 FROM pg_proc p CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE p.oid=%s::regprocedure AND a.grantee=0 AND a.privilege_type='EXECUTE')",(signature,))
        c.execute(sql.SQL('CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(decision_role)))
        c.execute(sql.SQL('GRANT USAGE ON SCHEMA market_rc073 TO {}').format(sql.Identifier(decision_role)))
        c.execute(sql.SQL('GRANT EXECUTE ON FUNCTION market_rc073.first_decision_material(bigint,bigint),market_rc073.decide_first_certificate(bigint,bigint,integer,text,jsonb,text,text) TO {}').format(sql.Identifier(decision_role)))
        for name in names.values():
            c.execute(sql.SQL('GRANT {} TO {}').format(sql.Identifier(decision_role),sql.Identifier(name)))
        org=one(c,'SELECT organization_id FROM core.company WHERE id=%s',(co,))
        c.execute("INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,'reviewer')",(org,users['author']))
        c.execute("INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,'reviewer')",(org,co,users['author']))

    baseline=snapshot()
    decision_start=rejects
    review=writer_call('reviewer',decision_preview,(co,ct))
    assert review==writer_call('reviewer',decision_preview,(co,ct))
    assert review['author_id']==users['author'] and review['reviewer_id']==users['reviewer']
    assert review['material']==preview['material'] and review['source_sha256']==receipt['source_sha256']
    assert adapter.compare_arithmetic(review['material']['source']['calculation_inputs'],review['material']['amounts'])==result['report']
    director_review=writer_call('director',decision_preview,(co,ct))
    assert director_review['material']==review['material'] and director_review['reviewer_id']==users['director']
    decision_args=(co,ct,2,review['source_sha256'],Jsonb(projected),'approve','Synthetic independent decision')
    for name in ('author','peer','outsider','unmapped'):
        refuse(name,decision_preview,(co,ct),'42501')
        refuse(name,decide,decision_args,'42501')
    refuse('reviewer',decision_preview,(foreign,ct),'42501')
    refuse('reviewer',decision_preview,(co,ct),'25000',isolation='READ COMMITTED')
    refuse('reviewer',decide,(co,ct,1,*decision_args[3:]),'22023')
    refuse('reviewer',decide,(*decision_args[:3],'0'*64,*decision_args[4:]),'55000')
    refuse('reviewer',decide,(*decision_args[:4],Jsonb(incorrect),*decision_args[5:]),'55000')
    refuse('reviewer',decide,(*decision_args[:5],'unknown',decision_args[6]),'22023')
    refuse('reviewer',decide,(*decision_args[:6],''),'22023')
    refuse('reviewer','SELECT count(*) FROM market_rc073.submission_snapshot',(),'42501')
    refuse('reviewer','SELECT count(*) FROM market_rc073.certificate_event',(),'42501')

    # The submitted quantity is frozen, but legacy referenced sources may
    # still change. A decision must refuse any changed sealed material.
    with psycopg.connect(**admin) as c:
        c.execute("UPDATE market_rc073.revision_item SET unit_price_ht=1001 WHERE (company_id,contract_id,revision_no)=(%s,%s,1)",(co,ct))
    refuse('reviewer',decision_preview,(co,ct),'55000')
    refuse('reviewer',decide,decision_args,'55000')
    with psycopg.connect(**admin) as c:
        c.execute("UPDATE market_rc073.revision_item SET unit_price_ht=1000 WHERE (company_id,contract_id,revision_no)=(%s,%s,1)",(co,ct))
        c.execute("UPDATE market_rc073.item SET label='Changed evidence label' WHERE (company_id,contract_id,item_code)=(%s,%s,'A')",(co,ct))
    refuse('reviewer',decide,decision_args,'55000')
    with psycopg.connect(**admin) as c:
        c.execute("UPDATE market_rc073.item SET label='Synthetic works' WHERE (company_id,contract_id,item_code)=(%s,%s,'A')",(co,ct))
        c.execute("UPDATE documents.document SET sha256=repeat('d',64) WHERE (company_id,id)=(%s,%s)",(co,doc))
    refuse('reviewer',decide,decision_args,'55000')
    with psycopg.connect(**admin) as c:
        c.execute("UPDATE documents.document SET sha256=repeat('a',64) WHERE (company_id,id)=(%s,%s)",(co,doc))
    assert review==writer_call('reviewer',decision_preview,(co,ct))
    assert snapshot()==baseline

    # Exercise the rejected terminal state under rollback, then approve the
    # same unchanged submission exactly once. Both routines must run all
    # deferred lifecycle checks before returning to the restricted login.
    rejected=writer_call('director',decide,(*decision_args[:5],'reject','Synthetic reasoned rejection'))
    assert rejected['state']=='rejected' and rejected['row_version']==3
    assert rejected['reviewer_id']==users['director'] and rejected['source_sha256']==review['source_sha256']
    assert snapshot()==baseline
    rolled_back=writer_call('reviewer',decide,decision_args)
    assert rolled_back['state']=='validated' and rolled_back['row_version']==3 and snapshot()==baseline
    approved=writer_call('reviewer',decide,decision_args,commit=True)
    assert approved==rolled_back and not approved['posting_authorized'] and not approved['production_authorized']
    terminal=snapshot()
    assert terminal['header']['state']=='validated' and terminal['header']['row_version']==3
    assert terminal['review']==baseline['review']
    assert terminal['events']==2 and terminal['seals']==1 and terminal['postings']==0
    refuse('reviewer',decide,decision_args,'42501')
    refuse('director',decide,(*decision_args[:5],'reject','Duplicate terminal decision'),'42501')
    with psycopg.connect(**admin) as c:
        assert one(c,"SELECT material FROM market_rc073.submission_snapshot WHERE (company_id,contract_id,certificate_no)=(%s,%s,1)",(co,ct))==preview['material']
        assert c.execute("SELECT version,action,actor_id,source_sha256 FROM market_rc073.certificate_event WHERE (company_id,contract_id,certificate_no)=(%s,%s,1) ORDER BY version",(co,ct)).fetchall()==[(2,'submit',users['author'],review['source_sha256']),(3,'approve',users['reviewer'],review['source_sha256'])]
        for name in names.values():
            c.execute(sql.SQL('REVOKE {} FROM {}').format(sql.Identifier(decision_role),sql.Identifier(name)))
    assert snapshot()==terminal
    print(f'PASS RC07.3 initial decision: {rejects-decision_start} denied operations, distinct reviewer, rejection and approval rollback, committed approval, unchanged seal, no postings')

    # Successive certificate rehearsal: a future signed revision and cleared
    # advance must not alter the first validated certificate's financial seal.
    # Seed the second draft administratively ONLY in this disposable database.
    # No successive-certificate writer is authorized by the history function.
    history_role='diavifin_rc073_history_recipe'
    history_query='SELECT market_rc073.verify_prior_certificates(%s,%s,%s)'
    signature='market_rc073.verify_prior_certificates(bigint,bigint,integer)'
    with psycopg.connect(**admin) as c:
        assert not one(c,"SELECT EXISTS(SELECT 1 FROM pg_proc p CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE p.oid=%s::regprocedure AND a.grantee=0 AND a.privilege_type='EXECUTE')",(signature,))
        c.execute(sql.SQL('CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(history_role)))
        c.execute(sql.SQL('GRANT USAGE ON SCHEMA market_rc073 TO {}').format(sql.Identifier(history_role)))
        c.execute(sql.SQL('GRANT EXECUTE ON FUNCTION market_rc073.verify_prior_certificates(bigint,bigint,integer) TO {}').format(sql.Identifier(history_role)))
        for name in names.values():
            c.execute(sql.SQL('GRANT {} TO {}').format(sql.Identifier(history_role),sql.Identifier(name)))
        feb=one(c,"SELECT id FROM core.period WHERE (company_id,fiscal_year_id)=(%s,%s) AND label='February'",(co,fy))
        party=one(c,"SELECT party_id FROM operations.contract WHERE (company_id,id)=(%s,%s)",(co,ct))
        doc2=one(c,"INSERT INTO documents.document(company_id,document_type,title,file_name,storage_key,sha256) VALUES(%s,'contract','Synthetic amendment and February certificate','test2.txt','rc073-history-fixture',repeat('b',64)) RETURNING id",(co,))
        c.execute("INSERT INTO market_rc073.revision(company_id,contract_id,revision_no,previous_revision_no,effective_on,reference,document_id,state) VALUES(%s,%s,2,1,'2024-02-01','M-02',%s,'validated')",(co,ct,doc2))
        c.execute("INSERT INTO market_rc073.revision_item VALUES(%s,%s,2,'A',1100,1100,0.2)",(co,ct))
        cash=one(c,"INSERT INTO treasury.cash_account(company_id,code,label,currency_code) VALUES(%s,'RC073-CASH','Synthetic advance account','MAD') RETURNING id",(co,))
        payment=one(c,"INSERT INTO treasury.payment(company_id,party_id,period_id,cash_account_id,payment_date,cleared_on,direction,method,amount,currency_code,payment_state,validation_status,source_document_id) VALUES(%s,%s,%s,%s,'2024-02-05','2024-02-06','outgoing','cash',50000,'MAD','cleared','validated',%s) RETURNING id",(co,party,feb,cash,doc2))
        c.execute("INSERT INTO market_rc073.advance(company_id,contract_id,advance_no,payment_id,document_id,amount_ttc) VALUES(%s,%s,1,%s,%s,50000)",(co,ct,payment,doc2))
        c.execute("INSERT INTO market_rc073.certificate(company_id,contract_id,certificate_no,revision_no,period_id,measured_on,reference,document_id) VALUES(%s,%s,2,2,%s,'2024-02-29','D-2',%s)",(co,ct,feb,doc2))
        c.execute("INSERT INTO market_rc073.certificate_review(company_id,contract_id,certificate_no,author_id) VALUES(%s,%s,2,%s)",(co,ct,users['author']))
        c.execute("INSERT INTO market_rc073.certificate_line VALUES(%s,%s,2,2,'A',150)",(co,ct))
        c.execute("INSERT INTO market_rc073.adjustment(company_id,contract_id,certificate_no,line_no,kind,advance_no,settlement_ttc,reason,document_id) VALUES(%s,%s,2,1,'advance_recovery',1,20000,'Synthetic recovery',%s)",(co,ct,doc2))
        c.execute("INSERT INTO market_rc073.adjustment(company_id,contract_id,certificate_no,line_no,kind,settlement_ttc,reason,document_id) VALUES(%s,%s,2,2,'retention_withheld',5000,'Synthetic withholding',%s),(%s,%s,2,3,'penalty',3000,'Synthetic penalty',%s)",(co,ct,doc2,co,ct,doc2))

    def history_snapshot():
        with psycopg.connect(**admin) as c:
            return one(c,"SELECT jsonb_build_object('headers',(SELECT jsonb_agg(to_jsonb(h) ORDER BY h.certificate_no) FROM market_rc073.certificate h WHERE (h.company_id,h.contract_id)=(%s,%s)),'events',(SELECT count(*) FROM market_rc073.certificate_event e WHERE (e.company_id,e.contract_id)=(%s,%s)),'seals',(SELECT count(*) FROM market_rc073.submission_snapshot s WHERE (s.company_id,s.contract_id)=(%s,%s)),'postings',(SELECT count(*) FROM accounting.journal_entry j WHERE j.company_id=%s))",(co,ct,co,ct,co,ct,co))

    history_before=history_snapshot()
    assert history_before['headers'][0]['state']=='validated'
    assert history_before['headers'][1]['state']=='draft'
    assert history_before['events']==2 and history_before['seals']==1 and history_before['postings']==0
    history=writer_call('author',history_query,(co,ct,2))
    assert history==writer_call('author',history_query,(co,ct,2))
    assert history['verified_count']==1 and history['historical_seals_verified'] is True
    assert history['verified']==[dict(certificate_no=1,cutoff='2024-01-31',source_sha256=review['source_sha256'],
                                      cumulative_certified_ht='200000.00',cumulative_net_to_pay='230000.00')]
    for key in ('document_content_verified','submission_authorized','approval_authorized','posting_authorized','production_authorized'):
        assert history[key] is False
    second_source=history['source']
    second_report=adapter.build(dict(company_id=co,contract_id=ct,certificate_no=2,actor_id=users['author']),second_source)['report']
    with psycopg.connect(**admin) as c:
        assert compare_amounts(c,second_source['calculation_inputs'])==second_report
    assert second_report['certificates'][0]==result['report']['certificates'][0]
    assert second_report['certificates'][1]['certified_ht']=='165000.00'
    assert second_report['certificates'][1]['gross_ttc']=='198000.00'
    assert second_report['certificates'][1]['net_to_pay']=='170000.00'
    assert second_report['current_contract_ht']=='1210000.00'
    assert second_report['cumulative_certified_ht']=='365000.00'
    assert second_report['cumulative_net_to_pay']=='400000.00'
    assert second_report['remaining_quantity_estimate_ht']=='825000.00'
    assert second_report['advance_outstanding']=='30000.00'
    assert second_report['retention_outstanding']=='15000.00'
    assert history_snapshot()==history_before

    history_denied_start=rejects
    for name in ('reviewer','director','peer','outsider','unmapped'):
        refuse(name,history_query,(co,ct,2),'42501')
    refuse('author',history_query,(foreign,ct,2),'42501')
    refuse('author',history_query,(co,ct,1),'22023')
    refuse('author',history_query,(co,ct,101),'22023')
    refuse('author',history_query,(co,ct,3),'42501')
    refuse('author',history_query,(co,ct,2),'25000',isolation='READ COMMITTED')
    refuse('author','SELECT count(*) FROM market_rc073.submission_snapshot',(),'42501')

    # A later document is not part of the first seal; a changed old document,
    # old price, or retroactive revision date invalidates that seal.
    with psycopg.connect(**admin) as c:
        c.execute("UPDATE documents.document SET sha256=repeat('c',64) WHERE (company_id,id)=(%s,%s)",(co,doc2))
    later=writer_call('author',history_query,(co,ct,2))
    assert later['verified']==history['verified'] and later['source']['document_evidence']!=history['source']['document_evidence']
    with psycopg.connect(**admin) as c:
        c.execute("UPDATE documents.document SET sha256=repeat('b',64) WHERE (company_id,id)=(%s,%s)",(co,doc2))
        c.execute("UPDATE documents.document SET sha256=repeat('d',64) WHERE (company_id,id)=(%s,%s)",(co,doc))
    refuse('author',history_query,(co,ct,2),'55000')
    with psycopg.connect(**admin) as c:
        c.execute("UPDATE documents.document SET sha256=repeat('a',64) WHERE (company_id,id)=(%s,%s)",(co,doc))
        c.execute("UPDATE market_rc073.revision_item SET unit_price_ht=1001 WHERE (company_id,contract_id,revision_no)=(%s,%s,1)",(co,ct))
    refuse('author',history_query,(co,ct,2),'55000')
    with psycopg.connect(**admin) as c:
        c.execute("UPDATE market_rc073.revision_item SET unit_price_ht=1000 WHERE (company_id,contract_id,revision_no)=(%s,%s,1)",(co,ct))
        c.execute("UPDATE market_rc073.revision SET effective_on='2024-01-15' WHERE (company_id,contract_id,revision_no)=(%s,%s,2)",(co,ct))
    refuse('author',history_query,(co,ct,2),'55000')
    with psycopg.connect(**admin) as c:
        c.execute("UPDATE market_rc073.revision SET effective_on='2024-02-01' WHERE (company_id,contract_id,revision_no)=(%s,%s,2)",(co,ct))
    assert history==writer_call('author',history_query,(co,ct,2))
    assert history_snapshot()==history_before

    # The historical verifier is NOT a second-certificate approval gate.
    # An invalid current draft still requires the full Python validation.
    with psycopg.connect(**admin) as c:
        c.execute("UPDATE market_rc073.certificate_line SET period_quantity=901 WHERE (company_id,contract_id,certificate_no)=(%s,%s,2)",(co,ct))
    excessive=writer_call('author',history_query,(co,ct,2))
    assert excessive['verified_count']==1 and excessive['submission_authorized'] is False
    try:
        adapter.build(dict(company_id=co,contract_id=ct,certificate_no=2,actor_id=users['author']),excessive['source'])
    except ValueError:
        pass
    else:
        raise AssertionError('Cumulative overrun accepted by calculation engine')
    with psycopg.connect(**admin) as c:
        c.execute("UPDATE market_rc073.certificate_line SET period_quantity=150 WHERE (company_id,contract_id,certificate_no)=(%s,%s,2)",(co,ct))
    assert history==writer_call('author',history_query,(co,ct,2))
    with psycopg.connect(**admin) as c:
        for name in names.values():
            c.execute(sql.SQL('REVOKE {} FROM {}').format(sql.Identifier(history_role),sql.Identifier(name)))
        assert one(c,"SELECT material FROM market_rc073.submission_snapshot WHERE (company_id,contract_id,certificate_no)=(%s,%s,1)",(co,ct))==preview['material']
    assert history_snapshot()==history_before
    print(f'PASS RC07.3 successive history: {rejects-history_denied_start} refusals, first seal unchanged, revision and advance parity, current draft not authorized; no postings')

    # Full successive lifecycle on a disposable DB. Independent authenticated
    # sessions receive only the prototype entry points; no direct DML grants.
    successive_role='diavifin_rc073_successive_recipe'
    next_preview='SELECT market_rc073.successive_material(%s,%s,%s,%s)'
    next_transition='SELECT market_rc073.transition_successive(%s,%s,%s,%s,%s,%s,%s,%s)'
    with psycopg.connect(**admin) as c:
        for signature in ('market_rc073.successive_material(bigint,bigint,integer,text)',
                          'market_rc073.transition_successive(bigint,bigint,integer,integer,text,jsonb,text,text)',
                          'market_rc073.assert_successive_inputs(bigint,bigint,integer,date)'):
            assert not one(c,"SELECT EXISTS(SELECT 1 FROM pg_proc p CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE p.oid=%s::regprocedure AND a.grantee=0 AND a.privilege_type='EXECUTE')",(signature,))
        c.execute(sql.SQL('CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(successive_role)))
        c.execute(sql.SQL('GRANT USAGE ON SCHEMA market_rc073 TO {}').format(sql.Identifier(successive_role)))
        c.execute(sql.SQL('GRANT EXECUTE ON FUNCTION market_rc073.successive_material(bigint,bigint,integer,text),market_rc073.transition_successive(bigint,bigint,integer,integer,text,jsonb,text,text) TO {}').format(sql.Identifier(successive_role)))
        for name in names.values():
            c.execute(sql.SQL('GRANT {} TO {}').format(sql.Identifier(successive_role),sql.Identifier(name)))

    # Capture every seal, review and event, not just counts, so refusals
    # and rollbacks must leave the complete audit trail unchanged.
    def successive_snapshot():
        with psycopg.connect(**admin) as c:
            return one(c,"SELECT jsonb_build_object('headers',(SELECT jsonb_agg(to_jsonb(h) ORDER BY certificate_no) FROM market_rc073.certificate h WHERE (company_id,contract_id)=(%s,%s)),'reviews',(SELECT jsonb_agg(to_jsonb(r) ORDER BY certificate_no) FROM market_rc073.certificate_review r WHERE (company_id,contract_id)=(%s,%s)),'events',(SELECT jsonb_agg(to_jsonb(e) ORDER BY certificate_no,version) FROM market_rc073.certificate_event e WHERE (company_id,contract_id)=(%s,%s)),'seals',(SELECT jsonb_agg(to_jsonb(s) ORDER BY certificate_no) FROM market_rc073.submission_snapshot s WHERE (company_id,contract_id)=(%s,%s)),'postings',(SELECT count(*) FROM accounting.journal_entry WHERE company_id=%s))",(co,ct,co,ct,co,ct,co,ct,co))

    denied_count=0
    def refuse_next(name,q,params,code,isolation='SERIALIZABLE'):
        nonlocal denied_count
        before=successive_snapshot()
        try:
            writer_call(name,q,params,commit=True,isolation=isolation)
        except psycopg.Error as exc:
            assert exc.sqlstate==code,(exc.sqlstate,code)
        else:
            raise AssertionError('Forbidden successive operation accepted')
        assert successive_snapshot()==before
        denied_count+=1

    second_before=successive_snapshot()
    p2=writer_call('author',next_preview,(co,ct,2,'submit'))
    assert p2==writer_call('author',next_preview,(co,ct,2,'submit'))
    assert p2['verified_prior_count']==1 and p2['row_version']==1
    inp2=p2['material']['source']['calculation_inputs']
    assert adapter.compare_arithmetic(inp2,p2['material']['amounts'])==second_report
    amounts2=adapter._expected_crosscheck(inp2,second_report)
    assert amounts2==p2['material']['amounts']
    args2=(co,ct,2,1,p2['source_sha256'],Jsonb(amounts2),'submit','Synthetic second submission')
    for name in ('reviewer','director','peer','outsider','unmapped'):
        refuse_next(name,next_preview,(co,ct,2,'submit'),'42501')
        refuse_next(name,next_transition,args2,'42501')
    refuse_next('author',next_preview,(foreign,ct,2,'submit'),'42501')
    refuse_next('author',next_preview,(co,ct,1,'submit'),'22023')
    refuse_next('author',next_preview,(co,ct,2,'submit'),'25000',isolation='READ COMMITTED')
    refuse_next('author',next_transition,(*args2[:3],2,*args2[4:]),'22023')
    refuse_next('author',next_transition,(*args2[:4],'0'*64,*args2[5:]),'55000')
    wrong2=deepcopy(amounts2);wrong2['certificates'][-1]['net_to_pay']='170000.01'
    refuse_next('author',next_transition,(*args2[:5],Jsonb(wrong2),*args2[6:]),'55000')
    refuse_next('author','SELECT count(*) FROM market_rc073.submission_snapshot',(),'42501')

    # The database itself, not only Python, must reject these invalid
    # financial inputs. Restore each deliberately damaged synthetic draft.
    for statement,restore in (
        ("UPDATE market_rc073.certificate_line SET period_quantity=901 WHERE (company_id,contract_id,certificate_no)=(%s,%s,2)",
         "UPDATE market_rc073.certificate_line SET period_quantity=150 WHERE (company_id,contract_id,certificate_no)=(%s,%s,2)"),
        ("UPDATE market_rc073.revision_item SET contracted_quantity=199 WHERE (company_id,contract_id,revision_no)=(%s,%s,2)",
         "UPDATE market_rc073.revision_item SET contracted_quantity=1100 WHERE (company_id,contract_id,revision_no)=(%s,%s,2)"),
        ("UPDATE market_rc073.adjustment SET settlement_ttc=50001 WHERE (company_id,contract_id,certificate_no,line_no)=(%s,%s,2,1)",
         "UPDATE market_rc073.adjustment SET settlement_ttc=20000 WHERE (company_id,contract_id,certificate_no,line_no)=(%s,%s,2,1)"),
        ("UPDATE market_rc073.adjustment SET kind='retention_released',settlement_ttc=10001 WHERE (company_id,contract_id,certificate_no,line_no)=(%s,%s,2,2)",
         "UPDATE market_rc073.adjustment SET kind='retention_withheld',settlement_ttc=5000 WHERE (company_id,contract_id,certificate_no,line_no)=(%s,%s,2,2)"),
        ("UPDATE market_rc073.adjustment SET settlement_ttc=300000 WHERE (company_id,contract_id,certificate_no,line_no)=(%s,%s,2,3)",
         "UPDATE market_rc073.adjustment SET settlement_ttc=3000 WHERE (company_id,contract_id,certificate_no,line_no)=(%s,%s,2,3)"),
    ):
        with psycopg.connect(**admin) as c:
            c.execute(statement,(co,ct))
        refuse_next('author',next_preview,(co,ct,2,'submit'),'23514')
        with psycopg.connect(**admin) as c:
            c.execute(restore,(co,ct))
    assert p2==writer_call('author',next_preview,(co,ct,2,'submit'))
    assert successive_snapshot()==second_before
    rolled2=writer_call('author',next_transition,args2)
    assert rolled2['state']=='submitted' and successive_snapshot()==second_before

    # Race two identical submissions through separate serializable sessions.
    # Exactly one may commit; a stale/serialization refusal is expected.
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    barrier=Barrier(2,timeout=10)
    def concurrent_submit():
        barrier.wait()
        try:
            return ('committed',writer_call('author',next_transition,args2,commit=True))
        except psycopg.Error as exc:
            return ('refused',exc.sqlstate)
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures=[executor.submit(concurrent_submit) for _ in range(2)]
        outcomes=[future.result(timeout=45) for future in futures]
    wins=[v for k,v in outcomes if k=='committed']
    losses=[v for k,v in outcomes if k=='refused']
    assert wins==[rolled2] and len(losses)==1 and losses[0] in ('40001','42501'),outcomes
    submitted2=successive_snapshot()
    assert [h['state'] for h in submitted2['headers']]==['validated','submitted']
    assert len(submitted2['events'])==3 and len(submitted2['seals'])==2 and submitted2['postings']==0
    assert submitted2['seals'][0]==second_before['seals'][0]
    refuse_next('author',next_transition,args2,'42501')

    review2=writer_call('reviewer',next_preview,(co,ct,2,'decide'))
    assert review2['material']==p2['material'] and review2['source_sha256']==p2['source_sha256']
    assert review2['actor_id']==users['reviewer'] and review2['row_version']==2
    args_review2=(co,ct,2,2,p2['source_sha256'],Jsonb(amounts2),'approve','Synthetic second approval')
    for name in ('author','peer','outsider','unmapped'):
        refuse_next(name,next_transition,args_review2,'42501')
    # Author has both analyst and reviewer role, so this is a genuine
    # dual-role self-approval refusal. Later document changes also fail.
    with psycopg.connect(**admin) as c:
        c.execute("UPDATE documents.document SET sha256=repeat('c',64) WHERE (company_id,id)=(%s,%s)",(co,doc2))
    refuse_next('reviewer',next_transition,args_review2,'55000')
    with psycopg.connect(**admin) as c:
        c.execute("UPDATE documents.document SET sha256=repeat('b',64) WHERE (company_id,id)=(%s,%s)",(co,doc2))
    rejected2=writer_call('director',next_transition,(*args_review2[:6],'reject','Synthetic reasoned rejection'))
    assert rejected2['state']=='rejected' and successive_snapshot()==submitted2
    approved2=writer_call('reviewer',next_transition,args_review2,commit=True)
    assert approved2['state']=='validated' and approved2['row_version']==3
    assert not approved2['posting_authorized'] and not approved2['production_authorized']
    terminal2=successive_snapshot()
    assert [h['state'] for h in terminal2['headers']]==['validated','validated']
    assert terminal2['seals']==submitted2['seals'] and len(terminal2['events'])==4 and terminal2['postings']==0
    refuse_next('reviewer',next_transition,args_review2,'42501')

    # Create the third draft using the actual restricted entry point rather
    # than direct administrative certificate DML. Existing validated source
    # references are fixture data, not implicitly created by this service.
    draft_role='diavifin_rc073_draft_recipe'
    save_draft='SELECT market_rc073.save_certificate_draft(%s,%s,%s,%s,%s)'
    draft_signature='market_rc073.save_certificate_draft(bigint,bigint,integer,text,jsonb)'
    with psycopg.connect(**admin) as c:
        assert not one(c,"SELECT EXISTS(SELECT 1 FROM pg_proc p CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE p.oid=%s::regprocedure AND a.grantee=0 AND a.privilege_type='EXECUTE')",(draft_signature,))
        c.execute(sql.SQL('CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(draft_role)))
        c.execute(sql.SQL('GRANT USAGE ON SCHEMA market_rc073 TO {}').format(sql.Identifier(draft_role)))
        c.execute(sql.SQL('GRANT EXECUTE ON FUNCTION market_rc073.save_certificate_draft(bigint,bigint,integer,text,jsonb) TO {}').format(sql.Identifier(draft_role)))
        for name in names.values():
            c.execute(sql.SQL('GRANT {} TO {}').format(sql.Identifier(draft_role),sql.Identifier(name)))
        doc3=one(c,"INSERT INTO documents.document(company_id,document_type,title,file_name,storage_key,sha256) VALUES(%s,'contract','Synthetic third certificate','test3.txt','rc073-third-fixture',repeat('e',64)) RETURNING id",(co,))
        foreign_doc=one(c,"INSERT INTO documents.document(company_id,document_type,title,file_name,storage_key,sha256) VALUES(%s,'contract','Other company evidence','foreign.txt','rc073-foreign-draft-fixture',repeat('f',64)) RETURNING id",(foreign,))
    payload3=dict(period_id=feb,measured_on='2024-02-29',reference='D-3',document_id=doc3,
                  physical_fraction='0.400000',
                  lines=[dict(item_code='A',period_quantity='50')],
                  adjustments=[dict(line_no=1,kind='advance_recovery',advance_no=1,amount_ht=None,
                                    amount_tax=None,settlement_ttc='10000',
                                    reason='Synthetic third recovery',document_id=doc3)])

    def draft_snapshot():
        with psycopg.connect(**admin) as c:
            material=one(c,"SELECT jsonb_build_object('lines',(SELECT coalesce(jsonb_agg(to_jsonb(l) ORDER BY certificate_no,item_code),'[]'::jsonb) FROM market_rc073.certificate_line l WHERE (company_id,contract_id)=(%s,%s)),'adjustments',(SELECT coalesce(jsonb_agg(to_jsonb(a) ORDER BY certificate_no,line_no),'[]'::jsonb) FROM market_rc073.adjustment a WHERE (company_id,contract_id)=(%s,%s)))",(co,ct,co,ct))
        return dict(lifecycle=successive_snapshot(),material=material)

    draft_refusals=0
    def reject_draft(name,no,expected,payload,code,company=None,isolation='SERIALIZABLE'):
        nonlocal draft_refusals
        before=draft_snapshot()
        try:
            writer_call(name,save_draft,(co if company is None else company,ct,no,expected,Jsonb(payload)),commit=True,isolation=isolation)
        except psycopg.Error as exc:
            assert exc.sqlstate==code,(exc.sqlstate,code)
        else:
            raise AssertionError('Invalid draft operation accepted')
        assert draft_snapshot()==before
        draft_refusals+=1

    def change_payload(change,base=None):
        value=deepcopy(payload3 if base is None else base)
        change(value)
        return value

    initial3=draft_snapshot()
    for name in ('reviewer','director','outsider','unmapped'):
        reject_draft(name,3,None,payload3,'42501')
    reject_draft('author',3,None,payload3,'42501',company=foreign)
    reject_draft('author',3,None,payload3,'25000',isolation='READ COMMITTED')
    reject_draft('author',4,None,payload3,'23514')
    reject_draft('author',3,'0'*64,payload3,'55000')
    for change,code in (
        (lambda p:p.update(extra=True),'22023'),
        (lambda p:p.pop('reference'),'22023'),
        (lambda p:p.update(physical_fraction='1.1'),'22023'),
        (lambda p:p.update(period_id=True),'22023'),
        (lambda p:p.update(document_id=foreign_doc),'23514'),
        (lambda p:p.update(measured_on='2024/02/29'),'22023'),
        (lambda p:p['lines'][0].update(period_quantity=50.0),'22023'),
        (lambda p:p['lines'][0].update(period_quantity='0'),'22023'),
        (lambda p:p['lines'][0].update(period_quantity='50.0000001'),'22023'),
        (lambda p:p['lines'][0].update(item_code='UNKNOWN'),'23503'),
        (lambda p:p['lines'].append(deepcopy(p['lines'][0])),'23505'),
        (lambda p:p['adjustments'][0].update(settlement_ttc='40000'),'23514'),
        (lambda p:p['lines'][0].update(period_quantity='751'),'23514'),
    ):
        reject_draft('author',3,None,change_payload(change),code)
    assert draft_snapshot()==initial3
    rolled_save=writer_call('author',save_draft,(co,ct,3,None,Jsonb(payload3)))
    assert rolled_save['created'] and rolled_save['state']=='draft'
    assert draft_snapshot()==initial3
    created=writer_call('author',save_draft,(co,ct,3,None,Jsonb(payload3)),commit=True)
    assert created==rolled_save and created['author_id']==users['author']
    assert created['preview']['material']['header']['revision_no']==2
    assert created['preview']['verified_prior_count']==2
    assert not created['submission_authorized'] and not created['production_authorized']
    assert created['preview']['material']['amounts']['certificates'][-1]['net_to_pay']=='56000.00'
    created_sha=created['source_sha256']
    created_snapshot=draft_snapshot()
    reject_draft('author',3,None,payload3,'55000')
    reject_draft('peer',3,created_sha,payload3,'42501')
    reject_draft('author',2,None,payload3,'42501')
    reject_draft('author',3,'0'*64,payload3,'55000')

    # Invalid replacement fails after child DELETE/INSERT has begun:
    # full snapshot must still be identical, including the original lines.
    reject_draft('author',3,created_sha,change_payload(lambda p:p['lines'][0].update(period_quantity='751')),'23514')
    reject_draft('author',3,created_sha,change_payload(lambda p:p['adjustments'][0].update(settlement_ttc='40000')),'23514')
    assert draft_snapshot()==created_snapshot
    changed_payload=change_payload(lambda p:p['lines'][0].update(period_quantity='60'))
    changed=writer_call('author',save_draft,(co,ct,3,created_sha,Jsonb(changed_payload)),commit=True)
    assert changed['created'] is False and changed['source_sha256']!=created_sha
    assert changed['preview']['material']['amounts']['certificates'][-1]['net_to_pay']=='69200.00'
    reject_draft('author',3,created_sha,payload3,'55000')
    changed_snapshot=draft_snapshot()
    assert changed_snapshot['lifecycle']['seals']==initial3['lifecycle']['seals']
    assert changed_snapshot['lifecycle']['events']==initial3['lifecycle']['events']
    # Restore the intended synthetic third draft through the same API.
    restored=writer_call('author',save_draft,(co,ct,3,changed['source_sha256'],Jsonb(payload3)),commit=True)
    assert restored['created'] is False and restored['source_sha256']==created_sha
    assert draft_snapshot()==created_snapshot
    with psycopg.connect(**admin) as c:
        for name in names.values():
            c.execute(sql.SQL('REVOKE {} FROM {}').format(sql.Identifier(draft_role),sql.Identifier(name)))
    print(f'PASS RC07.3 draft save: {draft_refusals} denied operations, atomic creation and replacement, stale proof, rollback and historical seals unchanged')
    before3=successive_snapshot()
    p3=writer_call('author',next_preview,(co,ct,3,'submit'))
    assert p3['verified_prior_count']==2
    inp3=p3['material']['source']['calculation_inputs']
    report3=adapter.compare_arithmetic(inp3,p3['material']['amounts'])
    assert report3['certificates'][:2]==second_report['certificates']
    assert report3['certificates'][2]['net_to_pay']=='56000.00'
    assert report3['cumulative_certified_ht']=='420000.00'
    assert report3['cumulative_net_to_pay']=='456000.00'
    assert report3['advance_outstanding']=='20000.00'
    assert report3['remaining_quantity_estimate_ht']=='770000.00'
    assert successive_snapshot()==before3
    # Individually valid recovery 40000 would exceed the advance when
    # added to the previous recovery 20000.
    with psycopg.connect(**admin) as c:
        c.execute("UPDATE market_rc073.adjustment SET settlement_ttc=40000 WHERE (company_id,contract_id,certificate_no,line_no)=(%s,%s,3,1)",(co,ct))
    refuse_next('author',next_preview,(co,ct,3,'submit'),'23514')
    with psycopg.connect(**admin) as c:
        c.execute("UPDATE market_rc073.adjustment SET settlement_ttc=10000 WHERE (company_id,contract_id,certificate_no,line_no)=(%s,%s,3,1)",(co,ct))
    assert p3==writer_call('author',next_preview,(co,ct,3,'submit'))
    assert successive_snapshot()==before3
    with psycopg.connect(**admin) as c:
        for name in names.values():
            c.execute(sql.SQL('REVOKE {} FROM {}').format(sql.Identifier(successive_role),sql.Identifier(name)))
    assert successive_snapshot()==before3
    print(f'PASS RC07.3 successive lifecycle: {denied_count} denied operations, exactly one concurrent submission, second approval and rejection rollback, two historical seals verified for third draft, no postings')

    # End-to-end trusted Python orchestration through restricted independent
    # SQLAlchemy connections. Only the disposable Cloud8 fixture gets these
    # grants. Neither a browser nor a production login is provisioned.
    from backend import market_pg_service_rc073 as service
    from unittest.mock import patch
    with psycopg.connect(**admin) as c:
        c.execute(sql.SQL('CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(service.ROLE)))
        c.execute(sql.SQL('GRANT USAGE ON SCHEMA market_rc073 TO {}').format(sql.Identifier(service.ROLE)))
        for signature in service.FUNCTIONS:
            assert not one(c,"SELECT EXISTS(SELECT 1 FROM pg_proc p CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE p.oid=%s::regprocedure AND a.grantee=0 AND a.privilege_type='EXECUTE')",(signature,))
            if signature!=adapter.FUNCTION:
                c.execute(sql.SQL('GRANT EXECUTE ON FUNCTION {} TO {}').format(sql.SQL(signature),sql.Identifier(service.ROLE)))
        for name in names.values():
            c.execute(sql.SQL('GRANT {} TO {}').format(sql.Identifier(service.ROLE),sql.Identifier(name)))

    def backend_call(name,fn,*args,commit=False,isolation='SERIALIZABLE',
                     no=3,contract=None,scope=None,fail_after=None):
        request=dict(company_id=co,contract_id=ct if contract is None else contract,
                     certificate_no=no,actor_id=users.get(name,users['author']))
        request.update(scope or {})
        url=URL.create('postgresql+psycopg',username=names[name],password=password,
                       host='127.0.0.1',port=port,database=env['PGDATABASE'])
        engine=create_engine(url,poolclass=NullPool,hide_parameters=True,
                             isolation_level=isolation,connect_args={'connect_timeout':5})
        try:
            with engine.connect() as connection:
                with connection.begin() as tx:
                    if fail_after is not None:
                        # Inject a corrupted readback ONLY after executing
                        # the real SQL mutation; commit the outer transaction
                        # to prove the service's own savepoint undoes the DML.
                        original=service._query
                        injected=[]
                        def corrupt(conn,statement,params):
                            value=original(conn,statement,params)
                            if statement==fail_after:
                                injected.append(True)
                                value=deepcopy(value)
                                value['source_sha256']='0'*64
                            return value
                        with patch.object(service,'_query',side_effect=corrupt):
                            try:
                                fn(connection,request,*args)
                            except ValueError:
                                assert injected==[True]
                            else:
                                raise AssertionError('Corrupted post-write receipt accepted')
                        return 'rolled_back_savepoint'
                    result=fn(connection,request,*args)
                    if not commit:
                        tx.rollback()
                    return result
        finally:
            engine.dispose()

    backend_denials=0
    def backend_denied(name,fn,*args,code=None,**kwargs):
        nonlocal backend_denials
        before=draft_snapshot()
        try:
            backend_call(name,fn,*args,commit=True,**kwargs)
        except DBAPIError as exc:
            assert code is not None and exc.orig.sqlstate==code,(exc.orig.sqlstate,code)
        except ValueError:
            assert code is None
        else:
            raise AssertionError('Forbidden backend request accepted')
        assert draft_snapshot()==before
        backend_denials+=1

    backend_before=draft_snapshot()
    bp=backend_call('author',service.preview,'submit')
    assert bp['source_sha256']==p3['source_sha256']
    assert bp['workpaper']['report']==report3 and bp['arithmetic_agrees'] is True
    assert bp['production_authorized'] is False
    for name in ('reviewer','director','peer','outsider','unmapped'):
        backend_denied(name,service.preview,'submit',code='42501')
    backend_denied('author',service.preview,'submit',scope={'actor_id':users['reviewer']})
    backend_denied('author',service.preview,'submit',scope={'company_id':foreign},code='42501')
    backend_denied('author',service.preview,'submit',scope={'certificate_no':True})
    backend_denied('author',service.preview,'submit',isolation='READ COMMITTED')
    backend_denied('author',service.transition,'0'*64,'submit','Synthetic stale proof')
    backend_denied('author',service.save_draft,bp['source_sha256'],
                   change_payload(lambda p:p['lines'][0].update(period_quantity='751')),code='23514')
    assert draft_snapshot()==backend_before

    edited_payload=change_payload(lambda p:p['lines'][0].update(period_quantity='60'))
    assert backend_call('author',service.save_draft,bp['source_sha256'],edited_payload,
                        fail_after=service.SAVE)=='rolled_back_savepoint'
    assert draft_snapshot()==backend_before
    edited=backend_call('author',service.save_draft,bp['source_sha256'],edited_payload,commit=True)
    assert edited['workpaper']['report']['certificates'][-1]['net_to_pay']=='69200.00'
    backend_denied('author',service.save_draft,bp['source_sha256'],payload3,code='55000')
    restored=backend_call('author',service.save_draft,edited['receipt']['source_sha256'],payload3,commit=True)
    assert restored['receipt']['source_sha256']==bp['source_sha256']
    assert restored['workpaper']['report']==report3 and draft_snapshot()==backend_before

    assert backend_call('author',service.transition,bp['source_sha256'],'submit','Synthetic Python submission',
                        fail_after=service.TRANSITIONS[False,'submit'])=='rolled_back_savepoint'
    assert draft_snapshot()==backend_before
    submitted3=backend_call('author',service.transition,bp['source_sha256'],'submit','Synthetic Python submission',commit=True)
    assert submitted3['receipt']['state']=='submitted'
    assert submitted3['workpaper']['report']==report3
    submitted_snapshot=draft_snapshot()
    assert len(submitted_snapshot['lifecycle']['seals'])==3
    assert submitted_snapshot['lifecycle']['seals'][:2]==backend_before['lifecycle']['seals']
    assert len(submitted_snapshot['lifecycle']['events'])==5
    backend_denied('author',service.transition,bp['source_sha256'],'submit','Duplicate submission',code='42501')
    backend_denied('author',service.transition,bp['source_sha256'],'approve','Dual-role self approval',code='42501')
    rp3=backend_call('reviewer',service.preview,'decide')
    assert rp3['source_sha256']==bp['source_sha256'] and rp3['workpaper']['report']==report3
    rejection=backend_call('director',service.transition,rp3['source_sha256'],'reject','Synthetic reasoned rejection')
    assert rejection['receipt']['state']=='rejected' and draft_snapshot()==submitted_snapshot
    approval=backend_call('reviewer',service.transition,rp3['source_sha256'],'approve','Synthetic Python approval',commit=True)
    assert approval['receipt']['state']=='validated' and approval['receipt']['row_version']==3
    assert approval['production_authorized'] is False
    terminal3=draft_snapshot()
    assert [h['state'] for h in terminal3['lifecycle']['headers']]==['validated']*3
    assert terminal3['lifecycle']['seals']==submitted_snapshot['lifecycle']['seals']
    assert len(terminal3['lifecycle']['events'])==6 and terminal3['lifecycle']['postings']==0
    backend_denied('reviewer',service.transition,rp3['source_sha256'],'approve','Duplicate decision',code='42501')

    # A separate synthetic market covers the initial-certificate backend
    # branches and a committed rejection. Market/BOQ references are created
    # by the test administrator because their writer is not implemented.
    with psycopg.connect(**admin) as c:
        market=one(c,"SELECT jsonb_build_object('project_id',project_id,'party_id',party_id) FROM operations.contract WHERE (company_id,id)=(%s,%s)",(co,ct))
        initial_contract=one(c,"INSERT INTO operations.contract(company_id,party_id,reference,contract_type,start_date,currency_code,project_id,source_document_id,validation_status) VALUES(%s,%s,'RC073-BACKEND-INITIAL','purchase','2024-01-01','MAD',%s,%s,'validated') RETURNING id",(co,market['party_id'],market['project_id'],doc))
        c.execute("INSERT INTO market_rc073.item VALUES(%s,%s,'A','Synthetic initial works','m2')",(co,initial_contract))
        c.execute("INSERT INTO market_rc073.revision(company_id,contract_id,revision_no,effective_on,reference,document_id,state) VALUES(%s,%s,1,'2024-01-01','RC073-BACKEND-R1',%s,'validated')",(co,initial_contract,doc))
        c.execute("INSERT INTO market_rc073.revision_item VALUES(%s,%s,1,'A',1000,1000,0.2)",(co,initial_contract))
    initial_payload=dict(period_id=per,measured_on='2024-01-31',reference='RC073-BACKEND-D1',document_id=doc,
                         physical_fraction=None,lines=[dict(item_code='A',period_quantity='200')],
                         adjustments=[dict(line_no=1,kind='retention_withheld',advance_no=None,
                                           amount_ht=None,amount_tax=None,settlement_ttc='10000',
                                           reason='Synthetic initial retention',document_id=doc)])
    first=backend_call('author',service.save_draft,None,initial_payload,no=1,contract=initial_contract,commit=True)
    first_hash=first['receipt']['source_sha256']
    assert first['receipt']['created'] and first['workpaper']['report']['certificates'][0]['net_to_pay']=='230000.00'
    first_submit=backend_call('author',service.transition,first_hash,'submit','Synthetic initial Python submission',
                              no=1,contract=initial_contract,commit=True)
    assert first_submit['receipt']['state']=='submitted'
    first_review=backend_call('reviewer',service.preview,'decide',no=1,contract=initial_contract)
    assert first_review['source_sha256']==first_hash
    first_reject=backend_call('reviewer',service.transition,first_hash,'reject','Synthetic committed initial rejection',
                              no=1,contract=initial_contract,commit=True)
    assert first_reject['receipt']['state']=='rejected' and first_reject['receipt']['row_version']==3
    with psycopg.connect(**admin) as c:
        assert c.execute("SELECT state,row_version FROM market_rc073.certificate WHERE (company_id,contract_id,certificate_no)=(%s,%s,1)",(co,initial_contract)).fetchone()==('rejected',3)
        assert c.execute("SELECT action,source_sha256 FROM market_rc073.certificate_event WHERE (company_id,contract_id,certificate_no)=(%s,%s,1) ORDER BY version",(co,initial_contract)).fetchall()==[('submit',first_hash),('reject',first_hash)]
        assert one(c,'SELECT count(*) FROM accounting.journal_entry WHERE company_id=%s',(co,))==0

    # Mount the proposed router only in this test application. Exercise real
    # pilot sessions, membership/read/write policies and independent mapped
    # PostgreSQL connections; do not override the authentication dependency.
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient
    from backend import collaboration as pilot, market_api_rc073 as api
    from backend import read_access, write_access, mfa
    from backend.archive_key import init_key
    import tempfile
    import time
    from contextlib import ExitStack

    with psycopg.connect(**admin) as c:
        http_contracts={}
        for suffix in ('approve','reject'):
            market_id=one(c,"INSERT INTO operations.contract(company_id,party_id,reference,contract_type,start_date,currency_code,project_id,source_document_id,validation_status) VALUES(%s,%s,%s,'purchase','2024-01-01','MAD',%s,%s,'validated') RETURNING id",(co,market['party_id'],'RC073-HTTP-'+suffix,market['project_id'],doc))
            http_contracts[suffix]=market_id
            c.execute("INSERT INTO market_rc073.item VALUES(%s,%s,'A','Synthetic HTTP works','m2')",(co,market_id))
            c.execute("INSERT INTO market_rc073.revision(company_id,contract_id,revision_no,effective_on,reference,document_id,state) VALUES(%s,%s,1,'2024-01-01','HTTP-R1',%s,'validated')",(co,market_id,doc))
            c.execute("INSERT INTO market_rc073.revision_item VALUES(%s,%s,1,'A',1000,1000,0.2)",(co,market_id))

    def http_snapshot():
        with psycopg.connect(**admin) as c:
            return one(c,"SELECT jsonb_build_object('headers',(SELECT coalesce(jsonb_agg(to_jsonb(h) ORDER BY contract_id,certificate_no),'[]'::jsonb) FROM market_rc073.certificate h WHERE company_id=%s),'lines',(SELECT coalesce(jsonb_agg(to_jsonb(l) ORDER BY contract_id,certificate_no,item_code),'[]'::jsonb) FROM market_rc073.certificate_line l WHERE company_id=%s),'adjustments',(SELECT coalesce(jsonb_agg(to_jsonb(a) ORDER BY contract_id,certificate_no,line_no),'[]'::jsonb) FROM market_rc073.adjustment a WHERE company_id=%s),'reviews',(SELECT coalesce(jsonb_agg(to_jsonb(r) ORDER BY contract_id,certificate_no),'[]'::jsonb) FROM market_rc073.certificate_review r WHERE company_id=%s),'events',(SELECT coalesce(jsonb_agg(to_jsonb(e) ORDER BY contract_id,certificate_no,version),'[]'::jsonb) FROM market_rc073.certificate_event e WHERE company_id=%s),'seals',(SELECT coalesce(jsonb_agg(to_jsonb(s) ORDER BY contract_id,certificate_no),'[]'::jsonb) FROM market_rc073.submission_snapshot s WHERE company_id=%s),'postings',(SELECT count(*) FROM accounting.journal_entry WHERE company_id=%s))",(co,co,co,co,co,co,co))

    http_denials=0
    with tempfile.TemporaryDirectory(prefix='diavifin-rc073-http-') as td:
        settings_env={'DIAVIFIN_DATABASE_URL':'sqlite:///'+str(Path(td)/'pilot.sqlite3'),
                      'DIAVIFIN_ARCHIVE_KEY_FILE':str(Path(td)/'archive.key'),
                      'DIAVIFIN_ENABLE_MARKET_HTTP_RECIPE':'1'}
        assert pilot._engine is None,'HTTP fixture requires a separate unused pilot engine'
        with patch.dict(os.environ,settings_env), ExitStack() as stack:
            stack.callback(lambda: setattr(pilot,'_engine',None))
            init_key()
            ids={};clients={};engines={};bindings={}
            app=FastAPI()
            app.include_router(pilot.router)
            app.include_router(read_access.router)
            app.include_router(write_access.router)
            def resolve(wid,user):
                binding=bindings.get((wid,user['id']))
                if binding is None:
                    raise HTTPException(403,'Affectation de recette absente.')
                return binding
            app.include_router(api.make_recipe_router(resolve))
            password_http='Synthetic-rc073-HTTP-Only!'+secrets.token_hex(8)
            headers={'X-DIAVIFIN-Request':'workspace'}
            base='/api/collab'
            for name in ('admin','author','reviewer','director','peer','outsider','unmapped'):
                login='rc073-http-'+name
                ids[name]=pilot.create_account(login,'Synthetic HTTP '+name,password_http,name=='admin')
                secret=secrets.token_bytes(20)
                past=int(time.time())-90
                mfa.enroll(login,password_http,secret,mfa.code_at(secret,past//30),past)
                client=stack.enter_context(TestClient(app,base_url='https://testserver'))
                clients[name]=client
                logged=client.post(base+'/login',headers=headers,json={'login':login,'password':password_http,'otp':mfa.code_at(secret,int(time.time())//30)})
                assert logged.status_code==200,('Synthetic HTTP login',name,logged.status_code)
                assert logged.json()['id']==ids[name]
            stack.callback(pilot._engine.dispose)
            anonymous=stack.enter_context(TestClient(app,base_url='https://testserver'))
            admin_client=clients['admin']
            def ok(response,expected=200):
                assert response.status_code==expected,('HTTP recipe',response.status_code,expected,response.text[:300])
                return response.json()
            wid=ok(admin_client.post(base+'/admin/workspaces',headers=headers,json={'label':'Synthetic RC073 HTTP'}))['id']
            family=write_access.catalog()[0].get('sector.project_progress')
            assert family is not None
            def set_role(name,role):
                ok(admin_client.put(f'{base}/admin/workspaces/{wid}/members',headers=headers,json={'user_id':ids[name],'role':role}))
            def set_read(name,mode='full'):
                ok(admin_client.put(f'{base}/admin/workspaces/{wid}/members/{ids[name]}/read-policy',headers=headers,json={'mode':mode,'forms':{},'approved_only':True,'years':None}))
            def set_write(name,actions):
                ok(admin_client.put(f'{base}/admin/workspaces/{wid}/members/{ids[name]}/write-policy',headers=headers,json={'restricted':True,'families':{family:actions},'special':[]}))
            for name,role in (('author','reviewer'),('reviewer','reviewer'),('director','reviewer'),('peer','editor'),('unmapped','editor')):
                set_role(name,role)
                set_read(name)
                set_write(name,['create','edit','submit','approve'])
            set_read('admin')
            for name in ('author','reviewer','director','peer','outsider'):
                url=URL.create('postgresql+psycopg',username=names[name],password=password,host='127.0.0.1',
                               port=port,database=env['PGDATABASE'])
                engine=create_engine(url,poolclass=NullPool,hide_parameters=True,isolation_level='SERIALIZABLE',
                                     connect_args={'connect_timeout':5})
                engines[name]=engine
                stack.callback(engine.dispose)
                bindings[(wid,ids[name])]=api.RecipeBinding(wid,ids[name],co,users[name],engine,api.ACTIONS)
            prefix=f'{base}/workspaces/{wid}/market-recipe'
            target=f'{prefix}/markets/{http_contracts["approve"]}/certificates/1'
            rejected_target=f'{prefix}/markets/{http_contracts["reject"]}/certificates/1'
            new_body=dict(expected_sha256=None,payload=initial_payload)

            def denied(client,method,url,status,**kwargs):
                nonlocal http_denials
                before=http_snapshot()
                response=client.request(method,url,**kwargs)
                assert response.status_code==status,('HTTP refusal',method,status,response.status_code,response.text[:300])
                assert http_snapshot()==before
                http_denials+=1

            author_client=clients['author']
            reviewer_client=clients['reviewer']
            denied(anonymous,'GET',target+'/preview',401)
            denied(author_client,'POST',target,403,json=new_body)
            denied(clients['outsider'],'POST',target,404,headers=headers,json=new_body)
            denied(clients['unmapped'],'POST',target,403,headers=headers,json=new_body)
            with patch.dict(os.environ,{'DIAVIFIN_ENABLE_MARKET_HTTP_RECIPE':'0'}):
                denied(author_client,'POST',target,503,headers=headers,json=new_body)
            set_write('author',[])
            denied(author_client,'POST',target,403,headers=headers,json=new_body)
            set_write('author',['create','edit','submit','approve'])
            set_read('author','filtered')
            denied(author_client,'POST',target,403,headers=headers,json=new_body)
            set_read('author')
            original_binding=bindings[(wid,ids['author'])]
            bindings[(wid,ids['author'])]=api.RecipeBinding(wid,ids['author'],co,users['author'],engines['author'],frozenset({'preview_submit'}))
            denied(author_client,'POST',target,403,headers=headers,json=new_body)
            bindings[(wid,ids['author'])]=api.RecipeBinding(wid,ids['author'],co,users['reviewer'],engines['author'],api.ACTIONS)
            denied(author_client,'POST',target,422,headers=headers,json=new_body)
            bindings[(wid,ids['author'])]=original_binding
            for extra in ('actor_id','company_id','amounts','role'):
                denied(author_client,'POST',target,422,headers=headers,json={**new_body,extra:1})
            denied(author_client,'POST',target,415,headers=headers,content='not json')
            denied(author_client,'POST',target,413,headers={**headers,'Content-Type':'application/json'},content=b' '* (api.MAX_BODY+1))
            denied(author_client,'POST',target,422,headers={**headers,'Content-Type':'application/json'},content='{"expected_sha256":null,"expected_sha256":null,"payload":{}}')
            denied(author_client,'POST',target,422,headers=headers,json=dict(expected_sha256=None,payload={**initial_payload,'physical_fraction':0.5}))
            initial_http=http_snapshot()
            response=author_client.post(target,headers=headers,json=new_body)
            created_http=ok(response,201)
            assert response.headers['cache-control']=='no-store'
            assert created_http['receipt']['state']=='draft'
            assert created_http['workpaper']['report']['certificates'][0]['net_to_pay']=='230000.00'
            assert created_http['production_authorized'] is False
            hash_http=created_http['receipt']['source_sha256']
            denied(author_client,'POST',target,409,headers=headers,json=new_body)
            denied(clients['peer'],'PUT',target,403,headers=headers,json=dict(expected_sha256=hash_http,payload=initial_payload))
            denied(reviewer_client,'GET',target+'/preview',403)
            before_preview=http_snapshot()
            response=author_client.get(target+'/preview')
            assert ok(response)['source_sha256']==hash_http and response.headers['cache-control']=='no-store'
            assert http_snapshot()==before_preview
            edited_payload_http=deepcopy(initial_payload);edited_payload_http['lines'][0]['period_quantity']='201'
            edited_http=ok(author_client.put(target,headers=headers,json=dict(expected_sha256=hash_http,payload=edited_payload_http)))
            assert edited_http['workpaper']['report']['certificates'][0]['net_to_pay']=='231200.00'
            denied(author_client,'PUT',target,409,headers=headers,json=dict(expected_sha256=hash_http,payload=initial_payload))
            hash_http=edited_http['receipt']['source_sha256']
            action_body=dict(expected_sha256=hash_http,reason='Synthetic HTTP submission')
            denied(author_client,'POST',target+'/submit',422,headers=headers,json={**action_body,'amounts':{}})
            assert ok(author_client.post(target+'/submit',headers=headers,json=action_body))['receipt']['state']=='submitted'
            denied(author_client,'POST',target+'/approve',403,headers=headers,json=action_body)
            denied(clients['peer'],'POST',target+'/approve',403,headers=headers,json=action_body)
            review_http=ok(reviewer_client.get(target+'/preview',params={'stage':'decide'}))
            assert review_http['source_sha256']==hash_http
            assert ok(reviewer_client.post(target+'/approve',headers=headers,json=dict(expected_sha256=hash_http,reason='Synthetic HTTP approval')))['receipt']['state']=='validated'
            denied(reviewer_client,'POST',target+'/approve',403,headers=headers,json=action_body)
            reject_http=ok(author_client.post(rejected_target,headers=headers,json=new_body),201)
            reject_body=dict(expected_sha256=reject_http['receipt']['source_sha256'],reason='Synthetic HTTP rejection')
            assert ok(author_client.post(rejected_target+'/submit',headers=headers,json=reject_body))['receipt']['state']=='submitted'
            assert ok(clients['director'].post(rejected_target+'/reject',headers=headers,json=reject_body))['receipt']['state']=='rejected'
            ok(reviewer_client.post(base+'/logout',headers=headers))
            denied(reviewer_client,'GET',target+'/preview',401)
            final_http=http_snapshot()
            assert final_http['postings']==initial_http['postings']==0
            assert len(final_http['events'])==len(initial_http['events'])+4
            assert len(final_http['seals'])==len(initial_http['seals'])+2
            assert all(row in final_http['headers'] for row in initial_http['headers'])
            assert all(row in final_http['seals'] for row in initial_http['seals'])
            assert all(row in final_http['events'] for row in initial_http['events'])
            assert draft_snapshot()==terminal3
    print(f'PASS RC07.3 HTTP recipe: {http_denials} denied requests, real pilot authentication and MFA, mapped individual PostgreSQL roles, create/edit/submit/approve/reject, unchanged history, no postings')
    with psycopg.connect(**admin) as c:
        for name in names.values():
            c.execute(sql.SQL('REVOKE {} FROM {}').format(sql.Identifier(service.ROLE),sql.Identifier(name)))
    assert draft_snapshot()==terminal3
    print(f'PASS RC07.3 trusted Python service: {backend_denials} denied requests, savepoint rollback after actual writes, third approval, initial committed rejection, no postings')






if __name__=='__main__':
    main()
