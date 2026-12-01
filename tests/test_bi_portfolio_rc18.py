"""RC18: synthetic two-company portfolio, verified exports, permission boundaries."""
import csv, io, copy, sys, tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_integration_rc7 import setup, H, B
from tests.test_records import row
from backend import collaboration as c
from backend.financial_server import proofs
from sqlalchemy import update
from fastapi.testclient import TestClient
from backend.server import app

BASE=B+'/bi'

def fixture(td):
    db,ids,clients,w1,u1,adm,s=setup(td);a,e,v=[clients[x] for x in ('admin','editor','viewer')]
    # Same local company and row IDs in both isolated workspaces, different values.
    w2=a.post(B+'/admin/workspaces',headers=H,json={'label':'=Société B fictive'}).json()['id'];u2=B+'/workspaces/'+w2
    for n,role in [('editor','editor'),('viewer','viewer')]:a.put(B+'/admin/workspaces/'+w2+'/members',headers=H,json={'user_id':ids[n],'role':role}).raise_for_status()
    s2=copy.deepcopy(s);s2['rows']['core.company'][0]['values']['legal_name']='=Fictive B';s2['rows']['accounting.statement_line'][0]['values']['amount']='2000'
    snap=copy.deepcopy(s2['rows']['accounting.statement_snapshot'][0]);snap['id']='eur-target';snap['values']['revision']=3;s2['rows']['accounting.statement_snapshot'].append(snap)
    for old in s2['rows']['accounting.statement_line'][:2]:
        r=copy.deepcopy(old);r['id']='eur-'+r['id'];r['values'].update(snapshot_id='eur-target',unit='EUR');s2['rows']['accounting.statement_line'].append(r)
    e.put(u2,headers=H,json={'revision':0,'state':s2}).raise_for_status()
    def change_status(url,client,code,ids_to_change,status):
        cur=client.get(url).json();changes=[]
        for r in cur['state']['rows'][code]:
            if r['id'] in ids_to_change:
                r['status']=status;r['version']+=1;changes.append(dict(form_code=code,record=r,expected_revision=cur['row_revisions'][r['id']]))
        r=client.patch(url+'/records',headers=H,json={'base_revision':cur['revision'],'changes':changes});assert r.status_code==200,(status,r.text)
    def approve(url,code,rids):
        for t,stage in [(e,'submitted'),(a,'reviewed'),(a,'approved')]:change_status(url,t,code,rids,stage)
    def report(url,title,currency='MAD',approve_now=True):
        snapshot='eur-target' if currency=='EUR' else 'target';sales='eur-row-a' if currency=='EUR' else 'row-a'
        res=e.post(url+'/financial-reports',headers=H,json=dict(revision=e.get(url).json()['revision'],selections=[dict(snapshot_id=snapshot,mapping={'SALES':sales})],currency=currency,config={'metrics':['SALES','CFO','USR_NEG','USR_ZERO'],'custom':[{'key':'USR_NEG','label':'+Montant négatif fictif','unit':'amount','expr':'-SALES'},{'key':'USR_ZERO','label':'Zéro fictif','unit':'amount','expr':'SALES - SALES'}]},title=title,notes='Données partielles de recette.',anchor_year='fy'));res.raise_for_status();rid=res.json()['report_id']
        if approve_now:approve(url,'reporting.report_snapshot',{rid})
        return rid
    for url in (u1,u2):
        approve(url,'accounting.statement_line',{'row-a','row-b'});approve(url,'accounting.statement_snapshot',{'target'})
    approve(u2,'accounting.statement_line',{'eur-row-a','eur-row-b'});approve(u2,'accounting.statement_snapshot',{'eur-target'})
    r1=report(u1,'Rapport A');r2=report(u2,'=Rapport B');draft=report(u1,'Brouillon',approve_now=False)
    return db,ids,clients,(w1,w2),(u1,u2),[dict(workspace_id=w1,report_id=r1,snapshot_id='target'),dict(workspace_id=w2,report_id=r2,snapshot_id='target')],draft,report

def main():
  from backend.bi_portfolio import csv_cell
  assert csv_cell('\u00a0=1')=="'\u00a0=1" and csv_cell('\u200b@A1')=="'\u200b@A1" and csv_cell(-2)=='-2'
  with tempfile.TemporaryDirectory() as td:
    db,ids,cl,(w1,w2),(u1,u2),sel,draft,report=fixture(td);a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')]
    def post(client,path,b,status=200):
        r=client.post(BASE+path,headers=H,json=b);assert r.status_code==status,(r.status_code,r.text[:500],status);return r
    assert {x['id'] for x in v.get(BASE+'/workspaces').json()}=={w1,w2}
    assert o.get(BASE+'/workspaces').json()==[] and o.get(BASE+'/workspaces/'+w1+'/reports').status_code==404
    assert TestClient(app).get(BASE+'/workspaces').status_code==401
    catalog=v.get(BASE+'/workspaces/'+w1+'/reports').json();assert catalog['total']==1 and catalog['reports'][0]['report_id']==sel[0]['report_id']
    assert v.get(BASE+'/workspaces/'+w1+'/reports',params={'limit':51}).status_code==422
    assert v.get(BASE+'/workspaces/'+w1+'/reports',params={'offset':1}).json()['reports']==[]
    d=post(v,'/compare',{'selections':sel}).json();assert d['workspace_count']==2 and d['fact_count']==8 and d['comparable_candidates']==1
    facts=d['facts'];assert len({f['fact_id'] for f in facts})==8 and {f['value'] for f in facts if f['kpi_code']=='SALES'}=={1000,2000}
    assert all(f['value'] is None for f in facts if f['kpi_code']=='CFO') and all(f['report_partial'] and f['has_reserves'] for f in facts)
    assert {f['value'] for f in facts if f['kpi_code']=='USR_NEG'}=={-1000,-2000} and all(f['candidate_comparison_key'] is None for f in facts if f['kind']=='custom')
    assert post(v,'/compare',{'selections':sel[::-1]}).json()['dataset_digest']==d['dataset_digest']
    assert all(v.get(u).json()['revision']==next(f['workspace_revision'] for f in facts if f['workspace_id']==w) for u,w in [(u1,w1),(u2,w2)])
    b={'selections':sel,'expected_digest':d['dataset_digest']};export=post(v,'/export',b);assert export.headers['content-type'].startswith('text/csv') and 'attachment' in export.headers['content-disposition']
    rows=list(csv.DictReader(io.StringIO(export.content.decode('utf-8-sig')),delimiter=';'));assert len(rows)==8 and {r['dataset_digest'] for r in rows}=={d['dataset_digest']};assert all(r['value']=='' for r in rows if r['kpi_code']=='CFO');assert {r['value'] for r in rows if r['kpi_code']=='USR_NEG'}=={'-1000','-2000'};assert all(r['report_title'].startswith("'=") and r['company_label'].startswith("'=") for r in rows if r['workspace_id']==w2)
    assert all(float(r['value'])==0 for r in rows if r['kpi_code']=='USR_ZERO');assert 'SECRET' not in export.text and 'Données partielles de recette' not in export.text
    post(v,'/compare',{'selections':[sel[0],sel[0]]},422);post(v,'/compare',{'selections':[{**sel[0],'report_id':draft}]},409);post(v,'/compare',{'selections':[{**sel[0],'snapshot_id':'hidden'}]},422)
    post(v,'/compare',{'selections':[sel[0],{**sel[1],'report_id':sel[0]['report_id']}]},404);post(o,'/compare',{'selections':sel},404);post(v,'/export',{**b,'expected_digest':'0'*64},409)
    assert v.post(BASE+'/compare',json={'selections':sel}).status_code==403
    # Different currency is isolated even with the same dates and KPI codes.
    eur=report(u2,'Rapport EUR fictif','EUR');other=[sel[0],{**sel[1],'report_id':eur,'snapshot_id':'eur-target'}];assert post(v,'/compare',{'selections':other}).json()['comparable_candidates']==0
    # Any revision change invalidates export, including unrelated edits.
    cur=a.get(u1).json();state=cur['state'];state['rows']['core.establishment']=[row('bi-site',{'code':'BI','name':'Fictif'},'co','')];e.put(u1,headers=H,json={'revision':cur['revision'],'state':state}).raise_for_status()
    post(v,'/export',b,409);fresh=post(v,'/compare',{'selections':sel}).json();assert fresh['dataset_digest']!=d['dataset_digest']
    # Filtered user never receives even a partially authorized portfolio.
    a.put(B+'/admin/workspaces/'+w2+'/members/'+ids['viewer']+'/read-policy',headers=H,json={'mode':'filtered','approved_only':True,'forms':{'accounting.statement_line':['amount']}}).raise_for_status();assert v.get(BASE+'/workspaces/'+w2+'/reports').status_code==403;assert {x['id'] for x in v.get(BASE+'/workspaces').json()}=={w1};post(v,'/compare',{'selections':sel},403);post(v,'/export',{'selections':sel,'expected_digest':fresh['dataset_digest']},403)
    # Stale sources on approved capture (company metadata is part of digest).
    cur=a.get(u1).json();state=cur['state'];state['rows']['core.company'][0]['values']['legal_name']='Société A modifiée';e.put(u1,headers=H,json={'revision':cur['revision'],'state':state}).raise_for_status();post(e,'/compare',{'selections':sel},409)
    with c.engine().begin() as conn:conn.execute(update(proofs).where(proofs.c.workspace_id==w2,proofs.c.report_id==sel[1]['report_id']).values(payload_sha256='0'*64))
    post(e,'/compare',{'selections':[sel[1]]},409)
    print('PASS RC18: two-company verified portfolio, scoped selection, unique fact keys, exact null/zero and negative numeric export, currency isolation, digest revalidation, stale/tampered report denial, filtered/outsider denial and no data writes.')
if __name__=='__main__':main()
