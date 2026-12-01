"""Cloud4: offline input/target gates and optional actual disposable PostgreSQL tests."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from threading import Barrier
import json
import os
import secrets
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import cloud_journal as j
from sqlalchemy.engine import URL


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
    good=payload();parsed=j.parse_submission(json.dumps(good));assert parsed['lines'].count('123.45')==2 and parsed['accounting_date'].isoformat()=='2026-01-15'
    exact=json.dumps(good).replace('123.45','9999999999999999.99')
    assert j.parse_submission(exact)['lines'].count('9999999999999999.99')==2
    for key,value in [('request_id','bad/id'),('company_id',True),('accounting_date','2026-02-30'),('label',' '),('lines',[])]:
        fails(lambda:j.parse_submission(json.dumps({**good,key:value})))
    for key,value in [('debit',123.451),('debit',-1),('debit','123.45'),('debit',0),('credit',1),('debit',float('nan')),('account_id',True),('label','')]:
        bad=deepcopy(good);bad['lines'][0][key]=value;fails(lambda:j.parse_submission(json.dumps(bad)))
    bad=deepcopy(good);bad['lines'][1]['account_id']=bad['lines'][0]['account_id'];fails(lambda:j.parse_submission(json.dumps(bad)))
    fails(lambda:j.parse_submission(json.dumps(good).replace('"company_id": 1','"company_id": 1, "company_id": 2')))
    sql=(Path(__file__).resolve().parents[1]/'database/migrations/025_cloud4_transaction_recipe.sql').read_text()
    assert 'session_user' in sql and 's.author_id=who' in sql and 'core.rc261_lock(p_company)' in sql
    assert 'REVOKE ALL ON ALL FUNCTIONS IN SCHEMA cloud4 FROM PUBLIC' in sql and 'SECURITY DEFINER SET search_path=pg_catalog' in sql
    assert 'accounting.journal_entry' in sql and 'accounting.journal_line' in sql and 'CREATE TABLE accounting.journal_entry' not in sql
    from tools.audit_schema import Inventory, parts
    root=Path(__file__).resolve().parents[1]/'database'
    migrations=['DIAVIFIN_database.sql','migrations/0002_collaboration_DRAFT.sql','migrations/009_reporting_dashboard.sql','migrations/010_group_review.sql']+[str(x.relative_to(root)) for x in sorted((root/'migrations').glob('0[12][0-9]_*.sql')) if 16<=int(x.name[:3])<=25]
    inventory=Inventory()
    for f in migrations: inventory.feed(root/f)
    report=inventory.report()
    assert not report['errors'] and report['tables']==150 and report['foreign_keys']==727
    assert len(parts(sql))==21
    print('PASS cloud4 offline: exact MAD decimals, invalid input, duplicate keys, target/consent/TLS gates, SQL contract markers; no PostgreSQL execution.')


def postgres():
    import psycopg
    from psycopg import sql
    from psycopg.types.json import Jsonb
    assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1'
    assert os.environ.get('PGHOST')=='127.0.0.1' and os.environ.get('PGDATABASE')=='diavifin_test_normalized_cloud4'
    db=os.environ['PGDATABASE'];port=int(os.environ['PGPORT']);password=secrets.token_hex(24)
    admin=dict(host='127.0.0.1',port=port,dbname=db,user=os.environ['PGUSER'],password=os.environ['PGPASSWORD'])
    def one(conn,q,params=()):return conn.execute(q,params).fetchone()[0]
    roles={'author':['analyst','reviewer'],'reviewer':['reviewer'],'director':['director'],'outsider':['analyst']}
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
    p=submit();eid=run('author','submit',p)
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
    assert run('reviewer','decide',decision('req1'))==eid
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
    print('PASS cloud4 actual PostgreSQL: atomic submission, authorization, stale review, exact balance, idempotency, concurrent submission/review/closure, posted immutability, period overlap and audit; synthetic only.')


if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()
