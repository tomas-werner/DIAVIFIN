"""RC03.3 read-only synthetic inventory workpaper acceptance."""
import copy,json,os,sys,tempfile
from pathlib import Path
from sqlalchemy import create_engine
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import normalized_inventory_margin as m, normalized_commercial_proposals as p
from test_normalized_cost_price_rc031 import setup as base

def setup(c):
    base(c)
    c.exec_driver_sql('CREATE TABLE sector.property_sale(id INTEGER PRIMARY KEY,company_id INTEGER,unit_id INTEGER,buyer_party_id INTEGER,contract_id INTEGER,invoice_id INTEGER,agreed_price TEXT,final_deed_on TEXT,state TEXT,source_document_id INTEGER,validation_status TEXT,deleted_at TEXT,row_version INTEGER)')
    c.exec_driver_sql("INSERT INTO sector.property_sale VALUES(1,1,1,1,6,4,'120.00','2026-03-10','completed',900,'validated',NULL,1),(2,2,4,1,NULL,NULL,'999999.00','2026-03-10','completed',901,'validated',NULL,1)")

OPTS=dict(account_rules={5:'construction',14:'indirect',15:'exclude'},acquisitions={101:dict(category='terrain',reason='Acquisition directe fictive',counterpart_accounts=[2])},allocations={103:{1:'2',2:'1'},111:{1:'2',2:'1'}},property_bases={1:'m2'})

def main():
    e=create_engine('sqlite://');n=0
    def ck(ok):
        nonlocal n
        assert ok;n+=1
    with e.begin() as c:
        setup(c)
        def prep(login='alice',company=1,periods=(1,2),project=1,**changes):return m.prepare(c,company,login,1,periods,project,**(OPTS|changes))
        src=prep();review=dict(source_sha256=src['sha256'],reference='Recette fictive; couts anterieurs declares nuls',coverage_confirmed=True,unit_reviews={'1':dict(state='sold',opening_cost='0.00',nrv=None,evidence_reference='Acte et livraison declares dans la recette',recognized_on='2026-03-10',sale_id=1),'2':dict(state='wip',opening_cost='0.00',nrv='700.00',evidence_reference='Situation technique et VNR fictives',recognized_on=None,sale_id=None)})
        def calc(req=review,login='alice',company=1,periods=(1,2),project=1,**changes):return m.calculate(c,company,login,1,periods,project,review=req,**(OPTS|changes))
        tables=('accounting.journal_entry','accounting.journal_line','operations.invoice','operations.invoice_line','sector.property_sale','sector.property_unit','planning.budget_line','cloud4.commercial_draft_link','cloud4.commercial_workflow_event')
        def snap():return tuple(tuple(tuple(z) for z in c.exec_driver_sql('SELECT * FROM '+t+' ORDER BY id')) for t in tables)
        baseline=snap();out=calc();met=out['metrics'];ck(calc(login='reviewer')==out and snap()==baseline)
        for k,v in dict(opening_cost='0.00',period_selected_cost='1196.66',gross_cost='1196.66',wip_gross='718.00',finished_gross='0.00',cost_of_sold='478.66',impairment='18.00',inventory_net='700.00',verified_unit_revenue_ht='100.00',unmatched_project_sales_ht='70.00',project_revenue_ht=None,project_margin=None,stock_31_net_movement='480.00').items():ck(met[k]==v)
        ck(out['units'][0]['margin']=='-378.66');ck(out['units'][0]['sale']['invoice_ids']==[4] and out['units'][0]['sale']['revenue_line_ids']==[7]);ck([x['line_id'] for x in out['unmatched_sales']]==[2,10]);ck(not out['certified_inventory_valuation'] and not out['realized_margin_certified'] and not out['production_authorized']);ck(out['sha256']==p.digest({k:v for k,v in out.items() if k!='sha256'}))
        def variant(fn):v=copy.deepcopy(review);fn(v);return v
        def reject(fn):
            before=snap()
            try:fn()
            except ValueError:ck(snap()==before)
            else:raise AssertionError('Invalid request accepted')
        for login in ('unknown','inactive','other'):reject(lambda login=login:calc(login=login))
        for kw in [dict(company=2),dict(project=2,property_bases={}),dict(periods=(1,3)),dict(periods=(1,1)),dict(account_rules={5:'terrain'})]:reject(lambda kw=kw:calc(**kw))
        for change in [lambda v:v.update(source_sha256='0'*64),lambda v:v.update(coverage_confirmed=1),lambda v:v.update(reference=''),lambda v:v['unit_reviews'].pop('2'),lambda v:v['unit_reviews'].update({'99':v['unit_reviews']['2']}),lambda v:v['unit_reviews']['1'].update(state='finished'),lambda v:v['unit_reviews']['1'].update(nrv='1.00'),lambda v:v['unit_reviews']['1'].update(sale_id=2),lambda v:v['unit_reviews']['1'].update(recognized_on='2026-03-09'),lambda v:v['unit_reviews']['1'].update(recognized_on='2026-05-01'),lambda v:v['unit_reviews']['2'].update(state='bad'),lambda v:v['unit_reviews']['2'].update(nrv='-1.00'),lambda v:v['unit_reviews']['2'].update(nrv='1.001'),lambda v:v['unit_reviews']['2'].update(nrv=1.5),lambda v:v['unit_reviews']['2'].update(opening_cost='-1'),lambda v:v['unit_reviews']['2'].update(evidence_reference=''),lambda v:v['unit_reviews']['2'].update(sale_id=1)]:reject(lambda change=change:calc(variant(change)))
        def alt(**changes):return calc(variant(lambda v:v['unit_reviews']['2'].update(**changes)))
        ck(alt(state='finished')['metrics']['finished_gross']=='718.00');ck(alt(nrv='900.00')['metrics']['inventory_net']=='718.00');ck(alt(nrv='0.00')['metrics']['impairment']=='718.00');ck(alt(nrv=None)['metrics']['inventory_net'] is None);ck(alt(opening_cost=None)['metrics']['gross_cost'] is None);ck(alt(opening_cost='10.00')['metrics']['gross_cost']=='1206.66');ck(alt(state='unknown',nrv=None)['metrics']['wip_gross'] is None)
        ck(calc(variant(lambda v:v.update(coverage_confirmed=False)))['metrics']['inventory_net'] is None)
        def changed(sql,strict=True):
            with c.begin_nested() as sp:
                c.exec_driver_sql(sql);reject(calc)
                if strict:
                    fresh=prep();reject(lambda:calc(variant(lambda v:v.update(source_sha256=fresh['sha256']))))
                sp.rollback()
        for sql in ["UPDATE sector.property_sale SET row_version=2 WHERE id=1","UPDATE sector.property_unit SET surface_m2='61' WHERE id=1"]:changed(sql,False)
        for sql in ["UPDATE sector.property_sale SET state='reserved' WHERE id=1","UPDATE sector.property_sale SET final_deed_on=NULL WHERE id=1","UPDATE sector.property_sale SET source_document_id=NULL WHERE id=1","UPDATE sector.property_sale SET invoice_id=1 WHERE id=1","UPDATE sector.property_sale SET buyer_party_id=2 WHERE id=1","UPDATE sector.property_sale SET contract_id=1 WHERE id=1","UPDATE sector.property_sale SET invoice_id=NULL WHERE id=1","UPDATE sector.property_sale SET validation_status='draft' WHERE id=1","UPDATE sector.property_sale SET final_deed_on='2026-02-28' WHERE id=1","UPDATE operations.invoice SET row_version=2 WHERE id=4","INSERT INTO sector.property_sale VALUES(3,1,2,1,6,4,'120','2026-03-10','completed',901,'validated',NULL,1)"]:changed(sql)
        ck(calc()==out and snap()==baseline)
        # A separate clean synthetic project: independently post one invoice and
        # one credit note using the existing approval workflow, then reconcile.
        from backend import normalized_commercial_drafts as d, normalized_commercial_workflow as w
        from test_normalized_commercial_proposals_rc023 import req
        with c.begin_nested() as sp:
            c.exec_driver_sql("INSERT INTO core.project SELECT 3,company_id,row_version,validation_status,deleted_at,source_document_id FROM core.project WHERE id=1")
            c.exec_driver_sql("INSERT INTO sector.property_program VALUES(3,1,3,1,'validated',NULL,1)")
            c.exec_driver_sql("INSERT INTO sector.property_unit VALUES(5,1,3,'B-01','50','sold','validated',NULL,1)")
            c.exec_driver_sql("INSERT INTO operations.contract VALUES(8,1,1,3,'V-003','sale','2026-03-01',NULL,'1200.00','MAD','validated',NULL,1,801)")
            c.exec_driver_sql("INSERT INTO operations.invoice VALUES(5,1,1,'validated',NULL,810,1,1,'sale','invoice','FV-5',NULL,'2026-03-15','MAD','1',3,1,8),(6,1,1,'validated',NULL,811,1,1,'sale','credit_note','AV-6',5,'2026-03-20','MAD','1',3,1,8)")
            c.exec_driver_sql("INSERT INTO operations.invoice_line VALUES(6,1,1,'validated',NULL,NULL,5,1,3,'Vente propre','1000.00','200.00','1200.00',3,1),(7,1,1,'validated',NULL,NULL,6,1,3,'Avoir propre','100.00','20.00','120.00',3,1)")
            for i in (5,6):
                q=req(source=i);x=d.create_draft(c,1,'alice',q,p.preview(c,1,q)['sha256']);w.transition(c,1,'alice',x['entry_id'],1,x['preview_sha256'],'submit','Test');w.transition(c,1,'reviewer',x['entry_id'],2,x['preview_sha256'],'approve','Test')
            c.exec_driver_sql("INSERT INTO sector.property_sale VALUES(5,1,5,1,8,5,'1200.00','2026-03-15','completed',900,'validated',NULL,1)")
            opts2=OPTS|dict(property_bases={3:'unit'},allocations={103:{3:'1'},111:{3:'1'}})
            s2=m.prepare(c,1,'alice',1,[1,2],3,**opts2)
            rev2=dict(source_sha256=s2['sha256'],reference='Recette isolee',coverage_confirmed=True,unit_reviews={'5':dict(state='sold',opening_cost='500.00',nrv=None,evidence_reference='Acte et livraison declares',recognized_on='2026-03-15',sale_id=5)})
            f2=m.calculate(c,1,'alice',1,[1,2],3,review=rev2,**opts2)
            ck(f2['metrics']['verified_unit_revenue_ht']=='900.00' and f2['metrics']['project_revenue_ht']=='900.00');ck(f2['metrics']['cost_of_sold']=='600.00' and f2['metrics']['project_margin']=='300.00');ck(f2['units'][0]['sale']['invoice_ids']==[5,6]);ck(f2['metrics']['inventory_net']=='0.00' and f2['metrics']['unmatched_project_sales_ht']=='0.00');ck(not f2['realized_margin_certified'])
            sp.rollback()
        ck(snap()==baseline)
        from tools.v5_inventory_margin_view import render
        page=render(c,1,'alice',1,[1,2],1,review=review,**OPTS);ck('700.00' in page and '478.66' in page and '-378.66' in page and out['sha256'] in page and '<script' not in page and 'default-src' in page)
        with c.begin_nested() as sp:
            c.exec_driver_sql("UPDATE sector.property_unit SET unit_code='<script>alert(1)</script>' WHERE id=1");fresh=prep();html=render(c,1,'alice',1,[1,2],1,review=variant(lambda v:v.update(source_sha256=fresh['sha256'])),**OPTS);ck('<script>' not in html and '&lt;script&gt;' in html);sp.rollback()
        from tools.v5_rc02_audit import inventory
        cols={(t,k) for t,k,*_ in inventory()['columns']};ck(all((t,k) in cols for t,ks in {'sector.property_sale':['unit_id','buyer_party_id','invoice_id','final_deed_on','state','source_document_id'],'sector.property_unit':['program_id','state'],'accounting.journal_line':['account_id','project_id','debit','credit'],'operations.invoice':['original_invoice_id','invoice_kind']}.items() for k in ks))
        ck(snap()==baseline)
        if os.getenv('DIAVIFIN_RC033_FIXTURE_HTML'):Path(os.environ['DIAVIFIN_RC033_FIXTURE_HTML']).write_text(page,encoding='utf-8')
    e.dispose()
    with tempfile.TemporaryDirectory() as tmp:
        with create_engine('sqlite:///'+str(Path(tmp)/'outside.db')).begin() as c:
            try:m.prepare(c,1,'alice',1,[1],1,{})
            except ValueError:ck(True)
            else:raise AssertionError('Persistent DB accepted')
    print(json.dumps(dict(status='PASS',checks=n,example=out,complete_example=f2,production_authorized=False,postgresql_runtime_verified=False),ensure_ascii=False))
if __name__=='__main__':main()
