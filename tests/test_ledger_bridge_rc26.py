"""RC26 integration: real pilot API + relational target adapter in SQLite.
Use --postgres with PG* variables to exercise the actual migration on a disposable DB.
SQLite target is only an application/transaction test, not a PostgreSQL DDL/RLS test.
"""
import os,sys,tempfile,copy,uuid
from pathlib import Path
from decimal import Decimal
from sqlalchemy import create_engine,text
from sqlalchemy.engine import URL
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_integration_rc7 import setup,H,grant
from backend.ledger_bridge import approved_plan,source,publish,read_snapshot,state_digest
from fastapi import HTTPException


def sqlite_target():
    engine=create_engine('sqlite://')
    with engine.begin() as conn:
        for schema in ['core','accounting','ledger_projection']: conn.exec_driver_sql(f"ATTACH DATABASE ':memory:' AS {schema}")
        ddl=[
            'core.company(id INTEGER PRIMARY KEY, code TEXT, legal_name TEXT, currency_code TEXT, active BOOLEAN)',
            'core.fiscal_year(id INTEGER PRIMARY KEY, company_id INTEGER, label TEXT, start_date TEXT, end_date TEXT)',
            'core.period(id INTEGER PRIMARY KEY, company_id INTEGER, fiscal_year_id INTEGER, start_date TEXT,end_date TEXT,period_type TEXT)',
            'accounting.account(id INTEGER PRIMARY KEY,company_id INTEGER,code TEXT,deleted_at TEXT)',
            'accounting.journal(id INTEGER PRIMARY KEY,company_id INTEGER,code TEXT,deleted_at TEXT)',
            'ledger_projection.binding(workspace_id TEXT PRIMARY KEY,source_company_id TEXT,company_id INTEGER UNIQUE)',
            'ledger_projection.snapshot(workspace_id TEXT,company_id INTEGER,revision INTEGER,source_sha256 TEXT,entry_count INTEGER,line_count INTEGER,total_debit NUMERIC,total_credit NUMERIC,created_at TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(workspace_id,revision))',
            'ledger_projection.seal(workspace_id TEXT,company_id INTEGER,revision INTEGER,PRIMARY KEY(workspace_id,revision))',
            'ledger_projection.entry(workspace_id TEXT,company_id INTEGER,revision INTEGER,source_entry_id TEXT,journal_id INTEGER,period_id INTEGER,journal_code TEXT,fiscal_year_label TEXT,accounting_date TEXT,entry_number TEXT,piece_reference TEXT,label TEXT,reversal_of TEXT,PRIMARY KEY(workspace_id,revision,source_entry_id))',
            'ledger_projection.line(workspace_id TEXT,company_id INTEGER,revision INTEGER,source_entry_id TEXT,source_line_id TEXT,line_number INTEGER,account_id INTEGER,account_code TEXT,account_name TEXT,label TEXT,debit NUMERIC,credit NUMERIC,auxiliary_code TEXT,cheque_number TEXT,matching_code TEXT,PRIMARY KEY(workspace_id,revision,source_line_id))']
        for d in ddl:conn.exec_driver_sql('CREATE TABLE '+d)
    return engine


def seed(engine,wid):
    with engine.begin() as t:
        def scalar(sql,p={}):return t.execute(text(sql),p).scalar_one()
        if t.dialect.name=='postgresql':
            org=scalar('INSERT INTO core.organization(code,name) VALUES(:code,:name) RETURNING id',dict(code='RC26-'+uuid.uuid4().hex,name='Synthetic RC26'))
            cid=scalar("INSERT INTO core.company(organization_id,code,legal_name) VALUES(:o,'DEMO','Synthetic') RETURNING id",dict(o=org))
            fy=scalar("INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(:cid,'2026','2026-01-01','2026-12-31') RETURNING id",dict(cid=cid))
            scalar("INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(:cid,:fy,'2026','year','2026-01-01','2026-12-31') RETURNING id",dict(cid=cid,fy=fy))
            for ac,name,cl,nature in [('5141','Banque','5','asset'),('7111','Ventes','7','income'),('4455','TVA','4','liability')]:scalar('INSERT INTO accounting.account(company_id,code,name,account_class,nature) VALUES(:cid,:ac,:name,:cl,:nature) RETURNING id',locals())
            for jc,jt in [('VT','sale'),('OD','general')]:scalar('INSERT INTO accounting.journal(company_id,code,name,journal_type) VALUES(:cid,:jc,:jc,:jt) RETURNING id',locals())
        else:
            cid=1;t.exec_driver_sql("INSERT INTO core.company VALUES(1,'DEMO','Synthetic','MAD',1)");t.exec_driver_sql("INSERT INTO core.fiscal_year VALUES(1,1,'2026','2026-01-01','2026-12-31')");t.exec_driver_sql("INSERT INTO core.period VALUES(1,1,1,'2026-01-01','2026-12-31','year')");t.exec_driver_sql("INSERT INTO accounting.account VALUES(1,1,'5141',NULL),(2,1,'7111',NULL),(3,1,'4455',NULL)");t.exec_driver_sql("INSERT INTO accounting.journal VALUES(1,1,'VT',NULL),(2,1,'OD',NULL)")
        t.execute(text("INSERT INTO ledger_projection.binding(workspace_id,source_company_id,company_id) VALUES(:wid,'co',:cid)"),dict(wid=wid,cid=cid));return cid


def main():
    pg='--postgres' in sys.argv
    if pg:
        if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or not os.getenv('PGDATABASE','').startswith('diavifin_test_'):raise SystemExit('Disposable target required')
        engine=create_engine(URL.create('postgresql+psycopg',username=os.environ['PGUSER'],password=os.environ['PGPASSWORD'],host=os.environ['PGHOST'],port=int(os.environ['PGPORT']),database=os.environ['PGDATABASE']),hide_parameters=True)
    else:engine=sqlite_target()
    with tempfile.TemporaryDirectory() as td:
        db,ids,clients,wid,url,adm,_=setup(td);a,e,v,o=[clients[n] for n in ('admin','editor','viewer','outside')];base=url+'/accounting-ledger'
        def get():return a.get(base).json()
        def post(client,path,body):r=client.post(base+path,headers=H,json=body);r.raise_for_status();return r.json()
        post(a,'/references',dict(revision=get()['revision'],kind='starter'));d=get();accounts={x['code']:x['id'] for x in d['accounts']};journals={x['code']:x['id'] for x in d['journals']}
        def line(ac,de,cr):return dict(account_id=accounts[ac],label='Facture test',debit=de,credit=cr)
        body=dict(revision=d['revision'],year_id='fy',period_id='period',journal_id=journals['VT'],accounting_date='2026-03-01',piece_reference='F001',entry_number='VT001',label='Vente fictive',lines=[line('5141','1200.25','0'),line('7111','0','1000.25'),line('4455','0','200')])
        eid=post(e,'/entries',body)['id'];sc,rev,st=source(wid);assert approved_plan(st,sc)['entry_count']==0
        for who,action in [(e,'submit'),(a,'review'),(a,'approve')]:post(who,'/entries/'+eid+'/action',dict(revision=get()['revision'],action=action))
        sc,rev,st=source(wid);p=approved_plan(st,sc);digest=state_digest(st);assert p['entry_count']==1 and p['line_count']==3 and p['total_debit']==Decimal('1200.25')
        target=seed(engine,wid)
        with engine.begin() as t:assert publish(t,wid,sc,rev,digest,p,dry_run=True)['status']=='dry_run'
        with engine.begin() as t:assert publish(t,wid,sc,rev,digest,p)['status']=='published'
        with engine.begin() as t:
            assert publish(t,wid,sc,rev,digest,p)['status']=='already_published'
            data=read_snapshot(t,wid,rev,digest,target,0,2);assert len(data['items'])==2 and data['snapshot']['line_count']==3 and data['official_posting'] is False
            try:read_snapshot(t,wid,rev+1,digest,target,0,2);raise AssertionError('Expected stale rejection')
            except HTTPException as exc:assert exc.status_code==409
        broken=copy.deepcopy(p);broken['lines'][0]['account_code']='9999'
        try:
            with engine.begin() as t:publish(t,wid,sc,rev+1,'b'*64,broken)
            raise AssertionError('Expected missing reference rejection')
        except ValueError:pass
        with engine.begin() as t:assert t.execute(text('SELECT count(*) FROM ledger_projection.snapshot')).scalar_one()==1;assert t.execute(text('SELECT count(*) FROM ledger_projection.seal')).scalar_one()==1
        # New approved reversal; snapshot keeps original and inverse, never imports legacy or Sage.
        rb=dict(revision=get()['revision'],year_id='fy',period_id='period',journal_id=journals['OD'],accounting_date='2026-03-02',entry_number='OD001',piece_reference='R001',label='Correction fictive');rid=post(e,'/entries/'+eid+'/reverse',rb)['id']
        for who,action in [(e,'submit'),(a,'review'),(a,'approve')]:post(who,'/entries/'+rid+'/action',dict(revision=get()['revision'],action=action))
        sc,rev2,st2=source(wid);p2=approved_plan(st2,sc);dg2=state_digest(st2);assert p2['entry_count']==2 and p2['line_count']==6 and p2['total_credit']==Decimal('2400.50')
        with engine.begin() as t:assert publish(t,wid,sc,rev2,dg2,p2)['status']=='published'
        try:
            with engine.begin() as t:publish(t,wid,sc,rev,digest,p)
            raise AssertionError('Expected old revision rejection')
        except ValueError:pass
        if not pg:
            # SQLite adapter models the tables only, not the PostgreSQL triggers.
            # Deliberately corrupt a throwaway target to prove API and idempotence fail closed.
            with engine.begin() as t:
                t.execute(text('DELETE FROM ledger_projection.seal WHERE revision=:r'),dict(r=rev2))
                try:read_snapshot(t,wid,rev2,dg2,target,0,2);raise AssertionError('Unsealed snapshot exposed')
                except HTTPException as exc:assert exc.status_code==409
                try:publish(t,wid,sc,rev2,dg2,p2);raise AssertionError('Unsealed snapshot accepted as already published')
                except ValueError:pass
                t.execute(text('INSERT INTO ledger_projection.seal VALUES(:w,:c,:r)'),dict(w=wid,c=target,r=rev2))
        # API fail closed without configuration; authorized source required before reader.
        assert o.get(url+'/ledger-projection').status_code==404
        assert a.get(url+'/ledger-projection').status_code==503
        grant(a,adm,ids['editor']);assert e.get(url+'/ledger-projection').status_code==403
        if pg:
            # Actual deferred triggers reject incomplete snapshots and forbid post-commit append.
            from sqlalchemy.exc import DBAPIError
            try:
                with engine.begin() as t:t.execute(text("INSERT INTO ledger_projection.snapshot(workspace_id,company_id,revision,source_sha256,entry_count,line_count,total_debit,total_credit) VALUES(:w,:c,:r,:d,1,2,1,1)"),dict(w=wid,c=target,r=rev2+1,d='c'*64))
                raise AssertionError('Incomplete manifest committed')
            except DBAPIError:pass
            try:
                with engine.begin() as t:t.execute(text('UPDATE ledger_projection.snapshot SET line_count=line_count WHERE workspace_id=:w'),dict(w=wid))
                raise AssertionError('Immutable snapshot modified')
            except DBAPIError:pass
        print('PASS RC26: actual pilot API, approved-only projection, exact totals, reversal, idempotency, missing reference rollback, stale revisions, access restrictions; target '+engine.dialect.name)
if __name__=='__main__':main()
