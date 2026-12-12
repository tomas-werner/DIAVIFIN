"""RC26 integration: real pilot API + relational target adapter in SQLite.
Use --postgres with PG* variables to exercise the actual migration on a disposable DB.
SQLite target is only an application/transaction test, not a PostgreSQL DDL/RLS test.
"""
import os,sys,tempfile,copy,uuid
from pathlib import Path
from decimal import Decimal
from sqlalchemy import create_engine,text
from sqlalchemy.engine import URL
from sqlalchemy.pool import StaticPool
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import ledger_bridge as bridge
from tests.test_business_integration_rc7 import setup,H,grant
from backend.ledger_bridge import approved_plan,source,publish,read_snapshot,state_digest
from fastapi import HTTPException


def sqlite_target():
    engine=create_engine('sqlite://',poolclass=StaticPool,connect_args={'check_same_thread':False})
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



def postgres_reader_isolation(engine, wid, cid, sc, rev, digest, plan):
    """Authenticate distinct readers on the disposable PostgreSQL recipe only."""
    import secrets
    from psycopg import sql
    from sqlalchemy.exc import DBAPIError
    from sqlalchemy.pool import NullPool

    assert os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST') == '1'
    assert engine.url.database.startswith('diavifin_test_')
    other = 'RC26-RLS-' + uuid.uuid4().hex
    other_cid = seed(engine, other)
    assert other_cid != cid
    # Deliberately duplicate source identifiers across two distinct companies.
    with engine.begin() as conn:
        assert publish(conn, other, sc, rev, digest, plan)['status'] == 'published'
    roles = [('df_rc26_' + secrets.token_hex(8), secrets.token_urlsafe(32), w, c)
             for w, c in ((wid, cid), (other, other_cid), (None, None))]
    with engine.begin() as conn:
        with conn.connection.driver_connection.cursor() as cur:
            for role, password, w, c in roles:
                cur.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(role), sql.Literal(password)))
                cur.execute(sql.SQL('GRANT diavifin_ledger_projection_reader TO {}').format(sql.Identifier(role)))
                if w is not None:
                    cur.execute('INSERT INTO ledger_projection.reader_scope(role_name,workspace_id,company_id) VALUES (%s,%s,%s)', (role, w, c))
    try:
        for role, password, w, c in roles:
            reader = create_engine(engine.url.set(username=role, password=password),
                                   poolclass=NullPool, hide_parameters=True)
            try:
                denied_w, denied_c = (other, other_cid) if w == wid else (wid, cid)
                with reader.begin() as conn:
                    assert tuple(conn.execute(text('SELECT session_user,current_user')).one()) == (role, role)
                    def verify_visible():
                        expected = set() if w is None else {(w, c)}
                        for table in ('reader_scope', 'snapshot', 'entry', 'line', 'seal'):
                            rows = conn.execute(text('SELECT DISTINCT workspace_id,company_id FROM ledger_projection.' + table)).all()
                            assert {tuple(row) for row in rows} == expected, table
                    verify_visible()
                    if w is not None:
                        assert bridge.check_reader(conn, w) == c
                        out = read_snapshot(conn, w, rev, digest, c, 0, 100, plan=plan)
                        assert out['reconciliation']['line_rows_verified'] == plan['line_count']
                        assert len(out['items']) == plan['line_count'] and not out['official_posting']
                    try:
                        bridge.check_reader(conn, denied_w)
                    except ValueError:
                        pass
                    else:
                        raise AssertionError('Unauthorized workspace accepted')
                    try:
                        read_snapshot(conn, denied_w, rev, digest, denied_c, 0, 100, plan=plan)
                    except HTTPException as exc:
                        assert exc.status_code == 409
                    else:
                        raise AssertionError('Cross-company snapshot exposed')
                    conn.execute(text("SELECT set_config('app.company_id',:c,true)"), {'c': str(denied_c)})
                    conn.execute(text('SET LOCAL ROLE diavifin_ledger_projection_reader'))
                    assert conn.execute(text('SELECT session_user')).scalar_one() == role
                    verify_visible()
                for stmt in ('SELECT * FROM ledger_projection.binding',
                             'UPDATE ledger_projection.reader_scope SET workspace_id=workspace_id',
                             'UPDATE ledger_projection.snapshot SET revision=revision'):
                    try:
                        with reader.begin() as conn:
                            conn.execute(text(stmt))
                    except DBAPIError as exc:
                        assert getattr(exc.orig, 'sqlstate', None) == '42501'
                    else:
                        raise AssertionError('Unexpected reader privilege')
            finally:
                reader.dispose()
    finally:
        with engine.begin() as conn:
            with conn.connection.driver_connection.cursor() as cur:
                for role, _, w, c in roles:
                    if w is not None:
                        cur.execute('DELETE FROM ledger_projection.reader_scope WHERE role_name=%s AND workspace_id=%s AND company_id=%s', (role, w, c))
                    cur.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(role)))
    print('PASS RC26 real PostgreSQL: isolated readers, unmapped login, exact readback, SET ROLE/GUC isolation and read-only permissions.')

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
            data=read_snapshot(t,wid,rev,digest,target,0,2,plan=p);assert len(data['items'])==2 and data['snapshot']['line_count']==3 and data['official_posting'] is False
            assert data['reconciliation']=={'status':'verified','coverage':'historical_approved_journal_fields','entry_rows_verified':1,'line_rows_verified':3}
            assert data['source_of_truth']=='pilot_register' and not data['production_authorized']
            try:read_snapshot(t,wid,rev+1,digest,target,0,2,plan=p);raise AssertionError('Expected stale rejection')
            except HTTPException as exc:assert exc.status_code==409
        broken=copy.deepcopy(p);broken['lines'][0]['account_code']='9999'
        try:
            with engine.begin() as t:publish(t,wid,sc,rev+1,'b'*64,broken)
            raise AssertionError('Expected missing reference rejection')
        except ValueError:pass
        # Other integration recipes may retain their own synthetic workspaces.
        # Verify the exact set for this workspace, including absence of a failed revision.
        with engine.begin() as t:
            for table in ('snapshot', 'seal'):
                rows=t.execute(text(f'SELECT company_id, revision FROM ledger_projection.{table} WHERE workspace_id=:wid'),dict(wid=wid)).all()
                assert [tuple(row) for row in rows]==[(target,rev)], (table,rows)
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
                try:read_snapshot(t,wid,rev2,dg2,target,0,2,plan=p2);raise AssertionError('Unsealed snapshot exposed')
                except HTTPException as exc:assert exc.status_code==409
                try:publish(t,wid,sc,rev2,dg2,p2);raise AssertionError('Unsealed snapshot accepted as already published')
                except ValueError:pass
                t.execute(text('INSERT INTO ledger_projection.seal VALUES(:w,:c,:r)'),dict(w=wid,c=target,r=rev2))
        if not pg:
            # The manifest and global totals can stay correct despite corrupt content.
            # Each mutation is isolated and rolled back on the disposable SQLite adapter.
            mutations=[
                "UPDATE ledger_projection.entry SET label='ALTERED' WHERE revision=:r",
                "UPDATE ledger_projection.entry SET journal_code='OD' WHERE revision=:r AND journal_code='VT'",
                "UPDATE ledger_projection.line SET account_code='9999' WHERE revision=:r",
                "UPDATE ledger_projection.line SET source_line_id=source_line_id||'-wrong' WHERE revision=:r",
                "UPDATE ledger_projection.line SET label='ALTERED' WHERE revision=:r",
                "UPDATE ledger_projection.line SET credit=CASE WHEN account_code='7111' THEN 200 WHEN account_code='4455' THEN 1000.25 ELSE credit END WHERE revision=:r AND source_entry_id=:eid",
                "DELETE FROM ledger_projection.line WHERE revision=:r AND source_entry_id=:eid AND line_number=1",
                "UPDATE ledger_projection.snapshot SET line_count=line_count+1 WHERE revision=:r",
            ]
            for stmt in mutations:
                with engine.begin() as t:
                    tx=t.begin_nested()
                    try:
                        changed=t.execute(text(stmt),dict(r=rev2,eid=eid));assert changed.rowcount>0,stmt
                        try:read_snapshot(t,wid,rev2,dg2,target,0,2,plan=p2);raise AssertionError('Divergent content exposed')
                        except HTTPException as exc:assert exc.status_code==409
                        try:publish(t,wid,sc,rev2,dg2,p2);raise AssertionError('Divergent content accepted as published')
                        except ValueError:pass
                    finally:tx.rollback()
            # Actual pilot API with a mocked PostgreSQL transport to the same checked
            # SQLite target. SQL role checks and RLS remain real-PG recipe obligations.
            def local_target(w,r,d,plan,off,lim):
                with engine.begin() as t:return read_snapshot(t,w,r,d,target,off,lim,plan=plan)
            endpoint=url+'/ledger-projection'
            with patch.object(bridge,'read_target',side_effect=local_target) as reader:
                first=a.get(endpoint,params={'limit':2});first.raise_for_status()
                assert first.headers['cache-control']=='no-store' and first.json()['reconciliation']['line_rows_verified']==6
                pin={'expected_revision':rev2,'expected_sha256':dg2,'limit':2,'offset':2}
                second=a.get(endpoint,params=pin);second.raise_for_status();assert len(second.json()['items'])==2
                calls=reader.call_count
                for bad in ({'expected_revision':rev2},{'expected_sha256':dg2},{**pin,'expected_revision':rev2-1},{**pin,'expected_sha256':'0'*64}):
                    assert a.get(endpoint,params=bad).status_code in (409,422)
                assert o.get(endpoint).status_code==404 and reader.call_count==calls
                # Fail closed if source access is revoked or revision changes during read.
                with patch.object(bridge,'source',side_effect=[(sc,rev2,st2),(sc,rev2+1,st2)]):
                    assert a.get(endpoint).status_code==409
                with patch.object(bridge,'source',side_effect=[(sc,rev2,st2),HTTPException(403,'Revoked')]):
                    assert a.get(endpoint).status_code==403
                grant(a,adm,ids['editor']);calls=reader.call_count
                assert e.get(endpoint).status_code==403 and reader.call_count==calls
            print('PASS Cloud9: 8 corruptions refused; exact readback, duplicate publication check, pinned API pagination, access and revision recheck.')
        # API fail closed without configuration; authorized source required before reader.
        assert o.get(url+'/ledger-projection').status_code==404
        assert a.get(url+'/ledger-projection').status_code==503
        grant(a,adm,ids['editor']);assert e.get(url+'/ledger-projection').status_code==403
        if pg:
            postgres_reader_isolation(engine, wid, target, sc, rev2, dg2, p2)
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
