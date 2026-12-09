"""Local independent readback and optional physical transaction test on a disposable fixture."""
import os,sys,tempfile,copy,json
from pathlib import Path
from decimal import Decimal
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine,text
from sqlalchemy.engine import URL
from tools.v5_rc061_migration import mapping
from tools.v5_rc064_reconcile import readback,matches
from tests.test_unified_projection_rc312 import setup,local_transaction_adapter
from backend import unified_projection as u


def physical_url(env):
    if (env.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or env.get('PGHOST')!='127.0.0.1' or env.get('PGDATABASE')!='diavifin_test_rc301_rc064_transaction' or env.get('PGUSER')!='diavifin_test' or not env.get('PGPASSWORD') or not 1024<=int(env.get('PGPORT','0'))<=65535):
        raise ValueError('Explicit isolated recipe target required')
    return URL.create('postgresql+psycopg',username=env['PGUSER'],password=env['PGPASSWORD'],host=env['PGHOST'],port=int(env['PGPORT']),database=env['PGDATABASE'])


def main():
    checks=[]
    def check(name,result):
        assert result,name
        checks.append(name)
    def reject(name,fn):
        try:fn()
        except (ValueError,ArithmeticError):checks.append(name)
        else:raise AssertionError(name)
    check('exact decimal',matches(Decimal('1200.00'),['decimal','1200.0000']))
    check('decimal drift rejected',not matches(Decimal('1200.0001'),['decimal','1200.0000']))
    check('float not exact',not matches(1200.0,['decimal','1200']))
    check('bool not int',not matches(True,['integer','1']))
    check('null not empty',not matches('', ['null']))
    check('leading zeros not dropped',not matches('123',['text','000123']))
    check('sqlite bool representation',matches(1,['boolean',True],sqlite=True))
    check('postgres bool strict',not matches(1,['boolean',True]))
    check('nested exact values',matches({'x':['001',False]},['object',{'x':['array',[['text','001'],['boolean',False]]]}]))
    reject('remote refused',lambda:physical_url({'DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','PGHOST':'neon.example'}))
    reject('wrong database refused',lambda:physical_url({'DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','PGHOST':'127.0.0.1','PGDATABASE':'production'}))
    pg='--postgres' in sys.argv; url=physical_url(os.environ) if pg else None
    schema=mapping()
    with tempfile.TemporaryDirectory() as td:
        a,e,o,wid,path,eid=setup(td,analytic=True);raw=a.get(path).json();state=raw['state'];rev=raw['revision'];original=copy.deepcopy(state)
        def inspect(engine):
            with engine.connect() as conn:
                proof=readback(conn,state,wid,rev,schema)
                check('business rows verified',proof['business_rows']>0)
                check('exact 1 entry 3 lines',proof['ledger_rows']==4 and Decimal(proof['debit'])==Decimal(proof['credit'])==Decimal('1200'))
                check('values and links verified',proof['values_checked']>0 and proof['references_checked']>0)
                check('no migration authorization',not proof['production_authorized'] and not proof['full_migration'])
            # Deliberately corrupt the RC06.2 projection, always rollback the injection.
            if not pg:
                for sql in ("UPDATE pilot_bridge.source_map SET source_status='bad' WHERE source_id='co'", "UPDATE operations.invoice_line SET gross_amount='999' WHERE id=(SELECT min(id) FROM operations.invoice_line)", "UPDATE operations.invoice_line SET invoice_id=999 WHERE id=(SELECT min(id) FROM operations.invoice_line)", "UPDATE ledger_projection.line SET debit=debit+1 WHERE debit>0", "UPDATE core.company SET legal_name='Other'"):
                    with engine.connect() as conn:
                        tx=conn.begin()
                        try:
                            conn.execute(text(sql));reject('corruption: '+sql.split(' SET ')[0]+' '+sql.split(' SET ')[1].split('=')[0],lambda:readback(conn,state,wid,rev,schema))
                        finally:tx.rollback()
                with engine.connect() as conn:check('injected changes rolled back',readback(conn,state,wid,rev,schema)==proof)
            print('RC064_READBACK='+json.dumps(proof,sort_keys=True))
        if pg:
            engine=create_engine(url,hide_parameters=True)
            original_verify=u.reconciliation.verify
            def verify(conn,*args,**kw):
                result=original_verify(conn,*args,**kw)
                readback(conn,state,wid,rev,schema)
                return result
            def forced(conn,*args,**kw):
                verify(conn,*args,**kw);raise ValueError('RC064 forced rollback')
            with patch.object(u.reconciliation,'verify',side_effect=forced):
                try:u.apply_synthetic(state,wid,rev,url)
                except ValueError as exc:check('force after exact readback',str(exc)=='RC064 forced rollback')
                else:raise AssertionError('Forced rollback did not occur')
            with engine.connect() as conn:
                check('company rolled back',conn.execute(text('SELECT count(*) FROM core.company')).scalar_one()==0)
                check('ledger rolled back',conn.execute(text('SELECT count(*) FROM ledger_projection.line')).scalar_one()==0)
                check('bridge DDL rolled back',conn.execute(text("SELECT to_regnamespace('pilot_bridge') IS NULL")).scalar_one())
            with patch.object(u.reconciliation,'verify',side_effect=verify):u.apply_synthetic(state,wid,rev,url)
            inspect(engine)
            reject('duplicate import rejected',lambda:u.apply_synthetic(state,wid,rev,url));engine.dispose()
        else:local_transaction_adapter(state,wid,rev,inspect)
        check('source immutable',state==original and state==a.get(path).json()['state'])
    print('RC064_CHECKS='+json.dumps(checks,ensure_ascii=False))
    print('PASS RC06.4 independent source-to-target readback; engine='+('postgresql' if pg else 'sqlite'))

if __name__=='__main__':main()
