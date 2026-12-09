"""RC03.2 synthetic forecast acceptance; no external DB or posting."""
import os,sys,json,copy,tempfile
from pathlib import Path
from decimal import Decimal
from sqlalchemy import create_engine
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import normalized_project_forecast as m, normalized_cost_price as cost, normalized_commercial_proposals as p
from test_normalized_cost_price_rc031 import setup


def main():
    n=0
    def ck(ok):
        nonlocal n
        assert ok;n+=1
    e=create_engine('sqlite://')
    with e.begin() as c:
        setup(c)
        c.exec_driver_sql("INSERT INTO operations.contract VALUES(7,1,2,1,'M-MAI','purchase','2026-05-01',NULL,'250.00','MAD','validated',NULL,1,107)")
        opts=dict(account_rules={5:'construction',14:'indirect',15:'exclude'},acquisitions={101:dict(category='terrain',reason='Acquisition directe fictive',counterpart_accounts=[2])},allocations={103:{1:'2',2:'1'},111:{1:'2',2:'1'}},property_bases={1:'m2'})
        def prep(login='alice',company=1,periods=(1,2),project=1,**changes):return m.prepare(c,company,login,1,periods,project,**(opts|changes))
        tables=('accounting.journal_entry','accounting.journal_line','planning.budget_line','operations.contract','operations.invoice','sector.property_program','sector.property_unit')
        def snap():return tuple(tuple(tuple(z) for z in c.exec_driver_sql('SELECT * FROM '+t+' ORDER BY id')) for t in tables)
        baseline=snap();src=prep();ck(src==prep('reviewer') and src==prep(periods=(2,1)) and baseline==snap())
        ck(src['actual']['total_selected_cost']=='1196.66');ck(src['class6_net_debit']=='162.00');ck(src['class7_net_credit'] is not None)
        ck([x['contract_id'] for x in src['contracts']]==[1,2,4,7]);ck(src['contracts'][0]['net_invoiced_ht']=='80.00');ck(src['contracts'][1]['net_invoiced_ht']=='0.00');ck(src['contracts'][-1]['future_start'] and src['contracts'][-1]['net_invoiced_ht'] is None)
        specs={1:dict(commitment_confirmed=True,amount_basis='HT',remaining_cost='420.00',reason='Estimation de charge restante verifiee dans la simulation'),2:dict(commitment_confirmed=False,amount_basis='unknown',remaining_cost='50.00',reason='Montant contractuel a regulariser'),4:dict(commitment_confirmed=False,amount_basis='unknown',remaining_cost='200.00',reason='Marche de perimetre futur sans preuve de signature'),7:dict(commitment_confirmed=True,amount_basis='HT',remaining_cost='250.00',reason='Marche debut futur dans la simulation')}
        other={cat:dict(to_engage='0.00',other_remaining='0.00',reason='Hypothese explicite pour la recette') for cat in cost.CATEGORIES}
        other['vrd']['to_engage']='100.00';other['indirect']['other_remaining']='30.01'
        req=dict(source_sha256=src['sha256'],revision=1,reference='Hypotheses fictives de fin de projet',completion_date='2026-12-31',coverage_confirmed=True,contract_estimates=specs,other_estimates=other,budget_total='2200.00',project_revenue_ht=None,unit_revenue_ht={'1':'1200.00','2':'1800.00'})
        def calc(req=req,login='alice',company=1,periods=(1,2),project=1,**changes):return m.calculate(c,company,login,1,periods,project,assumptions=req,**(opts|changes))
        result=calc();met=result['metrics'];ck(calc(login='reviewer')==result and snap()==baseline)
        ck(met['contract_remaining_cost']=='920.00');ck(met['confirmed_commitment_remaining_cost']=='670.00' and met['unconfirmed_contract_remaining_cost']=='250.00');ck(met['additional_to_engage']=='100.00' and met['other_remaining_cost']=='30.01');ck(met['remaining_cost']=='1050.01');ck(met['cost_at_completion']=='2246.67');ck(met['cost_variance']=='46.67' and met['cost_variance_pct']=='2.12');ck(met['remaining_to_invoice_ht'] is None and met['known_remaining_to_invoice_ht']=='420.00');ck(met['revenue_at_completion_ht']=='3000.00' and met['forecast_margin']=='753.33' and met['forecast_margin_pct']=='25.11');ck(met['realized_margin'] is None and not result['cost_scope_certified'] and not result['production_authorized']);ck(result['sha256']==p.digest({k:v for k,v in result.items() if k!='sha256'}));ck([x['eac'] for x in result['unit_estimates']]==['898.66','1348.01']);ck([x['margin'] for x in result['unit_estimates']]==['301.34','451.99']);ck(sum(Decimal(x['eac']) for x in result['unit_estimates'])==Decimal(met['cost_at_completion']))
        def variant(fn):
            v=copy.deepcopy(req);fn(v);return v
        def reject(fn):
            before=snap()
            try:fn()
            except ValueError:ck(snap()==before)
            else:raise AssertionError('Invalid request accepted')
        for login in ('unknown','inactive','other'):reject(lambda login=login:calc(login=login))
        for kw in [dict(company=2),dict(project=99),dict(project=True),dict(periods=(1,3)),dict(periods=(1,1)),dict(account_rules={5:'terrain'})]:reject(lambda kw=kw:calc(**kw))
        for change in [lambda v:v.update(source_sha256='0'*64),lambda v:v.update(revision=True),lambda v:v.update(reference=''),lambda v:v.update(completion_date='2026-04-29'),lambda v:v.update(completion_date='2026-04-30'),lambda v:v.update(coverage_confirmed=1),lambda v:v['contract_estimates'].pop(2),lambda v:v['contract_estimates'].update({999:specs[1]}),lambda v:v['contract_estimates'][1].update(amount_basis='invalid'),lambda v:v['contract_estimates'][1].update(commitment_confirmed=1),lambda v:v['contract_estimates'][1].update(remaining_cost='-1.00'),lambda v:v['contract_estimates'][1].update(remaining_cost='1.001'),lambda v:v['contract_estimates'][1].update(reason=''),lambda v:v['other_estimates'].pop('vrd'),lambda v:v['other_estimates']['vrd'].update(to_engage=1.5),lambda v:v['other_estimates']['vrd'].update(other_remaining='NaN'),lambda v:v.update(budget_total='-5.00'),lambda v:v.update(project_revenue_ht='3000.00'),lambda v:v['unit_revenue_ht'].pop('2'),lambda v:v['unit_revenue_ht'].update({'x':'1'}),lambda v:v['unit_revenue_ht'].update({'1':'-1'})]:reject(lambda change=change:calc(variant(change)))
        f=calc(variant(lambda v:v.update(coverage_confirmed=False)));ck(f['metrics']['cost_at_completion'] is None and f['metrics']['forecast_margin'] is None and f['metrics']['remaining_cost']=='1050.01')
        f=calc(variant(lambda v:v['contract_estimates'][2].update(remaining_cost=None)));ck(f['metrics']['remaining_cost'] is None and f['metrics']['cost_at_completion'] is None)
        f=calc(variant(lambda v:v['other_estimates']['vrd'].update(to_engage=None)));ck(f['metrics']['additional_to_engage'] is None and f['metrics']['cost_at_completion'] is None)
        f=calc(variant(lambda v:v['unit_revenue_ht'].update({'2':None})));ck(f['metrics']['revenue_at_completion_ht'] is None and f['metrics']['forecast_margin'] is None and f['unit_estimates'][0]['margin']=='301.34' and f['unit_estimates'][1]['margin'] is None)
        f=calc(variant(lambda v:v.update(budget_total='0.00')));ck(f['metrics']['cost_variance']=='2246.67' and f['metrics']['cost_variance_pct'] is None)
        f=calc(variant(lambda v:v['unit_revenue_ht'].update({'1':'0.00','2':'0.00'})));ck(f['metrics']['forecast_margin']=='-2246.67' and f['metrics']['forecast_margin_pct'] is None)
        f=calc(variant(lambda v:v['contract_estimates'][1].update(amount_basis='TTC')));ck(f['metrics']['known_remaining_to_invoice_ht'] is None and f['metrics']['cost_at_completion']==met['cost_at_completion'])
        for sql in ["UPDATE operations.contract SET row_version=2 WHERE id=7","UPDATE operations.contract SET amount='600.00' WHERE id=1","UPDATE sector.property_unit SET surface_m2='61' WHERE id=1","UPDATE planning.budget_line SET amount='76.00' WHERE id=1"]:
            with c.begin_nested() as sp:
                c.exec_driver_sql(sql);reject(calc);sp.rollback()
        with c.begin_nested() as sp:
            c.exec_driver_sql("UPDATE operations.contract SET amount='50.00' WHERE id=1")
            new=prep();f=calc(variant(lambda v:v.update(source_sha256=new['sha256'])));ck(f['contract_estimates'][0]['over_invoiced_ht']=='30.00' and f['contract_estimates'][0]['remaining_to_invoice_ht']=='0.00');sp.rollback()
        # Non-real-estate project without unit plan: explicit project revenue only.
        src2=prep(project=2,property_bases={});req2=variant(lambda v:v.update(source_sha256=src2['sha256'],contract_estimates={},project_revenue_ht='150.00',unit_revenue_ht=None))
        f=calc(req2,project=2,property_bases={});ck(f['metrics']['actual_selected_cost']=='33.34' and f['metrics']['cost_at_completion']=='163.35' and f['metrics']['forecast_margin']=='-13.35' and f['unit_estimates']==[])
        from tools.v5_project_forecast_view import render
        page=render(c,1,'alice',1,[1,2],1,assumptions=req,**opts);ck('2246.67' in page and '753.33' in page and result['sha256'] in page and '<script' not in page and 'default-src' in page)
        with c.begin_nested() as sp:
            c.exec_driver_sql("UPDATE sector.property_unit SET unit_code='<script>alert(1)</script>' WHERE id=1")
            new=prep();safe=render(c,1,'alice',1,[1,2],1,assumptions=variant(lambda v:v.update(source_sha256=new['sha256'])),**opts);ck('<script>' not in safe and '&lt;script&gt;' in safe);sp.rollback()
        ck(snap()==baseline and calc()==result)
        if os.getenv('DIAVIFIN_RC032_FIXTURE_HTML'):Path(os.environ['DIAVIFIN_RC032_FIXTURE_HTML']).write_text(page,encoding='utf-8')
        from tools.v5_rc02_audit import inventory
        cols={(t,k) for t,k,*_ in inventory()['columns']}
        ck(all((t,k) in cols for t,ks in {'operations.contract':['start_date','amount','project_id','source_document_id','currency_code'],'operations.invoice':['contract_id','invoice_date','invoice_kind'],'operations.invoice_line':['net_amount'],'planning.budget_line':['plan_type','project_id'],'sector.property_unit':['program_id','surface_m2','state']}.items() for k in ks))
    e.dispose()
    with tempfile.TemporaryDirectory() as tmp:
        e=create_engine('sqlite:///'+str(Path(tmp)/'outside.db'))
        with e.begin() as c:
            try:m.prepare(c,1,'alice',1,[1],1,{})
            except ValueError:ck(True)
            else:raise AssertionError('Persistent DB accepted')
        e.dispose()
    print(json.dumps(dict(status='PASS',checks=n,example=result,production_authorized=False,postgresql_runtime_verified=False),ensure_ascii=False))
if __name__=='__main__':main()
