"""RC05.1 synthetic integration and regression; no external DB."""
import json,sys,tempfile,os
from pathlib import Path
from unittest.mock import patch
from sqlalchemy import create_engine
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import normalized_project_chain as chain, normalized_commercial_proposals as p
from backend import normalized_cost_price as cost, normalized_project_forecast as forecast
from backend import normalized_inventory_margin as inventory
from test_normalized_inventory_margin_rc033 import setup, OPTS


def main():
    n=0
    def ck(ok):
        nonlocal n
        assert ok
        n+=1
    e=create_engine('sqlite://')
    with e.begin() as c:
        setup(c)
        c.exec_driver_sql("INSERT INTO operations.contract VALUES(7,1,2,1,'M-MAI','purchase','2026-05-01',NULL,'250.00','MAD','validated',NULL,1,107)")
        def args(login='alice', company=1, project=1, periods=(1,2)):
            return (c,company,login,1,periods,project)
        def prep(**kw):return chain.prepare(*args(**kw),include_inventory=True,**OPTS)
        src=prep()
        fs=src['forecast_source']; ins=src['inventory_source']
        specs={i:dict(commitment_confirmed=i in (1,7),amount_basis='HT' if i in (1,7) else 'unknown',remaining_cost=v,reason='Hypothese fictive') for i,v in [(1,'420.00'),(2,'50.00'),(4,'200.00'),(7,'250.00')]}
        other={cat:dict(to_engage='0.00',other_remaining='0.00',reason='Hypothese fictive') for cat in cost.CATEGORIES}
        other['vrd']['to_engage']='100.00';other['indirect']['other_remaining']='30.01'
        fa=dict(source_sha256=fs['sha256'],revision=1,reference='Prevision fictive',completion_date='2026-12-31',coverage_confirmed=True,contract_estimates=specs,other_estimates=other,budget_total='2200.00',project_revenue_ht=None,unit_revenue_ht={'1':'1200.00','2':'1800.00'})
        ir=dict(source_sha256=ins['sha256'],reference='Stock fictif',coverage_confirmed=True,unit_reviews={'1':dict(state='sold',opening_cost='0.00',nrv=None,evidence_reference='Acte fictif',recognized_on='2026-03-10',sale_id=1),'2':dict(state='wip',opening_cost='0.00',nrv='700.00',evidence_reference='VNR fictive',recognized_on=None,sale_id=None)})
        def calc(fa=fa,ir=ir,sha=src['sha256'],**kw):
            return chain.report(*args(**kw),include_inventory=True,expected_source_sha256=sha,forecast_assumptions=fa,inventory_review=ir,**OPTS)
        tables=('accounting.journal_entry','accounting.journal_line','operations.invoice','operations.invoice_line','sector.property_sale','sector.property_unit','planning.budget_line','cloud4.commercial_draft_link','cloud4.commercial_workflow_event','operations.contract','sector.project_progress')
        def snap():return tuple(tuple(tuple(z) for z in c.exec_driver_sql('SELECT * FROM '+t+' ORDER BY id')) for t in tables)
        raw=c.connection.driver_connection;baseline=snap();changes=raw.total_changes
        out=calc();ck(snap()==baseline and raw.total_changes==changes)
        ck(out==calc(login='reviewer'));ck(out==calc(periods=(2,1)));ck(src==prep(login='reviewer'));ck(src==prep(periods=(2,1)))
        ck(out['sha256']==p.digest({k:v for k,v in out.items() if k!='sha256'}));ck(src['sha256']==p.digest({k:v for k,v in src.items() if k!='sha256'}))
        ck(out['forecast']==forecast.calculate(*args(),assumptions=fa,**OPTS));ck(out['inventory']==inventory.calculate(*args(),review=ir,**OPTS))
        ck(out['selected_cost']=='1196.66');ck(out['forecast']['metrics']['cost_at_completion']=='2246.67');ck(out['forecast']['metrics']['forecast_margin']=='753.33')
        ck(out['inventory']['metrics']['inventory_net']=='700.00');ck(out['inventory']['metrics']['cost_of_sold']=='478.66');ck(out['inventory']['metrics']['project_margin'] is None)
        ck(out['commercial_at_cutoff']==dict(net_invoiced_ht='80.00',payment_allocated_ttc='96.00',open_invoice_ttc='0.00'))
        ck([m['actual_recorded'] for m in out['monthly_ledger']]==['112.00','50.00']);ck(out['measures_are_non_additive'] and out['contract_progress_not_summed'])
        ck(not any(out[k] for k in ('production_authorized','postgresql_runtime_verified','actual_completeness_confirmed','certified_inventory_valuation','realized_margin_certified')))
        bare=calc(fa=None,ir=None);ck(bare['forecast'] is None and bare['inventory'] is None and bare['review_status']==dict(forecast='review_required',inventory='review_required'))
        ck(calc(fa=None)['inventory']==out['inventory']);ck(calc(ir=None)['forecast']==out['forecast'])
        def reject(fn):
            b=snap();n0=raw.total_changes
            try:fn()
            except ValueError:ck(snap()==b and raw.total_changes==n0)
            else:raise AssertionError('Invalid request accepted')
        for login in ('unknown','inactive','other'):reject(lambda login=login:calc(login=login))
        for kw in (dict(company=2),dict(project=99),dict(project=True),dict(periods=(1,3)),dict(periods=(1,1)),dict(periods=())):reject(lambda kw=kw:calc(**kw))
        reject(lambda:calc(sha='0'*64));reject(lambda:calc(fa=fa|{'source_sha256':'0'*64}));reject(lambda:calc(ir=ir|{'source_sha256':'0'*64}))
        reject(lambda:chain.prepare(*args(),include_inventory=1,**OPTS))
        only=chain.prepare(*args(project=2),include_inventory=False,**(OPTS|{'property_bases':{}}))
        non=chain.report(*args(project=2),expected_source_sha256=only['sha256'],**(OPTS|{'property_bases':{}}));ck(non['inventory'] is None and non['review_status']['inventory']=='not_requested')
        reject(lambda:chain.report(*args(project=2),expected_source_sha256=only['sha256'],inventory_review=ir,**(OPTS|{'property_bases':{}})))
        for sql in ("UPDATE planning.budget_line SET amount='76.00' WHERE id=1", "UPDATE sector.property_sale SET row_version=2 WHERE id=1", "UPDATE sector.project_progress SET row_version=2 WHERE id=1", "UPDATE operations.contract SET amount='600.00' WHERE id=1", "UPDATE sector.property_unit SET surface_m2='61' WHERE id=1"):
            with c.begin_nested() as sp:
                c.exec_driver_sql(sql);reject(calc);ck(prep()['sha256']!=src['sha256']);sp.rollback()
        # Deliberately inconsistent cross-engine result must not be published.
        original=chain.forecast.prepare
        def bad(*a,**k):return original(*a,**k)|{'cost_report_sha256':'0'*64}
        with patch.object(chain.forecast,'prepare',bad):reject(prep)
        original=chain.inventory.calculate
        def bad_result(*a,**k):return original(*a,**k)|{'source_sha256':'0'*64}
        with patch.object(chain.inventory,'calculate',bad_result):reject(calc)
        # Simulate a different evidence hash on the final re-read.
        original=chain.prepare;count=0
        def drift(*a,**k):
            nonlocal count
            count+=1; r=original(*a,**k)
            return r|{'sha256':'0'*64} if count==2 else r
        with patch.object(chain,'prepare',drift):reject(calc)
        from tools.v5_project_chain_view import render
        def view(**kw):return render(*args(),include_inventory=True,expected_source_sha256=src['sha256'],forecast_assumptions=fa,inventory_review=ir,**OPTS,**kw)
        page=view();ck(all(x in page for x in ('1196.66','2246.67','753.33','700.00','478.66',out['sha256'])))
        ck('<script' not in page and 'default-src' in page and 'non additionnables' in page)
        if os.getenv('DIAVIFIN_RC051_FIXTURE_HTML'):Path(os.environ['DIAVIFIN_RC051_FIXTURE_HTML']).write_text(page,encoding='utf-8')
        # Escaping of report data, not an imported or user-written HTML document.
        with c.begin_nested() as sp:
            c.exec_driver_sql("UPDATE sector.project_progress SET label='<script>alert(1)</script>' WHERE id=1")
            s2=prep();page2=render(*args(),include_inventory=True,expected_source_sha256=s2['sha256'],**OPTS)
            ck('<script>' not in page2 and '&lt;script&gt;' in page2);sp.rollback()
        ck(snap()==baseline and calc()==out)
    e.dispose()
    with tempfile.TemporaryDirectory() as tmp:
        e=create_engine('sqlite:///'+str(Path(tmp)/'outside.db'))
        with e.begin() as c:
            try:chain.prepare(c,1,'alice',1,[1],1,{})
            except ValueError:ck(True)
            else:raise AssertionError('Persistent DB accepted')
        e.dispose()
    print(json.dumps(dict(status='PASS',checks=n,example=out,production_authorized=False,postgresql_runtime_verified=False),ensure_ascii=False))
if __name__=='__main__':main()
