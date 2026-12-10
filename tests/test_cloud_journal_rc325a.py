"""Cloud4: offline input/target gates and optional actual disposable PostgreSQL tests."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from threading import Barrier
from unittest.mock import MagicMock, patch
import json
import os
import secrets
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import cloud_journal as j
from sqlalchemy.engine import URL
from tools.recipe_failure_diagnostic import diagnostic_line, execution_stage


def fails(fn):
    try: fn()
    except (ValueError, ArithmeticError): return
    raise AssertionError('Invalid input accepted')


def payload(company=1,journal=2,period=3,accounts=(4,5),request='request-001',number='OD-001',day='2026-01-15'):
    return {'company_id':company,'request_id':request,'journal_id':journal,'period_id':period,'accounting_date':day,
            'entry_number':number,'label':'Synthetic recipe','lines':[{'account_id':accounts[0],'label':'Debit','debit':123.45,'credit':0},{'account_id':accounts[1],'label':'Credit','debit':0,'credit':123.45}]}


def offline():
    base={'DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_CLOUD4_DATABASE_URL':'postgresql+psycopg://alice:synthetic@127.0.0.1/diavifin_test_normalized_cloud4'}
    assert j.target_url(base).database=='diavifin_test_normalized_cloud4'
    for replacement in ('diavifin_test_cloud','diavifin_test_normalized_cloud3','production'):
        fails(lambda:j.target_url({**base,'DIAVIFIN_CLOUD4_DATABASE_URL':base['DIAVIFIN_CLOUD4_DATABASE_URL'].replace('diavifin_test_normalized_cloud4',replacement)}))
    fails(lambda:j.target_url({**base,'DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'0'}))
    fails(lambda:j.target_url({**base,'DIAVIFIN_NORMALIZED_DATABASE_URL':base['DIAVIFIN_CLOUD4_DATABASE_URL']}))
    fails(lambda:j.target_url({**base,'DIAVIFIN_CLOUD4_DATABASE_URL':base['DIAVIFIN_CLOUD4_DATABASE_URL'].replace('127.0.0.1','example.com')}))
    # Verify the direct-driver contract offline, without requiring psycopg or a server.
    with patch.object(j,'_connection') as factory:
        context=factory.return_value
        conn=context.__enter__.return_value
        results=[MagicMock() for _ in range(6)]
        results[3].fetchone.return_value=('diavifin_test_normalized_cloud4',160000,'alice','alice',True,False,False,False,False,False,True)
        results[4].fetchone.return_value=(False,)
        results[5].fetchone.return_value=(17,)
        params={'company_id':1,'request_id':'synthetic'}
        conn.execute.side_effect=results
        assert j.execute('inspect',params,base)==17
        assert factory.call_args.args[0]==j.target_url(base)
        assert j._decode_json('{"amount":123.45}')['amount']==Decimal('123.45')
        assert conn.execute.call_args.args==('SELECT cloud4.inspect(%(company_id)s,%(request_id)s)',params)
        assert conn.execute.call_args_list[0].args==("SET LOCAL search_path=pg_catalog",)
        assert context.__exit__.call_args.args==(None,None,None)
        for index,value in ((5,True),(6,True),(7,True),(8,True),(9,True),(10,False),(4,False)):
            conn.execute.reset_mock()
            ident=['diavifin_test_normalized_cloud4',160000,'alice','alice',True,False,False,False,False,False,True]
            ident[index]=value
            results[3].fetchone.return_value=tuple(ident)
            conn.execute.side_effect=results
            fails(lambda:j.execute('inspect',params,base))
            assert conn.execute.call_count==4
            assert context.__exit__.call_args.args[0] is j.JournalRecipeError
        results[3].fetchone.return_value=('diavifin_test_normalized_cloud4',160000,'alice','alice',True,False,False,False,False,False,True)
        results[4].fetchone.return_value=(True,)
        conn.execute.reset_mock()
        conn.execute.side_effect=results
        fails(lambda:j.execute('inspect',params,base))
        assert conn.execute.call_count==5
        # A driver failure at each SQL call must retain its bounded diagnostic stage.
        from sqlalchemy.exc import DBAPIError
        results[4].fetchone.return_value=(False,)
        for index,stage in enumerate(('cloud4_search_path','cloud4_statement_timeout',
                                      'cloud4_lock_timeout','cloud4_identity_guard',
                                      'cloud4_pilot_guard','cloud4_sql_command')):
            error=DBAPIError(None,None,Exception('synthetic private detail'),hide_parameters=True)
            steps=list(results);steps[index]=error
            conn.execute.side_effect=steps
            try:
                j.execute('inspect',params,base)
            except DBAPIError as exc:
                assert execution_stage(exc)==stage
                assert 'synthetic private detail' not in diagnostic_line(stage,exc)
            else:
                raise AssertionError('Driver error swallowed')
        for method,stage in (('__enter__','cloud4_connect'),('__exit__','cloud4_commit')):
            mock=getattr(context,method)
            mock.side_effect=DBAPIError(None,None,Exception('private'),hide_parameters=True)
            conn.execute.side_effect=results
            try:
                j.execute('inspect',params,base)
            except DBAPIError as exc:
                assert execution_stage(exc)==stage
            else:
                raise AssertionError('Transaction error swallowed')
            finally:
                mock.side_effect=None
        factory.reset_mock()
        fails(lambda:j.execute('inspect',{'company_id':1},base))
        factory.assert_not_called()
    good=payload();parsed=j.parse_submission(json.dumps(good));assert parsed['lines'].count('123.45')==2 and parsed['accounting_date'].isoformat()=='2026-01-15' 
    exact=json.dumps(good).replace('123.45','9999999999999999.99')
    assert j.parse_submission(exact)['lines'].count('9999999999999999.99')==2
    for key,value in [('request_id','bad/id'),('company_id',True),('accounting_date','2026-02-30'),('label',' '),('lines',[])]:
        fails(lambda:j.parse_submission(json.dumps({**good,key:value})))
    for key,value in [('debit',123.451),('debit',-1),('debit','123.45'),('debit',0),('credit',1),('debit',float('nan')),('account_id',True),('label','')]:
        bad=deepcopy(good);bad['lines'][0][key]=value;fails(lambda:j.parse_submission(json.dumps(bad)))
    bad=deepcopy(good);bad['lines'][1]['account_id']=bad['lines'][0]['account_id'];fails(lambda:j.parse_submission(json.dumps(bad)))
    fails(lambda:j.parse_submission(json.dumps(good).replace('"company_id": 1','"company_id": 1, "company_id": 2')))
    amendment={k:good[k] for k in ('company_id','request_id','label','lines')};amendment['version']=1
    parsed=j.parse_amendment(json.dumps(amendment));assert parsed['version']==1 and parsed['lines'].count('123.45')==2
    exact_amend=json.dumps(amendment).replace('123.45','9999999999999999.99')
    assert j.parse_amendment(exact_amend)['lines'].count('9999999999999999.99')==2
    for key,value in [('version',True),('version',0),('version',2**31),('version','1'),('company_id',False),('request_id','../bad'),('label',' '),('lines',[])]:
        fails(lambda:j.parse_amendment(json.dumps({**amendment,key:value})))
    for key,value in [('debit',123.451),('credit',1),('account_id',True),('debit','123.45'),('label','')]:
        bad=deepcopy(amendment);bad['lines'][0][key]=value;fails(lambda:j.parse_amendment(json.dumps(bad)))
    fails(lambda:j.parse_amendment(json.dumps({**amendment,'posting_state':'posted'})))
    fails(lambda:j.parse_amendment(json.dumps(amendment).replace('"version": 1','"version": 1, "version": 2')))
    assert str(j.COMMANDS['amend'])=='SELECT cloud4.amend(:company_id,:request_id,:version,:label,CAST(:lines AS jsonb))'
    sql=(Path(__file__).resolve().parents[1]/'database/migrations/025_cloud4_transaction_recipe.sql').read_text()
    assert 'session_user' in sql and 's.author_id=who' in sql and 'core.rc261_lock(p_company)' in sql
    assert 'REVOKE ALL ON ALL FUNCTIONS IN SCHEMA cloud4 FROM PUBLIC' in sql and 'SECURITY DEFINER SET search_path=pg_catalog' in sql
    assert 'cloud4.amend(bigint,text,integer,text,jsonb)' in sql
    assert 'PERFORM cloud4.validate_lines(p_company,p_lines);' in sql
    assert 'FOR SHARE OF s,u,c,a,m' in sql and 'Cloud4 linked or extended entry cannot be amended' in sql
    assert 'cloud4.validate_lines(bigint,jsonb)' not in sql.split('GRANT EXECUTE ON FUNCTION')[-1]
    assert 'accounting.journal_entry' in sql and 'accounting.journal_line' in sql and 'CREATE TABLE accounting.journal_entry' not in sql
    from tools.audit_schema import Inventory, parts
    root=Path(__file__).resolve().parents[1]/'database'
    migrations=['DIAVIFIN_database.sql','migrations/0002_collaboration_DRAFT.sql','migrations/009_reporting_dashboard.sql','migrations/010_group_review.sql']+[str(x.relative_to(root)) for x in sorted((root/'migrations').glob('0[12][0-9]_*.sql')) if 16<=int(x.name[:3])<=25]
    inventory=Inventory()
    for f in migrations: inventory.feed(root/f)
    report=inventory.report()
    assert not report['errors'] and report['tables']==150 and report['foreign_keys']==727
    assert len(parts(sql))==23
    print('PASS cloud4 offline: exact MAD decimals, submission and amendment validation, duplicate keys, target/consent/TLS gates, SQL contract markers; no PostgreSQL execution.')


def postgres():
    import psycopg
    from psycopg import sql
    from psycopg.types.json import Jsonb
    assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1'
    assert os.environ.get('PGHOST')=='127.0.0.1' and os.environ.get('PGDATABASE')=='diavifin_test_normalized_cloud4'
    db=os.environ['PGDATABASE'];port=int(os.environ['PGPORT']);password=secrets.token_hex(24)
    admin=dict(host='127.0.0.1',port=port,dbname=db,user=os.environ['PGUSER'],password=os.environ['PGPASSWORD'])
    def one(conn,q,params=()):return conn.execute(q,params).fetchone()[0]
    roles={'author':['analyst','reviewer'],'reviewer':['reviewer'],'director':['director'],'outsider':['analyst'],'peer':['analyst']}
    users={}
    with psycopg.connect(**admin) as c:
        assert one(c,'SELECT current_database()')==db and one(c,'SELECT count(*) FROM core.organization')==0
        org=one(c,"INSERT INTO core.organization(code,name) VALUES('CLOUD4_TEST','Synthetic Cloud4') RETURNING id")
        co=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'A','Synthetic A') RETURNING id",(org,))
        other=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'B','Synthetic B') RETURNING id",(org,))
        for name,rights in roles.items():
            login='cloud4_'+name
            c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            c.execute(sql.SQL('GRANT diavifin_cloud4_operator TO {}').format(sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name) VALUES(%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login));users[name]=uid
            c.execute('INSERT INTO cloud4.login_scope VALUES(%s,%s)',(login,uid))
            for role in rights:
                c.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,%s)',(org,uid,role))
                c.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,%s)',(org,other if name=='outsider' else co,uid,role))
        fy=one(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'2026','2026-01-01','2026-12-31') RETURNING id",(co,))
        annual=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'2026','year','2026-01-01','2026-12-31') RETURNING id",(co,fy))
        jan=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Jan','month','2026-01-01','2026-01-31') RETURNING id",(co,fy))
        jr=one(c,"INSERT INTO accounting.journal(company_id,code,name,journal_type,validation_status) VALUES(%s,'OD','General','general','validated') RETURNING id",(co,))
        a1=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'5141','Bank','5','asset','validated') RETURNING id",(co,))
        a2=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'7111','Sales','7','income','validated') RETURNING id",(co,))
        foreign=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'5141','Bank','5','asset','validated') RETURNING id",(other,))
    # Keep the application role unable to call internal integrity routines
    # or read business tables; the deferred trigger must work at real COMMIT.
    with psycopg.connect(**admin) as c:
        assert one(c,"SELECT prosecdef AND proconfig=ARRAY['search_path=pg_catalog']::text[] FROM pg_proc WHERE oid='operations.rc262_check()'::regprocedure")
        assert not one(c,"SELECT has_schema_privilege('cloud4_author','operations','USAGE')")
        assert not one(c,"SELECT has_table_privilege('cloud4_author','operations.invoice','SELECT')")
        assert not one(c,"SELECT has_function_privilege('cloud4_author','operations.rc262_check()','EXECUTE')")
        assert not one(c,"SELECT has_function_privilege('cloud4_author','operations.rc262_assert_company(bigint)','EXECUTE')")
    def env(name):
        return {'DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':URL.create('postgresql+psycopg',username='cloud4_'+name,password=password,host='127.0.0.1',port=port,database=db).render_as_string(hide_password=False)}
    def run(name,action,params):return j.execute(action,params,env(name))
    def submit(req='req1',num='OD-1',day='2026-01-15',period=annual,accounts=(a1,a2)):
        return j.parse_submission(json.dumps(payload(co,jr,period,accounts,req,num,day)))
    def decision(req,version=1,decision='approve'):
        return {'company_id':co,'request_id':req,'version':version,'decision':decision,'reason':'Synthetic human decision'}
    def denied(fn):
        from sqlalchemy.exc import DBAPIError
        try:fn()
        except DBAPIError as e:
            assert e.orig.sqlstate in {'42501','23514','23505','55000','22023'},e.orig.sqlstate
            return
        raise AssertionError('Forbidden SQL accepted')
    def raw(name,q,params=()):
        with psycopg.connect(**{**admin,'user':'cloud4_'+name,'password':password}) as c:
            return c.execute(q,params).fetchall()
    def raw_denied(name,q,params=()):
        try:raw(name,q,params)
        except psycopg.Error as e:
            assert e.sqlstate in {'42501','23514','23505','55000','22023'},e.sqlstate;return
        raise AssertionError('Forbidden SQL accepted')
    p=submit()
    try:
        eid=run('author','submit',p)
    except Exception as exc:
        print(diagnostic_line('cloud4_client', exc), file=sys.stderr, flush=True)
        # The driver adapter records the exact failing stage without SQL or parameters.
        print(diagnostic_line(execution_stage(exc), exc), file=sys.stderr, flush=True)
        # Distinguish driver authentication from SQLAlchemy initialization.
        # Direct probe is read-only, on the same disposable local role/database.
        try:
            with psycopg.connect(**{**admin,'user':'cloud4_author','password':password},connect_timeout=5) as c:
                assert one(c,'SELECT 1') == 1
            print(diagnostic_line('cloud4_direct'), file=sys.stderr, flush=True)
        except Exception as probe_exc:
            print(diagnostic_line('cloud4_direct', probe_exc), file=sys.stderr, flush=True)
        # Identify which optional/standard metadata operations fail under the
        # same individual restricted role, without logging raw driver messages.
        probe_args={**admin,'user':'cloud4_author','password':password,'connect_timeout':5}
        try:
            with psycopg.connect(**probe_args) as c:
                c.execute('SET TRANSACTION READ ONLY')
                for query in ('SELECT pg_catalog.version()', 'SELECT current_schema()',
                              'SHOW transaction isolation level', 'SHOW standard_conforming_strings',
                              'SHOW max_identifier_length'):
                    c.execute(query).fetchone()
            print(diagnostic_line('cloud4_metadata'), file=sys.stderr, flush=True)
        except Exception as probe_exc:
            print(diagnostic_line('cloud4_metadata', probe_exc), file=sys.stderr, flush=True)
        try:
            from psycopg.types import TypeInfo
            with psycopg.connect(**probe_args) as c:
                c.execute('SET TRANSACTION READ ONLY')
                TypeInfo.fetch(c, 'hstore')
            print(diagnostic_line('cloud4_hstore'), file=sys.stderr, flush=True)
        except Exception as probe_exc:
            print(diagnostic_line('cloud4_hstore', probe_exc), file=sys.stderr, flush=True)
        raise
    assert run('author','submit',p)==eid
    denied(lambda:run('author','submit',{**p,'label':'Different'}))
    denied(lambda:run('outsider','inspect',{'company_id':co,'request_id':'req1'}))
    denied(lambda:run('author','decide',decision('req1')))
    denied(lambda:run('reviewer','decide',decision('req1',2)))
    denied(lambda:run('author','submit',submit('foreign','OD-X',accounts=(a1,foreign))))
    denied(lambda:run('author','submit',submit('duplicate','OD-1')))
    # Bypass Python validation: server must reject an unbalanced input atomically.
    raw_denied('author','SELECT cloud4.submit(%s,%s,%s,%s,%s,%s,%s,%s)',(co,'bad',jr,annual,'2026-01-15','OD-BAD','Bad',Jsonb([{'account_id':a1,'label':'D','debit':2,'credit':0},{'account_id':a2,'label':'C','debit':0,'credit':1}])))
    raw_denied('author','SELECT * FROM accounting.journal_entry')
    raw_denied('reviewer','UPDATE cloud4.submission SET state=\'approved\'')
    raw_denied('reviewer','SELECT cloud4.actor(%s,%s)',(co,['reviewer']))
    denied(lambda:run('director','close-period',{'company_id':co,'period_id':jan,'reason':'Pending'}))
    info=run('reviewer','inspect',{'company_id':co,'request_id':'req1'});assert info['state']=='submitted' and info['version']==1
    # Correct a submission before review, preserving its ID and line identities.
    amended={'company_id':co,'request_id':'req1','version':1,'label':'Corrected synthetic label',
             'lines':[{'account_id':a1,'label':'Debit corrected','debit':234.56,'credit':0},
                      {'account_id':a2,'label':'Credit corrected','debit':0,'credit':234.56}]}
    parsed=j.parse_amendment(json.dumps(amended))
    with psycopg.connect(**admin) as c:
        old_ids=c.execute('SELECT id FROM accounting.journal_line WHERE entry_id=%s ORDER BY line_number',(eid,)).fetchall()
    denied(lambda:run('outsider','amend',parsed))
    denied(lambda:run('reviewer','amend',parsed))
    denied(lambda:run('peer','amend',parsed))
    raw_denied('author','SELECT cloud4.validate_lines(%s,%s)',(co,Jsonb(amended['lines'])))
    bad=deepcopy(amended['lines']);bad[1]['credit']=1
    raw_denied('author','SELECT cloud4.amend(%s,%s,%s,%s,%s)',(co,'req1',1,'Bad',Jsonb(bad)))
    bad=deepcopy(amended['lines']);bad[1]['account_id']=foreign
    raw_denied('author','SELECT cloud4.amend(%s,%s,%s,%s,%s)',(co,'req1',1,'Foreign',Jsonb(bad)))
    bad=deepcopy(amended['lines']);bad[0]['debit']=469.12;bad.append(deepcopy(bad[1]))
    raw_denied('author','SELECT cloud4.amend(%s,%s,%s,%s,%s)',(co,'req1',1,'Extra line',Jsonb(bad)))
    assert run('author','inspect',{'company_id':co,'request_id':'req1'})['version']==1
    # Fail on the second line after the first SQL UPDATE. The transaction must
    # restore the actual lines, header, submission and audit (not sequences).
    with psycopg.connect(**admin) as c:
        c.execute("ALTER TABLE accounting.journal_line ADD CONSTRAINT rc22_amend_test_failure CHECK(label<>'Credit corrected')")
    try:
        denied(lambda:run('author','amend',parsed))
        assert run('author','inspect',{'company_id':co,'request_id':'req1'})['version']==1
        with psycopg.connect(**admin) as c:
            assert one(c,'SELECT sum(debit) FROM accounting.journal_line WHERE entry_id=%s',(eid,))==Decimal('123.45')
            assert one(c,"SELECT count(*) FROM audit.change_log WHERE company_id=%s AND action='UPDATE' AND table_name='journal_line' AND (new_data->>'entry_id')::bigint=%s",(co,eid))==0
    finally:
        with psycopg.connect(**admin) as c:
            c.execute('ALTER TABLE accounting.journal_line DROP CONSTRAINT rc22_amend_test_failure')
    # Two concurrent corrections with the same expected version: one succeeds.
    from sqlalchemy.exc import DBAPIError
    barrier=Barrier(2)
    def concurrent_amend(_):
        barrier.wait(timeout=10)
        try:return run('author','amend',parsed)
        except DBAPIError as exc:
            assert exc.orig.sqlstate=='55000';return None
    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(concurrent_amend,[1,2])).count(eid)==1
    info=run('reviewer','inspect',{'company_id':co,'request_id':'req1'})
    assert info['version']==2 and info['state']=='submitted' and info['payload']['lines'][0]['debit']==Decimal('234.56')
    denied(lambda:run('author','amend',parsed))
    denied(lambda:run('author','submit',p)) # old payload now conflicts; no duplicate entry
    denied(lambda:run('reviewer','decide',decision('req1',1)))
    denied(lambda:run('author','decide',decision('req1',2)))
    with psycopg.connect(**admin) as c:
        assert c.execute('SELECT id FROM accounting.journal_line WHERE entry_id=%s ORDER BY line_number',(eid,)).fetchall()==old_ids
        assert one(c,"SELECT count(*) FROM audit.change_log WHERE company_id=%s AND table_name='journal_entry' AND record_id=%s AND actor_id=%s AND action='UPDATE'",(co,eid,users['author']))==1
        assert one(c,"SELECT count(*) FROM audit.change_log WHERE company_id=%s AND table_name='journal_line' AND (new_data->>'entry_id')::bigint=%s AND actor_id=%s AND action='UPDATE'",(co,eid,users['author']))==2
    assert run('reviewer','decide',decision('req1',2))==eid
    denied(lambda:run('author','amend',{**parsed,'version':3}))
    denied(lambda:run('reviewer','decide',decision('req1')))
    with psycopg.connect(**admin) as c:
        assert one(c,'SELECT posting_state FROM accounting.journal_entry WHERE id=%s',(eid,))=='posted'
        assert one(c,'SELECT count(*) FROM accounting.journal_entry WHERE company_id=%s',(co,))==1
        assert one(c,'SELECT count(*) FROM audit.change_log WHERE company_id=%s AND table_name=\'journal_entry\' AND record_id=%s AND actor_id=%s AND action=\'UPDATE\'',(co,eid,users['reviewer']))==1
    # Simultaneous identical requests must create exactly one entry.
    barrier=Barrier(2);q=submit('race','OD-RACE','2026-02-01')
    def racing_submit(_):barrier.wait(timeout=10);return run('author','submit',q)
    with ThreadPoolExecutor(2) as pool:ids=list(pool.map(racing_submit,[0,1]))
    assert ids[0]==ids[1]
    barrier=Barrier(2)
    def racing_review(name):
        from sqlalchemy.exc import DBAPIError
        barrier.wait(timeout=10)
        try:run(name,'decide',decision('race'));return 'approved'
        except DBAPIError as e:assert e.orig.sqlstate=='55000';return 'denied'
    with ThreadPoolExecutor(2) as pool:assert sorted(pool.map(racing_review,['reviewer','director']))==['approved','denied']
    run('author','submit',submit('reject','OD-REJECT','2026-02-02'))
    run('reviewer','decide',decision('reject',decision='reject'))
    denied(lambda:run('reviewer','close-period',{'company_id':co,'period_id':jan,'reason':'Wrong role'}))
    run('director','close-period',{'company_id':co,'period_id':jan,'reason':'Synthetic close'})
    denied(lambda:run('author','submit',submit('closed','OD-CLOSED','2026-01-20',annual)))
    denied(lambda:run('author','submit',submit('closed2','OD-CLOSED2','2026-01-20',jan)))
    # Simultaneous close / submit: whichever acquires company lock first wins.
    # February already has only decided entries; use the annual period and March date.
    barrier=Barrier(2)
    def race_close_or_submit(kind):
        from sqlalchemy.exc import DBAPIError
        barrier.wait(timeout=10)
        try:
            if kind=='close':run('director','close-period',{'company_id':co,'period_id':annual,'reason':'Race close'})
            else:run('author','submit',submit('race-close','OD-RACE-CLOSE','2026-03-01'))
            return 'ok'
        except DBAPIError as e:assert e.orig.sqlstate in {'23514','55000'};return 'denied'
    with ThreadPoolExecutor(2) as pool:assert sorted(pool.map(race_close_or_submit,['close','submit']))==['denied','ok']
    with psycopg.connect(**admin) as c:
        assert one(c,"SELECT count(*) FROM accounting.journal_entry WHERE company_id=%s AND posting_state='posted'",(co,))==2
        assert one(c,"SELECT count(*) FROM accounting.journal_line WHERE entry_id=%s",(eid,))==2
        assert one(c,"SELECT sum(debit-credit) FROM accounting.journal_line WHERE entry_id=%s",(eid,))==0
        assert one(c,"SELECT count(*) FROM cloud4.period_closure WHERE company_id=%s",(co,))>=1
        try:
            with c.transaction():c.execute('UPDATE accounting.journal_line SET label=\'tampered\' WHERE entry_id=%s',(eid,))
        except psycopg.Error as e:assert e.sqlstate=='P0001'
        else:raise AssertionError('Posted line mutable')
    print('PASS cloud4 actual PostgreSQL: atomic submission, authorization, stale review, exact balance, author-only versioned amendment with stable line IDs and audit, idempotency, concurrent amendment/submission/review/closure, posted immutability, period overlap and audit; synthetic only.')


if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()
