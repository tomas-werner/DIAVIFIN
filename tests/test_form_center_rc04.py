"""RC04 local API acceptance: catalogue, permissions, navigation and a real pilot write."""
import sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend.server import app
from backend import collaboration as c, form_center as fc
from tests.test_business_integration_rc7 import setup,H,grant
from tests.test_records import row

def run():
    with tempfile.TemporaryDirectory() as td:
        db,ids,cl,wid,url,adm,state=setup(td)
        a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')]; anon=TestClient(app)
        page='/workspace/'+wid+'/form-center'; api=url+'/form-center'; checks=[]
        def check(name,val):
            assert val,name
            checks.append(name)
        for path in (page,api):
            check('anonymous '+path.rsplit('/',1)[-1],anon.get(path).status_code==401)
            check('outside '+path.rsplit('/',1)[-1],o.get(path).status_code==404)
        check('page authenticated',e.get(page).status_code==200)
        check('entry in collaboration page', '/form-center' in e.get('/collaboration').text)
        before=a.get(url).json();state=before['state'];state['rows']['core.project']=[row('proj',{'code':'P1','name':'Projet fictif','budget':'1000.0001','source_type':'manual'},'co')];a.put(url,headers=H,json={'revision':before['revision'],'state':state}).raise_for_status()
        rev=a.get(url).json()['revision'];d=e.get(api).json();s=d['summary'];forms={f['code']:f for f in d['forms']}
        check('115 standard forms',s['standard_forms']==115 and len(forms)==115)
        check('year counts',forms['accounting.statement_line']['activity']==[{
            'year':'fy','active':3,'archived':0,'last_revision':1,'draft':3,'submitted':0,'reviewed':0,'approved':0}])
        check('permanent counts',forms['core.project']['activity'][0]['year'] is None and forms['core.project']['activity'][0]['active']==1)
        check('no client activity switch',all('activity' not in f for f in e.get(url+'/remote-grid/schema?include_activity=true').json()['forms']))
        check('1645 reference fields',s['standard_reference_fields']==1645)
        check('8 missing definitions and 52 fields',s['normalized_metadata_missing_forms']==8 and s['normalized_metadata_missing_fields']==52)
        locked={'local.group','local.sector','local.collaborator','workflow.mission','workflow.work_log','reporting.dashboard_template','local.group_package','local.group_elimination'}
        check('eight historical forms retain no generic draft rights', {f['code'] for f in forms.values() if f['sql_metadata_missing']}==locked and all(not forms[k]['pilot_can_create'] and not forms[k]['pilot_can_edit'] for k in locked))
        check('6 pilot draft forms',s['grid_create_forms']==6 and s['grid_edit_forms']==6)
        check('42 specialized links',s['specialized_navigation_forms']==42)
        check('no production or normalized access',not d['production_authorized'] and not d['v5_normalized_runtime_connected'] and not d['physical_postgresql_verified'])
        check('no source data in catalogue','SECRET-' not in e.get(api).text and 'Projet fictif' not in e.get(api).text and 'state' not in d)
        check('read unchanged revision',d['workspace_revision']==rev==a.get(url).json()['revision'])
        check('reference projection matches',forms['core.project']['sql_form']=='core.project')
        check('correct project field rights',any(x['key']=='budget' and x['pilot_edit'] and x['sql_field']=='budget' for x in forms['core.project']['fields']))
        check('financial year selection',forms['accounting.balance_line']['requires_year'] and d['years']==[{'id':'fy','label':'2026'}])
        check('permanent project',not forms['core.project']['requires_year'])
        paths={r.path for r in app.routes if hasattr(r,'path')}
        check('all explicit destinations registered',all('/workspace/{workspace_id}/'+p in paths for p,_ in fc.WINDOWS.values()))
        check('FP&A routes retain pilot engine',forms['planning.scenario']['window']['path']=='fpa-review')
        check('related navigation coverage',s['related_navigation_forms']==91 and s['related_navigation_links']==111 and s['navigation_forms']==109)
        check('scenario related destinations',{x['path'] for x in forms['planning.scenario']['related_windows']}=={'budget-workbench','budget-builder','budget-approval','budget-dashboard'})
        check('line related destinations',{x['path'] for x in forms['planning.budget_line']['related_windows']}=={'budget-builder','budget-approval','budget-dashboard','budget-commitments'})
        expected_related={
            'core.fiscal_year':{'accounting-center'},
            'core.period':{'accounting-center'},
            'accounting.account':{'accounting-center','account-code-policy'},
            'accounting.journal':{'accounting-center'},
            'accounting.journal_entry':{'accounting-center'},
            'accounting.journal_line':{'accounting-center','management-center'},
            'accounting.balance_line':{'accounting-center'},
            'operations.party':{'party-account-links','auxiliary-ledger','commercial-center'},
            'core.project':{'management-center','cost-price','budget-workbench'},
            'core.cost_center':{'management-center'},
            'operations.contract':{'management-center','budget-commitments'},
            'sector.project_progress':{'management-center','budget-commitments'},
            'sector.property_program':{'cost-price'},
            'sector.property_unit':{'management-center','cost-price'},
            'operations.invoice':{'commercial-center','budget-commitments'},
            'operations.invoice_due':{'commercial-center'},
            'treasury.payment':{'commercial-center'},
            'treasury.cheque':{'commercial-center'},
            'treasury.bank_transaction':{'commercial-center'},
            'treasury.reconciliation':{'commercial-center'},
            'planning.cash_flow_plan':{'cash-forecast'},
        }
        expected_related['tax.obligation']={'fiscal-risk'}
        expected_related['tax.return_header']={'fiscal-risk'}
        expected_related['tax.tax_payment']={'tax-calendar','fiscal-risk'}
        expected_related['accounting.balance_snapshot']={'finance-center'}
        expected_related['accounting.statement_snapshot']={'finance-center','financial-diagnostic','financial-scoring'}
        expected_related['accounting.statement_line']={'finance-center'}
        expected_related['accounting.analysis_basis']={'finance-center'}
        expected_related['strategy.business_model']={'finance-center'}
        expected_related['strategy.assessment']={'finance-center'}
        expected_related['planning.assumption']={'finance-center'}
        expected_related['planning.revenue_driver']={'finance-center'}
        expected_related['planning.cost_driver']={'finance-center'}
        expected_related['planning.working_capital_driver']={'finance-center'}
        expected_related['planning.capex_plan']={'finance-center'}
        expected_related['planning.financing_plan']={'finance-center'}
        expected_related['valuation.model']={'finance-center'}
        expected_related['valuation.cash_flow']={'finance-center'}
        expected_related['reporting.report_snapshot']={'financial-automation','reporting-center'}
        for code in ["core.shareholder","core.director","core.participation","legal.agreement","legal.compliance_obligation","legal.assembly","legal.litigation","risk.register","risk.control","risk.control_test","risk.incident","risk.mitigation","risk.scorecard","risk.score_criterion"]:
            expected_related[code]={'governance-center'}
        for code in ["operations.item","operations.order_header","operations.order_line","operations.delivery","operations.warehouse","operations.stock_movement","operations.stock_count","treasury.bank_account","treasury.bank_statement","treasury.cash_account","treasury.financing","treasury.debt_schedule","treasury.debt_payment","treasury.guarantee","treasury.covenant"]:
            expected_related[code]={'operations-center'}
        for code in ["strategy.market_observation","strategy.objective","strategy.action_plan","planning.simulation_run","reporting.analysis_note","reporting.kpi_definition","reporting.kpi_result","reporting.dashboard_template","sector.intercompany_transaction","local.group_package","local.group_elimination","workflow.review_event"]:
            expected_related[code]={'reporting-center'}
        for code in ["core.establishment","accounting.adjustment","tax.vat_detail","tax.tax_audit","operations.sales_detail","operations.cost_detail","operations.hr_metric","sector.production_metric","sector.service_metric"]:
            expected_related[code]={'analysis-data-center'}
        check('reference register dispositions',s['register_only_forms']==6 and s['unclassified_navigation_forms']==0 and s['navigation_reviewed_forms']==115)
        check('exact register-only forms',{k for k,f in forms.items() if f['navigation_mode']=='register_only'}==set(["core.company","reference.economic_observation","reference.exchange_rate","local.group","local.sector","local.collaborator"]) and all(f['register_only_reason'] and not f['window'] and not f['related_windows'] and not f['requires_year'] for f in forms.values() if f['navigation_mode']=='register_only'))
        check('additional métier mappings',all({x['path'] for x in forms[code]['related_windows']}==destinations for code,destinations in expected_related.items()))
        check('market and progress registry-only primary preserved',forms['operations.contract']['window'] is None and forms['sector.project_progress']['window'] is None)
        check('analytic primary preserved',forms['planning.budget_line']['window']['path']=='analytic-budget')
        check('no unrelated extra links',all(not f['related_windows'] for k,f in forms.items() if k not in fc.RELATED_WINDOWS))
        check('related routes registered',all('/workspace/{workspace_id}/'+path in paths for links in fc.RELATED_WINDOWS.values() for path,_ in links))
        for path in sorted({path for links in fc.RELATED_WINDOWS.values() for path,_ in links}):
            target='/workspace/'+wid+'/'+path
            check('related route authorization '+path,anon.get(target).status_code==401 and o.get(target).status_code==404 and e.get(target).status_code==200)
        for path in ('financial-automation','financial-diagnostic','financial-scoring','fiscal-risk','tax-calendar'):
            target='/workspace/'+wid+'/'+path
            response=v.get(target)
            check('protected viewer page '+path,response.status_code==200 and response.headers.get('cache-control')=='no-store')
        dv=v.get(api).json();check('viewer read-only',dv['summary']['grid_create_forms']==dv['summary']['grid_edit_forms']==0 and not any(x['pilot_edit'] or x['pilot_create'] for f in dv['forms'] for x in f['fields']))
        check('viewer related links do not grant writes',dv['summary']['related_navigation_links']==111 and dv['summary']['grid_edit_forms']==0)
        # Use the exact existing endpoints that the form-center deep link opens.
        query={'form_code':'core.project','details':True,'offset':0,'limit':20,'expected_workspace_revision':rev}
        r=e.post(url+'/records/query',headers=H,json=query);check('project read through grid',r.status_code==200 and r.json()['records'][0]['record']['id']=='proj')
        rowrev=a.get(url).json()['row_revisions']['proj'];payload={'form_code':'core.project','expected_workspace_revision':rev,'changes':[{'record_id':'proj','expected_revision':rowrev,'values':{'budget':'1250.25'}}]}
        check('viewer rejected write',v.post(url+'/remote-grid/batch',headers=H,json=payload).status_code==403)
        check('editor write',e.post(url+'/remote-grid/batch',headers=H,json=payload).status_code==200)
        check('readback',a.get(url).json()['state']['rows']['core.project'][0]['values']['budget']=='1250.25')
        check('stale revision rejected',e.post(url+'/remote-grid/batch',headers=H,json=payload).status_code==409)
        saved=a.get(url).json()
        def counts(code):
            response=v.get(api).json()
            assert response['workspace_revision']==a.get(url).json()['revision']
            return next(f['activity'] for f in response['forms'] if f['code']==code)
        check('revision on edit',counts('core.project')[0]['last_revision']==rev+1)
        rows=saved['state']['rows']
        rows['core.fiscal_year'].append(row('next',{'label':'2027','start_date':'2027-01-01','end_date':'2027-12-31'},'co'))
        rows['core.period'].append(row('next-period',{'fiscal_year_id':'next','period_type':'year','label':'2027','start_date':'2027-01-01','end_date':'2027-12-31'},'co','next'))
        rows['core.project'][0]['deleted']='2026-03-01'
        a.put(url,headers=H,json={'revision':rev+1,'state':saved['state']}).raise_for_status()
        check('year separation',[(i['year'],i['active']) for i in counts('core.period')]==[('fy',1),('next',1)])
        check('archived excluded',counts('core.project')[0]=={
            'year':None,'active':0,'archived':1,'last_revision':rev+2,'draft':0,'submitted':0,'reviewed':0,'approved':0})
        a.put(adm+'/members/'+ids['editor']+'/write-policy',headers=H,json={'restricted':True,'families':{}}).raise_for_status()
        check('policy restriction immediate',e.get(api).json()['summary']['grid_edit_forms']==0)
        grant(a,adm,ids['editor']);check('filtered API denied',e.get(api).status_code==403);check('filtered page denied',e.get(page).status_code==403)
        for path in ('financial-automation','financial-diagnostic','financial-scoring','fiscal-risk','tax-calendar'):
            check('filtered denied '+path,e.get('/workspace/'+wid+'/'+path).status_code==403)
        check('filtered original route preserved',e.get('/workspace/'+wid+'/read').status_code==200)
        print(f'PASS RC04 API: {len(checks)} checks; '+', '.join(checks))
if __name__=='__main__':run()
