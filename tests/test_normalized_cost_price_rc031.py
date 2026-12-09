"""Synthetic ledger and property register acceptance; no external DB."""
import json,sys,tempfile,os
from pathlib import Path
from decimal import Decimal
from sqlalchemy import create_engine
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import normalized_cost_price as m, normalized_commercial_proposals as p
from test_normalized_project_cost_rc03 import setup as base


def setup(c):
    base(c)
    for aid,code in [(12,'2311'),(13,'3131'),(14,'6141'),(15,'6311')]:
        c.exec_driver_sql("INSERT INTO accounting.account(id,company_id,row_version,validation_status,deleted_at,source_document_id,code,active,account_class) VALUES(?,1,1,'validated',NULL,NULL,?,1,?)",(aid,code,code[0]))
    # Copy synthetic schema shape from approved posting. Explicit independent entries.
    def add(eid,journal,doc,lines,period=1,date='2026-03-20'):
        c.exec_driver_sql("INSERT INTO accounting.journal_entry(id,company_id,journal_id,period_id,entry_number,accounting_date,piece_date,piece_reference,label,posting_state,source_type,source_document_id,validation_status,created_by,updated_by,row_version,deleted_at) VALUES(?,?,?,?,?,?,?,?,'Fixture','posted','manual',?,'validated',10,12,1,NULL)",(eid,1,journal,period,'FIX-'+str(eid),date,date,'DOC-'+str(eid),doc))
        for n,(lid,aid,db,cr,proj) in enumerate(lines,1):
            c.exec_driver_sql("INSERT INTO accounting.journal_line(id,company_id,entry_id,line_number,account_id,label,debit,credit,project_id,cost_center_id,source_type,source_document_id,validation_status,created_by,updated_by,row_version,deleted_at) VALUES(?,1,?,?,?,'Fixture',?,?,?,?, 'manual',?,'validated',10,12,1,NULL)",(lid,eid,n,aid,db,cr,proj,1,doc))
    # Land bought directly (no class 6); an overhead pool; a stock transfer;
    # a capital-related charge (must be reviewed rather than counted twice).
    add(101,2,501,[(101,12,'1000.00','0.00',1),(102,2,'0.00','1000.00',None)])
    add(102,2,502,[(103,14,'100.01','0.00',None),(104,2,'0.00','100.01',None)])
    add(103,5,503,[(105,13,'500.00','0.00',1),(106,12,'0.00','500.00',1)])
    add(104,5,504,[(107,5,'20.00','0.00',1),(108,13,'0.00','20.00',1)])
    add(105,5,505,[(109,15,'12.00','0.00',1),(110,9,'0.00','12.00',None)])
    add(106,2,506,[(111,14,'0.00','0.01',None),(112,2,'0.01','0.00',None)])
    c.exec_driver_sql("INSERT INTO core.period(id,company_id,fiscal_year_id,start_date,end_date,closed,period_type) VALUES(2,1,1,'2026-04-01','2026-04-30',0,'month'),(3,1,1,'2026-06-01','2026-06-30',0,'month')")
    add(107,2,507,[(113,5,'50.00','0.00',1),(114,2,'0.00','50.00',None)],2,'2026-04-10')
    c.exec_driver_sql('CREATE TABLE sector.property_program(id INTEGER PRIMARY KEY,company_id INTEGER,project_id INTEGER,planned_units INTEGER,validation_status TEXT,deleted_at TEXT,row_version INTEGER)')
    c.exec_driver_sql('CREATE TABLE sector.property_unit(id INTEGER PRIMARY KEY,company_id INTEGER,program_id INTEGER,unit_code TEXT,surface_m2 TEXT,state TEXT,validation_status TEXT,deleted_at TEXT,row_version INTEGER)')
    c.exec_driver_sql("INSERT INTO sector.property_program VALUES(1,1,1,2,'validated',NULL,1),(2,2,1,99,'validated',NULL,1)")
    c.exec_driver_sql("INSERT INTO sector.property_unit VALUES(1,1,1,'A-01','60','sold','validated',NULL,1),(2,1,1,'A-02','90','available','validated',NULL,1),(3,1,1,'CANCEL','999','cancelled','validated',NULL,1),(4,2,2,'OTHER','999','sold','validated',NULL,1)")


def main():
    e=create_engine('sqlite://');n=0
    def ck(ok):
        nonlocal n
        assert ok;n+=1
    with e.begin() as c:
        setup(c)
        opts=dict(account_rules={5:'construction',14:'indirect',15:'exclude'},acquisitions={101:dict(category='terrain',reason='Acquisition directe fictive',counterpart_accounts=[2])},allocations={103:{1:'2',2:'1'},111:{1:'2',2:'1'}},property_bases={1:'m2'},unit_plans={2:dict(basis='unit',units=[dict(key='B',label='Produit B',weight='1'),dict(key='A',label='Produit A',weight='1')])})
        def calc(login='alice',company=1,periods=(1,2),**changes):return m.calculate(c,company,login,1,periods,**(opts|changes))
        tables=('accounting.journal_entry','accounting.journal_line','planning.budget_line','sector.property_program','sector.property_unit')
        def snap():return tuple(tuple(tuple(z) for z in c.exec_driver_sql('SELECT * FROM '+t+' ORDER BY id')) for t in tables)
        baseline=snap();rep=calc();ck(rep==calc('reviewer') and rep==calc(periods=(2,1)) and baseline==snap())
        ck(rep['totals']==dict(selected='1230.00',distributed='1230.00',unassigned=None));pr1,pr2=rep['projects']
        ck(pr1['total_selected_cost']=='1196.66' and pr2['total_selected_cost']=='33.34')
        ck(pr1['categories']=={'construction':'130.00','indirect':'66.66','terrain':'1000.00'})
        ck(pr2['categories']=={'indirect':'33.34'})
        ck(pr1['unit_result']['denominator']=='150' and pr1['unit_result']['cost_per_basis']=='7.98')
        ck([x['allocated_cost'] for x in pr1['unit_result']['units']]==['478.66','718.00'])
        ck([x['allocated_cost'] for x in pr2['unit_result']['units']]==['16.67','16.67'])
        ck([x['line_id'] for x in rep['excluded']['expense_with_capital_or_stock_review']]==[107]);ck({x['line_id'] for x in rep['excluded']['capital_or_stock_not_selected']}=={105,106,108})
        ck(rep['excluded']['explicitly_excluded'][0]['amount']=='12.00')
        ck(rep['sha256']==p.digest({k:v for k,v in rep.items() if k!='sha256'}));ck(not rep['cost_scope_complete'] and not rep['certified_inventory_valuation'] and not rep['production_authorized'])
        ck(m._split(Decimal('0.01'),{1:'1',2:'1',3:'1'})=={1:Decimal('.01'),2:Decimal(0),3:Decimal(0)})
        ck(m._split(Decimal('-0.01'),{1:'1',2:'1'})=={1:Decimal('-.01'),2:Decimal(0)})
        no=calc(allocations={});ck(no['totals']['unassigned']=='100.00' and no['totals']['distributed']=='1130.00' and no['projects'][1]['total_selected_cost'] is None)
        ck(no['projects'][1]['unit_result']['cost_per_basis'] is None)
        no=calc(acquisitions={});ck(no['totals']['selected']=='230.00' and any(x['line_id']==101 for x in no['excluded']['capital_or_stock_not_selected']))
        no=calc(account_rules={14:'indirect',15:'exclude'});ck(no['totals']['selected']=='1100.00' and len(no['excluded']['unclassified_expense'])==2)
        one=calc(periods=(1,));ck(one['totals']['selected']=='1180.00')
        def reject(fn=calc,sql=None):
            before=snap()
            with c.begin_nested() as sp:
                if sql:c.exec_driver_sql(sql)
                pre=snap()
                try:fn()
                except ValueError:ck(pre==snap())
                else:raise AssertionError(('accepted invalid operation',sql))
                sp.rollback()
            assert snap()==before
        for login in ('unknown','inactive','other'):reject(lambda login=login:calc(login))
        for kw in [dict(company=2),dict(periods=()),dict(periods=(1,1)),dict(periods=(1,3)),dict(periods=(True,)),dict(periods=(99,)),dict(account_rules={99:'terrain'}),dict(account_rules={12:'terrain'}),dict(account_rules={5:'invalid'}),dict(allocations={101:{2:1}}),dict(allocations={103:{99:1}}),dict(allocations={103:{1:0}}),dict(allocations={103:{1:'0.0000001'}}),dict(allocations={103:{1:1.2}}),dict(allocations={103:{}}),dict(allocations={999:{1:1}}),dict(acquisitions={105:opts['acquisitions'][101]}),dict(acquisitions={106:opts['acquisitions'][101]}),dict(acquisitions={101:dict(category='terrain',reason='x',counterpart_accounts=[5])}),dict(acquisitions={101:dict(category='terrain',reason='',counterpart_accounts=[2])}),dict(property_bases={2:'m2'}),dict(property_bases={1:'bad'}),dict(unit_plans={2:dict(basis='unit',units=[dict(key='a',label='A',weight='2')])}),dict(unit_plans={2:dict(basis='m2',units=[dict(key='a',label='A',weight='1'),dict(key='a',label='B',weight='1')])})]:reject(lambda kw=kw:calc(**kw))
        for sql in ["UPDATE accounting.journal_entry SET source_document_id=NULL WHERE id=101","UPDATE accounting.journal_entry SET source_document_id=501 WHERE id=102","UPDATE accounting.journal_entry SET journal_id=5 WHERE id=101","UPDATE accounting.journal_line SET account_id=5 WHERE id=102","UPDATE accounting.journal_line SET debit='999.99' WHERE id=101","UPDATE accounting.journal_line SET project_id=99 WHERE id=103","UPDATE sector.property_unit SET surface_m2=NULL WHERE id=1","UPDATE sector.property_unit SET surface_m2='0' WHERE id=1","UPDATE sector.property_program SET validation_status='draft' WHERE id=1","UPDATE sector.property_unit SET state='unknown' WHERE id=1"]:reject(sql=sql)
        with c.begin_nested() as sp:
            c.exec_driver_sql('UPDATE sector.property_program SET planned_units=3 WHERE id=1');x=calc();ck(any(y['kind']=='planned_count_mismatch_or_missing' for y in x['projects'][0]['unit_result']['issues']));ck(x['source_sha256']!=rep['source_sha256']);sp.rollback()
        ck(m.property_unit_plan(c,1,'alice',1,'unit')['units'][0]['weight']=='1')
        ck(calc(property_bases={1:'unit'})['projects'][0]['unit_result']['cost_per_basis']=='598.33')
        ck(calc()==rep and snap()==baseline)
        from tools.v5_cost_price_view import render
        page=render(c,1,'alice',1,[1,2],**opts)
        ck('1196.66' in page and '478.66' in page and '718.00' in page and 'A-01' in page and rep['sha256'] in page and '<script' not in page and 'default-src' in page)
        with c.begin_nested() as sp:
            c.exec_driver_sql("UPDATE sector.property_unit SET unit_code='<script>alert(1)</script>' WHERE id=1")
            safe=render(c,1,'alice',1,[1,2],**opts);ck('<script>' not in safe and '&lt;script&gt;' in safe);sp.rollback()
        ck(snap()==baseline)
        if os.getenv('DIAVIFIN_RC031_FIXTURE_HTML'):Path(os.environ['DIAVIFIN_RC031_FIXTURE_HTML']).write_text(page,encoding='utf-8')
        reject(lambda:calc(acquisitions={18:opts['acquisitions'][101]}))
        reject(sql="UPDATE accounting.journal_entry SET source_document_id=501 WHERE id=107")
        # Static schema check against cumulative reference, no database claim.
        from tools.v5_rc02_audit import inventory
        cols={(t,k) for t,k,*_ in inventory()['columns']}
        ck(all((t,k) in cols for t,ks in {'sector.property_program':['project_id','planned_units','row_version'],'sector.property_unit':['program_id','surface_m2','state','unit_code'],'accounting.journal_entry':['source_document_id','posting_state','period_id'],'accounting.journal_line':['account_id','debit','credit','project_id','cost_center_id']}.items() for k in ks))
    e.dispose()
    with tempfile.TemporaryDirectory() as tmp:
        e=create_engine('sqlite:///'+str(Path(tmp)/'outside.db'))
        with e.begin() as c:
            try:m.calculate(c,1,'alice',1,[1],{})
            except ValueError:ck(True)
            else:raise AssertionError('Persistent DB accepted')
        e.dispose()
    print(json.dumps(dict(status='PASS',checks=n,example=rep,production_authorized=False,postgresql_runtime_verified=False),ensure_ascii=False))
if __name__=='__main__':main()
