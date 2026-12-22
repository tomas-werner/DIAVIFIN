"""Synthetic real API / transactional register; SQLite or fresh isolated PG."""
import copy
from decimal import Decimal
import json
from urllib.parse import quote
from unittest.mock import patch
import os
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url
from backend import collaboration as c, market_draft_store as ds, budget_reconciliation_store as rs
from backend.server import app
from backend.archive_key import init_key
from tests.test_records import H,row

def main():
    with tempfile.TemporaryDirectory() as td:
        pg=os.getenv('DIAVIFIN_TEST_DATABASE_URL')
        if pg:
            u=make_url(pg)
            assert os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1' and u.drivername=='postgresql+psycopg'
            assert u.host=='127.0.0.1' and u.database=='diavifin_test_market_drafts'
        os.environ['DIAVIFIN_DATABASE_URL']=pg or 'sqlite:///'+str(Path(td)/'drafts.sqlite3')
        clients={}
        pw='Synthetic-market-draft-1!'
        for login in ('admin','editor','viewer','outsider'):
            uid=c.create_account('draft-'+login,login,pw,login=='admin')
            client=TestClient(app)
            client.post('/api/collab/login',headers=H,json={'login':'draft-'+login,'password':pw}).raise_for_status()
            clients[login]=(uid,client)
        a,e,v,o=[clients[k][1] for k in ('admin','editor','viewer','outsider')]
        wid=a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic drafts'}).json()['id']
        url='/api/collab/workspaces/'+wid;adm='/api/collab/admin/workspaces/'+wid
        for role in ('editor','viewer'):
            a.put(adm+'/members',headers=H,json={'user_id':clients[role][0],'role':role}).raise_for_status()
        state=c.empty_state()
        state['rows']={
          'core.company':[row('co',dict(code='SYN',legal_name='Synthetic',currency_code='MAD',country_code='MA',accounting_standard='CGNC'))],
          'core.fiscal_year':[row('fy',dict(label='2026',start_date='2026-01-01',end_date='2026-12-31'),'co')],
          'core.period':[row('march',dict(fiscal_year_id='fy',label='March',period_type='month',start_date='2026-03-01',end_date='2026-03-31'),'co','fy')],
          'core.project':[row('project',dict(code='P1',name='Synthetic project',status='planned'),'co')],
          'operations.party':[row('supplier',dict(code='0000000001',legal_name='Synthetic supplier',is_supplier=True),'co')],
          'accounting.account':[row('account',dict(code='6111000000',name='Synthetic expense',account_class='6',nature='expense',active=True),'co')],
          'planning.scenario':[row('scenario',dict(code='B',label='Synthetic budget',revision=1,scenario_type='base',start_date='2026-03-01',end_date='2026-03-31'),'co','fy')],
          'planning.budget_line':[row('budget',dict(scenario_id='scenario',period_id='march',account_id='account',project_id='project',plan_type='budget',amount='120000',currency_code='MAD',fx_rate_to_base='1'),'co','fy')],
          'operations.contract':[row('market',dict(party_id='supplier',reference='M1',contract_type='purchase',start_date='2026-03-01',currency_code='MAD',amount='100000',project_id='project'),'co','fy')]
        }
        a.put(url,headers=H,json={'revision':0,'state':state}).raise_for_status()
        for who,stage in ((e,'submitted'),(a,'reviewed'),(a,'approved')):
            raw=who.get(url).json();r=raw['state']['rows']['operations.contract'][0];r['status']=stage
            who.patch(url+'/records',headers=H,json={'base_revision':raw['revision'],'changes':[dict(form_code='operations.contract',record=r,expected_revision=raw['row_revisions']['market'])]}).raise_for_status()
        base=url+'/budget-commitments'
        def post(path,body,who=e,status=200):
            r=who.post(base+path,headers=H,json=body)
            assert r.status_code==status,(path,r.status_code,r.text[:1000])
            return r.json()
        def fresh():
            q=dict(revision=a.get(url).json()['revision'],scenario_id='scenario',project_id='project',cutoff_period_id='march',budget_scope='working')
            src=post('/source',q)
            return dict(q,contract_id='market',source_digest=src['digest'])
        q=fresh()
        payload=dict(reference='Synthetic',revisions=[dict(revision_no=1,effective_on='2026-03-01',reference='M1',document_id=1,
          items=[dict(item_code='A',contracted_quantity='100',unit_price_ht='1000',tax_fraction='0.2')])],
          advances=[],certificates=[dict(certificate_no=1,revision_no=1,measured_on='2026-03-31',period_start='2026-03-01',period_end='2026-03-31',reference='D1',document_id=2,
          lines=[dict(item_code='A',period_quantity='20')],adjustments=[])])
        preview=post('/market-preview',dict(q,snapshot=payload))
        save=dict(q,snapshot=payload,expected_version=0,preview_digest=preview['digest'])
        post('/market-drafts/save',save,who=v,status=403)
        post('/market-drafts/history',q,who=o,status=404)
        post('/market-drafts/save',dict(save,preview_digest='0'*64),status=409)
        uid=clients['editor'][0]
        policy=adm+'/members/'+uid+'/write-policy'
        a.put(policy,headers=H,json=dict(restricted=True,families={'04':['create']},special=[])).raise_for_status()
        post('/market-drafts/save',save,status=403)
        a.put(policy,headers=H,json=dict(restricted=True,families={'17':['create']},special=[])).raise_for_status()
        first=post('/market-drafts/save',save)
        assert first['receipt']['version_no']==1
        post('/market-drafts/save',save,status=409)
        q=fresh()
        hist=post('/market-drafts/history',q,who=v)
        assert hist['head_version']==1 and hist['versions'][0]['comparison_current']
        assert post('/market-drafts/load',dict(q,version_no=1),who=v)['snapshot']==payload
        second_payload=dict(payload,reference='Revised')
        preview=post('/market-preview',dict(q,snapshot=second_payload))
        post('/market-drafts/save',dict(q,snapshot=second_payload,expected_version=0,preview_digest=preview['digest']),status=409)
        post('/market-drafts/save',dict(q,snapshot=second_payload,expected_version=1,preview_digest=preview['digest']))
        q=fresh()
        hist=post('/market-drafts/history',dict(q,limit=1))
        assert hist['head_version']==2 and hist['next_before']==2
        assert post('/market-drafts/history',dict(q,before=2,limit=1))['versions'][0]['version_no']==1
        assert post('/market-drafts/load',dict(q,version_no=1))['snapshot']==payload
        assert post('/market-drafts/load',dict(q,version_no=2))['snapshot']==second_payload
        raw=a.get(url).json()
        old=copy.deepcopy(raw['state'])
        bad=copy.deepcopy(old);bad['rows'][ds.FORM][0]['values']['snapshot']['reference']='tampered'
        assert a.put(url,headers=H,json=dict(revision=raw['revision'],state=bad)).status_code==409
        bad=copy.deepcopy(old);fake=copy.deepcopy(bad['rows'][ds.FORM][0]);fake['id']='forged';bad['rows'][ds.FORM].append(fake)
        assert a.put(url,headers=H,json=dict(revision=raw['revision'],state=bad)).status_code==403
        assert a.get(url).json()['revision']==raw['revision']
        old['rows']['planning.budget_line'][0]['values']['amount']='130000'
        a.put(url,headers=H,json=dict(revision=raw['revision'],state=old)).raise_for_status()
        q=fresh()
        hist=post('/market-drafts/history',q)
        assert hist['head_version']==2 and not any(x['comparison_current'] for x in hist['versions'])
        assert post('/market-drafts/load',dict(q,version_no=1))['snapshot']==payload
        rid=hist['versions'][-1]['id']
        assert a.get(url+'/records/'+rid+'/history').json()[0]['action']=='create'
        # Reuse actual vault deposit/download, but never contact Cloudinary in CI.
        os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(Path(td)/'draft-vault.key')
        init_key()
        initial=post('/market-documents',q)
        assert not initial['can_deposit'] and not initial['documents']
        assert {x['record_id'] for x in initial['targets']}=={'market',*[x['id'] for x in hist['versions']]}
        assert post('/market-documents',q,who=v)['can_deposit'] is False
        post('/market-documents',q,who=o,status=404)
        def deposit(who,target,body,scope='team'):
            meta=dict(name='Synthetic.pdf',category='contract',scope=scope,reference='TEST',
                      year_id='fy',record_id=target)
            return who.post(url+'/vault',content=body,headers={**H,'Content-Type':'application/octet-stream',
                'X-DIAVIFIN-Metadata':quote(json.dumps(meta),safe='')})
        pdf=b'%PDF-1.7\nSynthetic market fixture\n%%EOF'
        with patch('backend.cloudinary_storage.mirror_document',return_value='disabled'):
            assert deposit(e,'market',pdf).status_code==403
            a.put(policy,headers=H,json=dict(restricted=True,families={'17':['create']},special=['vault_deposit'])).raise_for_status()
            stored=deposit(e,'market',pdf)
            assert stored.status_code==201,stored.text
            document=stored.json()['id']
            assert deposit(e,rid,pdf+b'draft').status_code==201
            assert deposit(e,'budget',pdf+b'unrelated').status_code==201
            private=deposit(a,'market',pdf+b'restricted','reviewers')
            assert private.status_code==201,private.text
        editor_docs=post('/market-documents',q)
        assert editor_docs['can_deposit'] and len(editor_docs['documents'])==2
        assert {x['record_id'] for x in editor_docs['documents']}=={'market',rid}
        assert len(post('/market-documents',q,who=v)['documents'])==2
        assert len(post('/market-documents',q,who=a)['documents'])==3
        assert e.get(url+'/vault/'+document+'/download').content==pdf
        assert e.get(url+'/vault/'+private.json()['id']+'/download').status_code==404
        a.post(url+'/vault/'+document+'/withdraw',headers=H,data={'reason':'Synthetic withdrawal'}).raise_for_status()
        assert len(post('/market-documents',q)['documents'])==1
        assert a.get(url).json()['revision']==q['revision']
        def recon_scope():
            return {k:x for k,x in fresh().items() if k!='contract_id'}
        rq=recon_scope()
        inv=post('/reconcile/source',rq)
        assert inv['actual_entered'] is None and inv['lines']==[]
        body=dict(rq,inventory_digest=inv['digest'],
                  envelopes=[dict(contract_id='market',committed_cost='100000.0001',reason='Synthetic envelope')],
                  assignments=[])
        calc=post('/reconcile/calculate',body)
        assert calc['actual_entered'] is None and calc['remaining_commitments']=='100000.0001'
        completion=dict(body,other_committed_cost='100',other_reason='Synthetic other',
            uncommitted_future_cost='200',uncommitted_reason='Synthetic future',
            coverage_confirmed=True,coverage_reason='Synthetic explicit assumption')
        projected=post('/completion-preview',completion,who=v)
        assert projected['cost_at_completion'] is None and projected['variance_at_completion'] is None
        assert projected['actuals_conserved'] and not projected['production_authorized']
        assert Decimal(projected['future_cost_estimate'])==Decimal('100300.0001')
        post('/completion-preview',completion,who=o,status=404)
        post('/completion-preview',dict(completion,inventory_digest='0'*64),status=409)
        assert a.get(url).json()['revision']==rq['revision']
        save=dict(body,expected_version=0,preview_digest=calc['digest'])
        post('/reconcile/save',save,who=v,status=403)
        post('/reconcile/history',rq,who=o,status=404)
        post('/reconcile/save',dict(save,preview_digest='0'*64),status=409)
        a.put(policy,headers=H,json=dict(restricted=True,families={'04':['create']},special=[])).raise_for_status()
        post('/reconcile/save',save,status=403)
        a.put(policy,headers=H,json=dict(restricted=True,families={'17':['create']},special=['vault_deposit'])).raise_for_status()
        assert calc['limit']['status']=='incomplete'
        with patch.dict('os.environ',DIAVIFIN_BUDGET_LIMIT_MODE='block'):
            recalculated=post('/reconcile/calculate',body)
            assert recalculated['limit']['blocked']
            post('/reconcile/save',dict(save,preview_digest=recalculated['digest']),status=409)
            assert a.get(url).json()['revision']==rq['revision']
        saved=post('/reconcile/save',save)
        assert saved['receipt']['version_no']==1
        post('/reconcile/save',save,status=409)
        rq=recon_scope()
        hist2=post('/reconcile/history',rq,who=v)
        assert hist2['head_version']==1 and hist2['versions'][0]['comparison_current']
        old_version=post('/reconcile/load',dict(rq,version_no=1),who=v)
        assert old_version['hypotheses']['envelopes']==body['envelopes']
        assert old_version['saved_inventory']==inv
        assert old_version['saved_calculation']==calc
        inv2=post('/reconcile/source',rq)
        body2=dict(rq,inventory_digest=inv2['digest'],assignments=[],
                   envelopes=[dict(contract_id='market',committed_cost='110000',reason='Revised hypothesis')])
        calc2=post('/reconcile/calculate',body2)
        post('/reconcile/save',dict(body2,expected_version=0,preview_digest=calc2['digest']),status=409)
        post('/reconcile/save',dict(body2,expected_version=1,preview_digest=calc2['digest']))
        rq=recon_scope()
        assert post('/reconcile/history',rq)['head_version']==2
        assert post('/reconcile/load',dict(rq,version_no=1))['saved_calculation']==calc
        raw=a.get(url).json()
        old=copy.deepcopy(raw['state'])
        bad=copy.deepcopy(old);bad['rows'][rs.FORM][0]['values']['hypotheses']['envelopes'][0]['reason']='tampered'
        assert a.put(url,headers=H,json=dict(revision=raw['revision'],state=bad)).status_code==409
        bad=copy.deepcopy(old);forged=copy.deepcopy(bad['rows'][rs.FORM][0]);forged['id']='forged-reconciliation';bad['rows'][rs.FORM].append(forged)
        assert a.put(url,headers=H,json=dict(revision=raw['revision'],state=bad)).status_code==403
        old['rows']['planning.budget_line'][0]['values']['amount']='140000'
        a.put(url,headers=H,json=dict(revision=raw['revision'],state=old)).raise_for_status()
        rq=recon_scope()
        assert not any(x['comparison_current'] for x in post('/reconcile/history',rq)['versions'])
        assert post('/reconcile/load',dict(rq,version_no=1))['saved_calculation']==calc
        # Actual cost/forecast routes, with no ledger actuals: never infer zero.
        cq={k:rq[k] for k in ('revision','scenario_id','project_id','cutoff_period_id')}
        def cost_post(path,body,who=e,status=200):
            r=who.post(url+'/cost-price'+path,headers=H,json=body)
            assert r.status_code==status,(path,r.status_code,r.text[:1000])
            return r.json()
        costs=cost_post('/source',cq)
        cp=dict(cq,source_digest=costs['digest'],rules=[],shares=[],allocation_reason='',unit_basis='none')
        actual=cost_post('/calculate',cp)
        assert actual['project_cost'] is None
        fq=dict(cost_request=cp,cost_digest=actual['digest'])
        fs=cost_post('/forecast/source',fq)
        assert fs['actual_selected_cost'] is None and len(fs['contracts'])==1
        assert fs['reconciliation_status']=='stale_reconciliation'
        assert fs['contracts'][0]['reference_hint'] is None
        forecast=dict(fq,source_digest=fs['digest'],reference='Synthetic',completion_date='2026-12-31',
            complementary_incurred_cost='0',complementary_reason='Synthetic zero',
            contracts=[dict(contract_id='market',remaining_cost='100000',reason='Synthetic')],
            other=[dict(category=k,to_engage='0',other_remaining='0',reason='Synthetic')
                   for k in ('terrain','etudes','administratif','construction','vrd','indirect','financement','autre')],
            full_life_budget='140000',budget_reason='Synthetic budget',project_revenue_ht='200000',
            unit_revenues=[],coverage_confirmed=True)
        forecast_result=cost_post('/forecast/calculate',forecast)
        assert forecast_result['metrics']['cost_at_completion'] is None
        assert forecast_result['metrics']['forecast_margin'] is None
        assert forecast_result['metrics']['remaining_cost']=='100000.00'
        cost_post('/forecast/source',fq,who=o,status=404)
        cost_post('/forecast/calculate',dict(forecast,source_digest='0'*64),status=409)
        # Current exports are recomputed by the server, not trusted client data.
        import io,zipfile
        from openpyxl import load_workbook
        def export_check(path,payload,who=v,status=200):
            r=who.post(url+'/cost-price'+path,headers=H,json=payload)
            assert r.status_code==status,(path,r.status_code,r.text[:500] if r.status_code!=200 else '')
            if status==200:assert r.headers['cache-control']=='no-store'
            return r
        exp=dict(forecast=forecast,report_digest=forecast_result['digest'],format='xlsx')
        w=load_workbook(io.BytesIO(export_check('/forecast/export',exp).content),data_only=True)
        assert 'ForecastTotals' in w.sheetnames and 'AccountRules' in w.sheetnames
        sh=w['ForecastTotals'];cols={x.value:x.column for x in sh[1]}
        assert sh.cell(2,cols['cost_at_completion']).value is None
        assert sh.cell(2,cols['remaining_cost_exact']).value=='100000.00'
        export_check('/forecast/export',exp,who=o,status=404)
        export_check('/forecast/export',dict(exp,report_digest='0'*64),status=409)
        cost_exp=dict(calculation=cp,report_digest=actual['digest'],format='csv')
        with zipfile.ZipFile(io.BytesIO(export_check('/export',cost_exp).content)) as zz:
            manifest=json.loads(zz.read('manifest.json'))
            assert manifest['kind']=='cost_price' and 'CostAllocations.csv' in zz.namelist()
        # Immutable forecast snapshots; exercise the canonical SQLite/PG API.
        from backend import project_forecast_store as pfs
        hq=dict(cq)
        assert cost_post('/forecast/history',hq,who=v)['head_version']==0
        cost_post('/forecast/history',hq,who=o,status=404)
        sv=dict(forecast=forecast,expected_version=0,preview_digest=forecast_result['digest'])
        cost_post('/forecast/save',sv,who=v,status=403)
        cost_post('/forecast/save',dict(sv,preview_digest='0'*64),status=409)
        a.put(policy,headers=H,json=dict(restricted=True,families={'04':['create']},special=[])).raise_for_status()
        cost_post('/forecast/save',sv,status=403)
        a.put(policy,headers=H,json=dict(restricted=True,families={'17':['create']},special=['vault_deposit'])).raise_for_status()
        first_forecast=cost_post('/forecast/save',sv)
        assert first_forecast['receipt']['version_no']==1
        cost_post('/forecast/save',sv,status=409)
        hq['revision']=first_forecast['revision']
        loaded=cost_post('/forecast/load',dict(hq,version_no=1),who=v)
        assert loaded['calculation']==forecast_result and loaded['snapshot_persisted']
        assert loaded['assumptions']['reference']==forecast['reference']
        assert loaded['source']==fs
        costs2=cost_post('/source',hq)
        cp2=dict(cp,revision=hq['revision'],source_digest=costs2['digest'])
        actual2=cost_post('/calculate',cp2)
        fq2=dict(cost_request=cp2,cost_digest=actual2['digest'])
        fs2=cost_post('/forecast/source',fq2)
        forecast2=dict(forecast,**fq2)
        forecast2.update(source_digest=fs2['digest'],reference='Synthetic revised',
                          contracts=[dict(contract_id='market',remaining_cost='110000',reason='Revised')])
        forecast_result2=cost_post('/forecast/calculate',forecast2)
        sv2=dict(forecast=forecast2,expected_version=1,preview_digest=forecast_result2['digest'])
        cost_post('/forecast/save',dict(sv2,expected_version=0),status=409)
        second_forecast=cost_post('/forecast/save',sv2)
        hq['revision']=second_forecast['revision']
        hist=cost_post('/forecast/history',hq,who=v)
        assert hist['head_version']==2 and hist['versions'][0]['previous_id']==first_forecast['receipt']['id']
        comp=cost_post('/forecast/compare',dict(hq,base_version=1,target_version=2),who=v)
        assert Decimal(comp['deltas']['remaining_cost'])==Decimal('10000')
        assert comp['deltas']['forecast_margin'] is None and not comp['same_source_digest']
        cost_post('/forecast/load',dict(hq,project_id='unrelated',version_no=1),status=404)
        he=dict(hq,version_no=1,receipt_digest=first_forecast['receipt']['receipt_digest'],format='xlsx')
        w=load_workbook(io.BytesIO(export_check('/forecast/history-export',he).content),data_only=True)
        sh=w['Source'];cols={x.value:x.column for x in sh[1]}
        assert sh.cell(2,cols['historical']).value is True
        assert sh.cell(2,cols['version_no']).value==1
        export_check('/forecast/history-export',he,who=o,status=404)
        export_check('/forecast/history-export',dict(he,receipt_digest='0'*64),status=409)
        ce=dict(hq,base_version=1,target_version=2,base_receipt_digest=comp['base']['receipt_digest'],
                target_receipt_digest=comp['target']['receipt_digest'],format='csv')
        with zipfile.ZipFile(io.BytesIO(export_check('/forecast/compare-export',ce).content)) as zz:
            import csv
            rows=list(csv.DictReader(io.StringIO(zz.read('VersionComparison.csv').decode('utf-8-sig')),delimiter=';'))
            assert Decimal(next(x for x in rows if x['metric']=='remaining_cost')['delta'])==Decimal('10000')
            assert next(x for x in rows if x['metric']=='forecast_margin')['delta']==''
        export_check('/forecast/compare-export',ce,who=o,status=404)
        export_check('/forecast/compare-export',dict(ce,target_receipt_digest='0'*64),status=409)
        export_check('/forecast/export',exp,status=409)
        raw=a.get(url).json()
        bad=copy.deepcopy(raw['state']);bad['rows'][pfs.FORM][0]['values']['assumptions']['reference']='tampered'
        assert a.put(url,headers=H,json=dict(revision=raw['revision'],state=bad)).status_code==409
        bad=copy.deepcopy(raw['state']);fake=copy.deepcopy(bad['rows'][pfs.FORM][0]);fake['id']='forged-forecast';bad['rows'][pfs.FORM].append(fake)
        assert a.put(url,headers=H,json=dict(revision=raw['revision'],state=bad)).status_code==403
        assert a.get(url).json()['revision']==hq['revision']
        # Separate native cash scenario. No changes to historical budget.
        raw=a.get(url).json();native=raw['state']
        native['rows']['core.period'].append(row('april',dict(fiscal_year_id='fy',label='April',period_type='month',start_date='2026-04-01',end_date='2026-04-30'),'co','fy'))
        native['rows']['planning.scenario'].append(row('cash-scenario',dict(code='CASH',label='Synthetic cash',revision=1,scenario_type='base',start_date='2026-03-01',end_date='2026-04-30'),'co','fy'))
        native['rows']['planning.cash_flow_plan']=[
            row('cash-in',dict(scenario_id='cash-scenario',period_id='april',expected_date='2026-04-10',direction='incoming',flow_class='operating',label='Synthetic receipt',amount='100',currency_code='MAD',fx_rate_to_base='1'),'co','fy'),
            row('cash-out',dict(scenario_id='cash-scenario',period_id='april',expected_date='2026-04-20',direction='outgoing',flow_class='operating',label='Synthetic payment',amount='250',currency_code='MAD',fx_rate_to_base='1'),'co','fy')]
        a.put(url,headers=H,json={'revision':raw['revision'],'state':native}).raise_for_status()
        cashq=dict(revision=a.get(url).json()['revision'],scenario_id='cash-scenario',cutoff_period_id='march',scope='working')
        def cash_post(path,body,who=e,status=200):
            r=who.post(url+'/cash-forecast'+path,headers=H,json=body)
            assert r.status_code==status,(path,r.status_code,r.text[:1000])
            return r.json()
        cash=cash_post('/source',cashq,who=v)
        assert len(cash['flows'])==2 and len(cash['months'])==1
        cash_post('/source',cashq,who=o,status=404)
        cash_body=dict(cashq,source_digest=cash['digest'],opening_cash='100',opening_reason='Synthetic opening',minimum_cash='20',
                       coverage=[dict(period_id='april',confirmed=True,reason='Synthetic coverage')])
        outcome=cash_post('/calculate',cash_body)
        assert Decimal(outcome['metrics']['closing_cash'])==Decimal('-50')
        assert Decimal(outcome['metrics']['peak_funding_gap'])==Decimal('70')
        cash_post('/calculate',dict(cash_body,source_digest='0'*64),status=409)
        assert a.get(url).json()['revision']==cashq['revision']
        import io, zipfile
        from openpyxl import load_workbook
        export_body=dict(cash_body,report_digest=outcome['digest'],format='xlsx')
        response=v.post(url+'/cash-forecast/export',headers=H,json=export_body)
        assert response.status_code==200,response.text[:500] if response.status_code!=200 else ''
        w=load_workbook(io.BytesIO(response.content),data_only=True)
        assert 'CashMonthly' in w.sheetnames and 'CashTotals' in w.sheetnames
        z=e.post(url+'/cash-forecast/export',headers=H,json=dict(export_body,format='csv'))
        assert z.status_code==200
        with zipfile.ZipFile(io.BytesIO(z.content)) as archive:
            manifest=json.loads(archive.read('manifest.json'))
            assert manifest['row_counts']['CashFlows']==2
        assert e.post(url+'/cash-forecast/export',headers=H,json=dict(export_body,report_digest='0'*64)).status_code==409
        assert o.post(url+'/cash-forecast/export',headers=H,json=export_body).status_code==404
        budgetq=dict(revision=cashq['revision'],budget_scenario_id='scenario',forecast_scenario_id='scenario',
                     actual_through_period_id='march',budget_scope='working')
        budget_report=e.post(url+'/budget-dashboard/report',headers=H,json=budgetq)
        budget_report.raise_for_status()
        bq=dict(budgetq,report_digest=budget_report.json()['digest'],format='xlsx')
        exported=e.post(url+'/budget-dashboard/export',headers=H,json=bq)
        exported.raise_for_status()
        w=load_workbook(io.BytesIO(exported.content),data_only=True)
        assert 'BudgetDetail' in w.sheetnames and 'ActualLinks' in w.sheetnames
        assert a.get(url).json()['revision']==cashq['revision']
        # Cash snapshots use the same canonical transaction and permissions.
        from backend import cash_forecast_store as cfs
        assert cash_post('/history',cashq,who=v)['head_version']==0
        cash_post('/history',cashq,who=o,status=404)
        sv=dict(calculation=cash_body,reference='Synthetic treasury V1',expected_version=0,preview_digest=outcome['digest'])
        cash_post('/save',sv,who=v,status=403)
        cash_post('/save',dict(sv,preview_digest='0'*64),status=409)
        a.put(policy,headers=H,json=dict(restricted=True,families={'04':['create']},special=[])).raise_for_status()
        cash_post('/save',sv,status=403)
        a.put(policy,headers=H,json=dict(restricted=True,families={'17':['create']},special=['vault_deposit'])).raise_for_status()
        first=cash_post('/save',sv)
        assert first['receipt']['version_no']==1
        cash_post('/save',sv,status=409)
        hq=dict(cashq,revision=first['revision'])
        saved=cash_post('/load',dict(hq,version_no=1),who=v)
        assert saved['calculation']==outcome and saved['source']==cash and saved['snapshot_persisted']
        assert saved['assumptions']['opening_cash']=='100'
        assert saved['receipt']['reference']=='Synthetic treasury V1'
        cash_post('/load',dict(hq,scope='approved',version_no=1),status=404)
        fresh=cash_post('/source',hq)
        body2=dict(cash_body,revision=hq['revision'],source_digest=fresh['digest'],opening_cash='130')
        out2=cash_post('/calculate',body2)
        sv2=dict(calculation=body2,reference='Synthetic treasury V2',expected_version=1,preview_digest=out2['digest'])
        cash_post('/save',dict(sv2,expected_version=0),status=409)
        second=cash_post('/save',sv2)
        hq['revision']=second['revision']
        hist=cash_post('/history',hq,who=v)
        assert hist['head_version']==2 and hist['versions'][0]['previous_id']==first['receipt']['id']
        comp=cash_post('/compare',dict(hq,base_version=1,target_version=2),who=v)
        assert Decimal(comp['deltas']['closing_cash'])==Decimal('30')
        assert Decimal(comp['months'][0]['delta'])==Decimal('30')
        assert not comp['same_source_digest'] and comp['same_month_horizon']
        cash_post('/compare',dict(hq,base_version=1,target_version=1),status=422)
        he=dict(hq,version_no=1,receipt_digest=first['receipt']['receipt_digest'],format='xlsx')
        def historic_export(path,body,who=v,status=200):
            r=who.post(url+'/cash-forecast'+path,headers=H,json=body)
            assert r.status_code==status,(path,r.status_code,r.text[:500] if r.status_code!=200 else '')
            if status==200:assert r.headers['cache-control']=='no-store'
            return r.content
        w=load_workbook(io.BytesIO(historic_export('/history-export',he)),data_only=True)
        assert 'HistoryReceipt' in w.sheetnames and 'CashDaily' in w.sheetnames
        sh=w['HistoryReceipt'];cols={x.value:x.column for x in sh[1]}
        assert sh.cell(2,cols['version_no']).value==1
        assert sh.cell(2,cols['source_revision']).value==cashq['revision']
        assert sh.cell(2,cols['receipt_digest']).value==first['receipt']['receipt_digest']
        historic_export('/history-export',he,who=o,status=404)
        historic_export('/history-export',dict(he,receipt_digest='0'*64),status=409)
        ce=dict(hq,base_version=1,target_version=2,base_receipt_digest=comp['base']['receipt_digest'],
                target_receipt_digest=comp['target']['receipt_digest'],format='csv')
        with zipfile.ZipFile(io.BytesIO(historic_export('/compare-export',ce))) as archive:
            import csv
            manifest=json.loads(archive.read('manifest.json'))
            assert manifest['kind']=='cash_compare'
            data=list(csv.DictReader(io.StringIO(archive.read('CashVersionComparison.csv').decode('utf-8-sig')),delimiter=';'))
            assert Decimal(next(x for x in data if x['metric']=='closing_cash')['delta'])==Decimal('30')
            assert 'CashDateComparison.csv' in archive.namelist()
        historic_export('/compare-export',ce,who=o,status=404)
        historic_export('/compare-export',dict(ce,target_receipt_digest='0'*64),status=409)
        raw=a.get(url).json()
        bad=copy.deepcopy(raw['state']);bad['rows'][cfs.FORM][0]['values']['reference']='tampered'
        assert a.put(url,headers=H,json=dict(revision=raw['revision'],state=bad)).status_code==409
        bad=copy.deepcopy(raw['state']);fake=copy.deepcopy(bad['rows'][cfs.FORM][0]);fake['id']='forged-cash';bad['rows'][cfs.FORM].append(fake)
        assert a.put(url,headers=H,json=dict(revision=raw['revision'],state=bad)).status_code==403
        assert a.get(url).json()['revision']==hq['revision']
        # Dedicated budget scenario, two independent reviewers/approvers.
        uid_r=c.create_account('draft-budget-review','Budget reviewer',pw)
        uid_d=c.create_account('draft-budget-director','Budget approver',pw)
        r,d=TestClient(app),TestClient(app)
        for t,uid,login in ((r,uid_r,'draft-budget-review'),(d,uid_d,'draft-budget-director')):
            t.post('/api/collab/login',headers=H,json={'login':login,'password':pw}).raise_for_status()
            a.put(adm+'/members',headers=H,json={'user_id':uid,'role':'reviewer'}).raise_for_status()
        a.put(policy,headers=H,json=dict(restricted=True,families={'17':['create','submit','edit']},special=['vault_deposit'])).raise_for_status()
        wp=adm+'/workflow-policy'
        rule=dict(reviewers=[uid_r],approvers=[uid_d],distinct=True)
        a.put(wp,headers=H,json=dict(expected_version=0,rules={'planning.scenario':rule},reason='Synthetic budget routing')).raise_for_status()
        def preview(who=e):
            q=dict(revision=a.get(url).json()['revision'],scenario_id='scenario')
            res=who.post(url+'/budget-approval/preview',headers=H,json=q)
            res.raise_for_status()
            return q,res.json()
        def transition(who,act,status=200):
            q,p=preview(who)
            res=who.post(url+'/budget-approval/action',headers=H,json=dict(q,digest=p['digest'],action=act))
            assert res.status_code==status,(act,res.status_code,res.text[:1000])
            return res
        raw=a.get(url).json();candidate=copy.deepcopy(raw['state'])
        candidate['rows']['planning.scenario'][0]['status']='submitted'
        assert e.put(url,headers=H,json=dict(revision=raw['revision'],state=candidate)).status_code==409
        transition(v,'submit',403)
        q,p=preview(v)
        assert v.post(url+'/budget-approval/receipt',headers=H,json=q).status_code==409
        transition(e,'submit')
        assert preview(d)[1]['routed_action'] is None
        assert preview(v)[1]['routed_action'] is None
        assert preview(r)[1]['routed_action']=='review'
        transition(d,'review',403)
        assert a.put(wp,headers=H,json=dict(expected_version=1,rules={},reason='Synthetic withdrawal')).status_code==409
        transition(r,'review')
        assert preview(r)[1]['routed_action'] is None
        assert preview(d)[1]['routed_action']=='approve'
        transition(r,'approve',403)
        raw=a.get(url).json();candidate=copy.deepcopy(raw['state'])
        candidate['rows']['accounting.account'][0]['values']['name']='Changed reference'
        a.put(url,headers=H,json=dict(revision=raw['revision'],state=candidate)).raise_for_status()
        transition(d,'approve',409)
        transition(r,'return')
        # A returning reviewer is not a preparer of financial content.
        transition(e,'submit')
        transition(r,'review')
        transition(d,'approve')
        raw=a.get(url).json()
        assert raw['state']['rows']['planning.scenario'][0]['status']=='approved'
        assert raw['state']['rows']['planning.budget_line'][0]['status']=='approved'
        candidate=copy.deepcopy(raw['state'])
        candidate['rows']['planning.budget_line'][0]['values']['amount']='999'
        assert a.put(url,headers=H,json=dict(revision=raw['revision'],state=candidate)).status_code in (409,422)
        q,p=preview(v)
        proof=v.post(url+'/budget-approval/receipt',headers=H,json=q)
        proof.raise_for_status()
        receipt=proof.json()
        assert receipt['historical_approval_recorded'] and not receipt['coverage_certified']
        assert [x['action'] for x in receipt['timeline']]==['submitted','reviewed','approved']
        assert [x['actor_id'] for x in receipt['timeline']]==[clients['editor'][0],uid_r,uid_d]
        assert receipt['line_counts']=={'budget':1}
        assert receipt['lines'][0]['values']['amount']=='140000'
        assert receipt['fingerprint']==p['fingerprint']
        import io
        from openpyxl import load_workbook
        def historical_sheet(selection):
            result=v.post(url+'/budget-approval/receipt?format=xlsx',headers=H,json=selection)
            result.raise_for_status()
            assert result.headers['cache-control']=='no-store'
            book=load_workbook(io.BytesIO(result.content))
            def rows(name):
                head,*records=list(book[name].values)
                return [dict(zip(head,record)) for record in records]
            assert rows('Source')[0]['receipt_digest']==receipt['digest']
            assert rows('Source')[0]['revision']==receipt['approved_workspace_revision']
            assert [r['actor_id'] for r in rows('Circuit')]==[clients['editor'][0],uid_r,uid_d]
            assert rows('Calendar')[0]['entered_total_exact']=='140000.00'
            return rows('Source'),rows('Circuit'),rows('Calendar')
        original_sheet=historical_sheet(q)
        assert o.post(url+'/budget-approval/receipt?format=xlsx',headers=H,json=q).status_code==404
        assert o.post(url+'/budget-approval/receipt',headers=H,json=q).status_code==404
        assert v.post(url+'/budget-approval/receipt',headers=H,json=dict(q,revision=q['revision']-1)).status_code==409
        # A new draft revision must not alter or inherit the approved content.
        revq=dict(q,plan_type='budget',target_type='budget',label='Synthetic revision 2',reason='Update forecast assumptions')
        proposal=e.post(url+'/budget-revision/preview',headers=H,json=revq)
        proposal.raise_for_status()
        created=e.post(url+'/budget-revision/create',headers=H,json=dict(revq,digest=proposal.json()['digest']))
        created.raise_for_status()
        revision=created.json()
        assert revision['scenario_version']==2 and revision['status']=='draft'
        q,p=preview(v)
        assert v.post(url+'/budget-approval/receipt',headers=H,json=q).json()==receipt
        assert v.post(url+'/budget-approval/receipt',headers=H,json=dict(q,scenario_id=revision['scenario_id'])).status_code==409
        now=a.get(url).json()['state']
        assert next(x for x in now['rows']['planning.scenario'] if x['id']=='scenario')['status']=='approved'
        assert next(x for x in now['rows']['planning.scenario'] if x['id']==revision['scenario_id'])['status']=='draft'
        assert all(x['status']=='draft' for x in now['rows']['planning.budget_line'] if x['values']['scenario_id']==revision['scenario_id'])
        assert historical_sheet(q)==original_sheet
        raw=a.get(url).json()
        account=original_sheet[2][0]['account_id']
        next(x for x in raw['state']['rows']['accounting.account'] if x['id']==account)['values']['name']='Later name'
        a.put(url,headers=H,json=dict(revision=raw['revision'],state=raw['state'])).raise_for_status()
        q,p=preview(v)
        assert p['monthly_coverage']['rows'][0]['account_name']=='Later name'
        assert historical_sheet(q)==original_sheet
        # New dedicated synthetic company: activation is non-destructive and
        # independent of the historical budget workspace.
        from backend import account_code_policy as ap
        wid2=a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic code policy'}).json()['id']
        u2='/api/collab/workspaces/'+wid2;adm2='/api/collab/admin/workspaces/'+wid2
        for role in ('editor','viewer'):
            a.put(adm2+'/members',headers=H,json={'user_id':clients[role][0],'role':role}).raise_for_status()
        st=c.empty_state()
        st['rows']={'core.company':[row('co2',dict(code='SYN2',legal_name='Synthetic',currency_code='MAD',country_code='MA',accounting_standard='CGNC'))],
            'accounting.account':[row('group',dict(code='4',name='Group',active=True),'co2'),
                 row('collective',dict(code='4411000000',name='Supplier account',account_class='4',nature='liability',active=True,parent_id='group'),'co2'),
                 row('legacy',dict(code='6111',name='Expense',account_class='6',nature='expense',active=True),'co2')],
            'operations.party':[row('tier',dict(code='0000000001',legal_name='Synthetic supplier',is_supplier=True,account_id='collective'),'co2')]}
        a.put(u2,headers=H,json={'revision':0,'state':st}).raise_for_status()
        opt=a.get(u2+'/account-code-policy').json()
        assert opt['general_length']==opt['party_length']==10 and opt['policy'] is None
        def diagnostic(who=a):
            q=dict(revision=a.get(u2).json()['revision'],general_length=10,party_length=10,source_reference='Synthetic documented policy')
            r=who.post(u2+'/account-code-policy/preview',headers=H,json=q)
            r.raise_for_status()
            return q,r.json()
        q,d=diagnostic()
        assert d['diagnostic']['issues_by_reason']=={'general_leaf_length':1} and not d['can_activate']
        assert a.post(u2+'/account-code-policy/activate',headers=H,json=dict(q,preview_digest=d['digest'],confirm=True)).status_code==409
        raw=a.get(u2).json();st=raw['state']
        st['rows']['accounting.account'][-1]['values']['code']='6111000000'
        a.put(u2,headers=H,json=dict(revision=raw['revision'],state=st)).raise_for_status()
        q,d=diagnostic();assert d['can_activate'] and d['diagnostic']['group_count']==1
        qv,dv=diagnostic(v);assert not dv['can_activate']
        assert v.post(u2+'/account-code-policy/activate',headers=H,json=dict(qv,preview_digest=dv['digest'],confirm=True)).status_code==403
        assert o.get(u2+'/account-code-policy').status_code==404
        assert a.post(u2+'/account-code-policy/activate',headers=H,json=dict(q,preview_digest='0'*64,confirm=True)).status_code==409
        r=a.post(u2+'/account-code-policy/activate',headers=H,json=dict(q,preview_digest=d['digest'],confirm=True));r.raise_for_status()
        saved=r.json()['policy'];raw=a.get(u2).json()
        assert raw['state']['rows']['operations.party'][0]['values']['code']=='0000000001'
        def try_state(st,code,who=e):
            resp=who.put(u2,headers=H,json=dict(revision=raw['revision'],state=st))
            assert resp.status_code==code,(resp.status_code,resp.text[:600])
        for bad in ('61110000','61110000001',6111000001,'６１１１０００００１'):
            st=copy.deepcopy(raw['state']);st['rows']['accounting.account'].append(row('new',dict(code=bad,name='Bad',active=True),'co2'));try_state(st,422)
        st=copy.deepcopy(raw['state']);st['rows']['operations.party'][0]['values']['code']='0000000002';try_state(st,409)
        st=copy.deepcopy(raw['state']);st['rows']['operations.party'].append(row('newtier',dict(code='0000000002',legal_name='Missing account',is_supplier=True),'co2'));try_state(st,422)
        st=copy.deepcopy(raw['state']);st['rows'][ap.FORM][0]['values']['party_length']=8;try_state(st,409,who=a)
        st=copy.deepcopy(raw['state']);st['rows']['accounting.account'].append(row('new',dict(code='6111000001',name='Valid',account_class='6',nature='expense',active=True),'co2'));try_state(st,200)
        # A real explicitly linked grouping may be created atomically with a
        # compliant leaf. A coincidental shorter prefix alone is rejected.
        raw=a.get(u2).json();st=copy.deepcopy(raw['state'])
        st['rows']['accounting.account'].extend([
            row('expense-group',dict(code='62',name='Expense group',account_class='6',active=True),'co2'),
            row('expense-leaf',dict(code='6211000000',name='Expense leaf',account_class='6',nature='expense',active=True,parent_id='expense-group'),'co2')])
        try_state(st,200)
        from backend import party_account_links as pl
        raw=a.get(u2).json();st=copy.deepcopy(raw['state'])
        st['rows']['accounting.account'].append(row('advance',dict(code='3411000000',name='Supplier advance',account_class='3',nature='asset',active=True),'co2'))
        try_state(st,200)
        linkurl=u2+'/party-account-links'
        q=dict(revision=a.get(u2).json()['revision'],party_id='tier',account_id='advance',
               purpose='supplier_advance',source_reference='Synthetic supplier advance plan')
        assert o.get(linkurl).status_code==404
        assert v.post(linkurl+'/preview',headers=H,json=q).status_code==403
        assert a.post(linkurl+'/preview',headers=H,json=dict(q,purpose='customer_advance')).status_code==422
        pr=a.post(linkurl+'/preview',headers=H,json=q);pr.raise_for_status()
        assert a.post(linkurl+'/create',headers=H,json=dict(q,preview_digest='0'*64)).status_code==409
        r=a.post(linkurl+'/create',headers=H,json=dict(q,preview_digest=pr.json()['digest']));r.raise_for_status()
        assert r.json()['link']['party_code']=='0000000001'
        q['revision']=r.json()['revision']
        assert a.post(linkurl+'/preview',headers=H,json=q).status_code==409
        raw=a.get(u2).json();rec=c.record_map(raw['state'])
        assert pl.allowed_ids(rec,'co2',rec['tier'][1])=={'collective','advance'}
        rec['test-line']=('accounting.journal_line',row('test-line',dict(account_id='advance',auxiliary_code='0000000001'),'co2','fy'))
        assert ap.inspect(rec,'co2',10,10)['compatible']
        st=copy.deepcopy(raw['state']);st['rows'][pl.FORM][0]['values']['account_code']='3411000001'
        try_state(st,409,who=a)
        # Native journal API in this independent synthetic company.
        raw=a.get(u2).json();st=copy.deepcopy(raw['state'])
        st['rows']['core.fiscal_year']=[row('fy2',dict(label='2026',start_date='2026-01-01',end_date='2026-12-31'),'co2')]
        st['rows']['core.period']=[row('p2',dict(fiscal_year_id='fy2',label='2026',period_type='year',start_date='2026-01-01',end_date='2026-12-31'),'co2','fy2')]
        st['rows']['accounting.journal']=[row('od2',dict(code='OD',name='Operations diverses',journal_type='general'),'co2'),
            row('an2',dict(code='AN',name='Ouverture',journal_type='opening'),'co2')]
        st['rows']['accounting.account'].append(row('bank2',dict(code='5141000000',name='Bank',account_class='5',nature='asset',active=True),'co2'))
        try_state(st,200)
        ledger=u2+'/accounting-ledger'
        def post_entry(number,date,journal,items,approve=True,matching=''):
            body=dict(revision=a.get(u2).json()['revision'],year_id='fy2',period_id='p2',journal_id=journal,
                accounting_date=date,piece_reference=number,entry_number=number,label='Synthetic entry',
                lines=[dict(account_id=aid,label='Synthetic',debit=de,credit=cr,auxiliary_code=aux,matching_code=matching if aux else '') for aid,de,cr,aux in items])
            r=e.post(ledger+'/entries',headers=H,json=body);r.raise_for_status()
            eid=r.json()['id']
            if approve:
                for who,act in ((e,'submit'),(a,'review'),(a,'approve')):
                    who.post(ledger+'/entries/'+eid+'/action',headers=H,json=dict(revision=a.get(u2).json()['revision'],action=act)).raise_for_status()
            return eid
        post_entry('AN2','2026-01-01','an2',[('bank2','100','0',''),('collective','0','100','0000000001')],matching='OPEN')
        post_entry('OD2','2026-02-01','od2',[('legacy','50','0',''),('collective','0','50','0000000001')])
        post_entry('OD3','2026-03-01','od2',[('advance','30','0','0000000001'),('bank2','0','30','')])
        post_entry('OD4','2026-03-02','od2',[('collective','40','0','0000000001'),('bank2','0','40','')])
        post_entry('OD5','2026-03-03','od2',[('legacy','20','0',''),('collective','0','20','0000000001')],False)
        reporturl=u2+'/auxiliary-ledger'
        req=dict(revision=a.get(u2).json()['revision'],year_id='fy2',start_date='2026-03-01',end_date='2026-03-31')
        assert o.get(reporturl).status_code==404 and o.post(reporturl+'/report',headers=H,json=req).status_code==404
        r=v.post(reporturl+'/report',headers=H,json=req);r.raise_for_status();report=r.json()
        balances={x['account_id']:x for x in report['balance']}
        assert balances['collective']['opening_net']=='-150.0000'
        assert balances['collective']['closing_net']=='-110.0000'
        assert balances['advance']['closing_net']=='30.0000'
        assert len(report['lines'])==2 and report['excluded']['unapproved_entries']==1
        assert not report['issues'] and all(x['conserved'] for x in report['reconciliation'])
        assert not report['coverage_certified'] and report['source_line_count']==4
        m=report['matching_review']
        assert m['missing_code_lines']==3 and m['invalid_code_lines']==0
        assert m['groups'][0]['matching_code']=='OPEN' and m['groups'][0]['status']=='blocked_source'
        assert m['groups'][0]['blockers']==['opening']
        assert not m['settlement_certified'] and not m['write_authorized']
        p=report['matching_preflight'];assert p['source_line_count']==4
        assert p['blocked_line_count']==4 and p['source_candidate_count']==0
        assert p['blockers']['opening']==1 and p['blockers']['additional_account_link']==1
        assert p['blockers']['existing_matching_code']==1
        assert not p['target_mapping_verified'] and not p['residuals_verified'] and not p['write_authorized']
        assert all(x['date']<='2026-03-31' for x in p['lines'])
        # Test the independent source classification with explicit master data;
        # pilot approval still does not authorize the normalized SQL target.
        from backend import auxiliary_ledger as aux
        acct=dict(id='collective',status='approved',values=dict(code='4411000000',active=True,auxiliary_type='supplier'))
        party=dict(id='tier',status='approved',values=dict(code='0000000001',account_id='collective',is_supplier=True))
        line=dict(values={})
        assert not aux.source_match_blockers(acct,party,line,'',False,False,dict(values=saved))
        assert 'reversal' in aux.source_match_blockers(acct,party,line,'',False,True,dict(values=saved))
        assert 'existing_matching_code' in aux.source_match_blockers(acct,party,dict(values={'matching_code':'A'}),'',False,False,dict(values=saved))
        assert 'foreign_currency' in aux.source_match_blockers(acct,party,dict(values={'foreign_currency_code':'EUR'}),'',False,False,dict(values=saved))
        x=dict(account_id='collective',account_code='4411000000',party_id='tier',party_code='0000000001',debit='40.0000',credit='0.0000',blockers=[])
        y=dict(x,debit='0.0000',credit='50.0000')
        z=dict(x,blockers=['opening'])
        inventory=aux.source_match_inventory([x,y,z])
        assert inventory['source_candidate_count']==2 and inventory['blocked_line_count']==1
        assert inventory['candidate_groups'][0]['gross_debit']=='40.0000'
        assert inventory['candidate_groups'][0]['gross_credit']=='50.0000'
        assert not inventory['write_authorized']
        from fastapi import HTTPException
        debit=dict(x,line_id='d1',entry_id='e1')
        credit=dict(y,line_id='c1',entry_id='e2')
        credit2=dict(y,line_id='c2',entry_id='e3')
        preflight=aux.source_match_inventory([debit,credit,credit2])
        pair=lambda d,c,m:aux.MatchPair(debit_line_id=d,credit_line_id=c,amount=m)
        sim=aux.simulate_pairs(preflight,[pair('d1','c1','25.00'),pair('d1','c2','15.00')])
        assert sim['total_proposed']=='40.00' and not sim['request_created']
        assert not sim['residuals_verified'] and not sim['write_authorized']
        assert next(x for x in sim['line_checks'] if x['line_id']=='d1')['gross_not_proposed']=='0.00'
        for pairs in ([pair('d1','c1','41.00')],[pair('d1','c1','25.00'),pair('d1','c2','16.00')],
                      [pair('d1','c1','1.00'),pair('d1','c1','1.00')],[pair('c1','d1','1.00')]):
            try:aux.simulate_pairs(preflight,pairs)
            except HTTPException:pass
            else:raise AssertionError('Invalid source proposal accepted')
        q=dict(req,report_digest=report['digest'],pairs=[dict(debit_line_id='d1',credit_line_id='c1',amount='1.00')])
        assert o.post(reporturl+'/matching-preview',headers=H,json=q).status_code==404
        assert v.post(reporturl+'/matching-preview',headers=H,json=q).status_code==422
        assert v.post(reporturl+'/matching-preview',headers=H,json=dict(q,report_digest='0'*64)).status_code==409
        assert a.get(u2).json()['revision']==req['revision']
        assert v.post(reporturl+'/report',headers=H,json=dict(req,revision=req['revision']-1)).status_code==409
        # Code references remain diagnostic: include prior movements, respect
        # cutoff, and never compensate distinct general/advance accounts.
        post_entry('M1','2026-02-10','od2',[('legacy','60','0',''),('collective','0','60','0000000001')],matching='PAIR')
        post_entry('M2','2026-03-10','od2',[('collective','60','0','0000000001'),('bank2','0','60','')],matching='PAIR')
        post_entry('M3','2026-03-11','od2',[('legacy','25','0',''),('collective','0','25','0000000001')],matching='LATER')
        post_entry('M4','2026-04-01','od2',[('collective','25','0','0000000001'),('bank2','0','25','')],matching='LATER')
        post_entry('M5','2026-03-12','od2',[('advance','10','0','0000000001'),('bank2','0','10','')],matching='CROSS')
        post_entry('M6','2026-03-13','od2',[('legacy','10','0',''),('collective','0','10','0000000001')],matching='CROSS')
        req['revision']=a.get(u2).json()['revision']
        r=v.post(reporturl+'/report',headers=H,json=req);r.raise_for_status();m=r.json()['matching_review']
        groups={(x['account_id'],x['matching_code']):x for x in m['groups']}
        pair=groups['collective','PAIR']
        assert pair['status']=='balanced_pair_reference' and pair['line_count']==2 and pair['difference']=='0.0000'
        assert groups['collective','LATER']['status']=='unbalanced' and groups['collective','LATER']['line_count']==1
        assert groups['collective','CROSS']['status']==groups['advance','CROSS']['status']=='unbalanced'
        p=r.json()['matching_preflight'];assert p['source_line_count']==9
        assert all(x['date']<='2026-03-31' for x in p['lines'])
        assert p['blockers']['existing_matching_code']==6
        # The export is recomputed server-side, bound to the exact report
        # and visible to the same authorized viewer only.
        import csv,io,zipfile
        from hashlib import sha256
        from openpyxl import load_workbook
        export_req=dict(req,include_commercial_comparison=True)
        rr=v.post(reporturl+'/report',headers=H,json=export_req);rr.raise_for_status()
        report=rr.json();export_req['report_digest']=report['digest']
        assert o.post(reporturl+'/export',headers=H,json=export_req).status_code==404
        assert v.post(reporturl+'/export',headers=H,json=dict(export_req,report_digest='0'*64)).status_code==409
        assert v.post(reporturl+'/export',headers=H,json=dict(export_req,revision=req['revision']-1)).status_code==409
        rr=v.post(reporturl+'/export',headers=H,json=dict(export_req,format='csv'));rr.raise_for_status()
        assert rr.headers['cache-control']=='no-store'
        with zipfile.ZipFile(io.BytesIO(rr.content)) as z:
            m=json.loads(z.read('manifest.json'))
            assert m['kind']=='auxiliary' and not m['production_authorized']
            assert m['row_counts']['MatchingPreflight']==report['source_line_count']
            for name,digest in m['files_sha256'].items():assert sha256(z.read(name)).hexdigest()==digest
            rows=list(csv.DictReader(io.StringIO(z.read('AuxBalance.csv').decode('utf-8-sig')),delimiter=';'))
            assert any(x['party_code']=='0000000001' and x['account_code']=='4411000000' for x in rows)
            assert m['row_counts']['CommercialComparison']==len(report['commercial_comparison']['rows'])
        rr=v.post(reporturl+'/export',headers=H,json=dict(export_req,format='xlsx'));rr.raise_for_status()
        wb=load_workbook(io.BytesIO(rr.content));sh=wb['AuxBalance'];columns={x.value:x.column for x in sh[1]}
        assert all(sh.cell(i,columns['account_code']).data_type=='s' for i in range(2,sh.max_row+1))
        assert any(sh.cell(i,columns['party_code']).value=='0000000001' for i in range(2,sh.max_row+1))
        assert a.get(u2).json()['revision']==req['revision']
        assert a.get(u2+'/account-code-policy').json()['policy']==saved
        assert a.get(url+'/account-code-policy').json()['policy'] is None
        print('PASS actual pilot API, exports, atomic budget approval, historical receipt, independent revision and scoped account code policy', 'PostgreSQL' if pg else 'SQLite')
if __name__=='__main__':main()
