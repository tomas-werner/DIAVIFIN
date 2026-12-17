"""RC3 recipe: actual server recomputation, immutable proof, freshness and workflow."""
import copy,json,os,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from backend.server import app
from backend import collaboration as c
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'};BASE='/api/collab';REPORT='reporting.report_snapshot'
with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'rc3.sqlite3')
    c.create_account('rc-admin','Reviewer','Synthetic-test-1!',True)
    editor=c.create_account('rc-editor','Editor','Synthetic-test-2!')
    reader=c.create_account('rc-reader','Reader','Synthetic-test-3!')
    c.create_account('rc-outside','Outside','Synthetic-test-4!')
    def login(name,pw):
        x=TestClient(app);x.post(BASE+'/login',headers=H,json={'login':name,'password':pw}).raise_for_status();return x
    a,e,v,o=[login('rc-'+n,'Synthetic-test-'+str(i)+'!') for i,n in enumerate(['admin','editor','reader','outside'],1)]
    wid=a.post(BASE+'/admin/workspaces',headers=H,json={'label':'RC3 synthetic'}).json()['id'];url=BASE+'/workspaces/'+wid
    for uid,role in [(editor,'editor'),(reader,'viewer')]:a.put(BASE+'/admin/workspaces/'+wid+'/members',headers=H,json={'user_id':uid,'role':role}).raise_for_status()
    def rr(rid,values,year='fy'):return row(rid,values,'co',year)
    def line(rid,key,typ,side,amount):return rr(rid,dict(snapshot_id='s',statement_type=typ,line_code='DF_'+key,line_label=key,side=side,unit='MAD',amount=str(amount)))
    s=c.empty_state();s['rows']={'core.company':[row('co',dict(code='CO',legal_name='Synthetic',currency_code='MAD'))],'core.fiscal_year':[rr('fy',dict(label='2025',start_date='2025-01-01',end_date='2025-12-31'),'')],'core.period':[rr('p',dict(fiscal_year_id='fy',period_type='year',label='2025',start_date='2025-01-01',end_date='2025-12-31'))],'accounting.statement_snapshot':[rr('s',dict(period_id='p',label='Situation',revision=1))],'accounting.statement_line':[line('sales','SALES','income_statement','income',1000),line('net','NET_PUB','income_statement','other',125),line('assets','ASSETS','balance_sheet','asset',800),line('liabs','LIABS','balance_sheet','liability',800)]}
    e.put(url,headers=H,json={'revision':0,'state':s}).raise_for_status()
    def latest():return a.get(url).json()
    def request():return dict(revision=latest()['revision'],selections=[dict(snapshot_id='s',mapping={})],currency='MAD',config=dict(metrics=['SALES','MARGIN_NET','CFO','CHK_BALANCE','USR_MARGE'],custom=[dict(key='USR_MARGE',label='Marge perso',unit='%',expr='NET_PUB / SALES * 100')]),title='RC3 synthetic',notes='Analyse partielle : flux et rubriques non disponibles.',anchor_year='fy')
    def post(t,suffix,body,expected=200):
        r=t.post(url+suffix,headers=H,json=body);assert r.status_code==expected,(r.status_code,r.text,expected);return r.json()
    def patch(t,rows,expected=200):
        cur=latest();changes=[dict(form_code=code,record=r,expected_revision=cur['row_revisions'].get(r['id'])) for code,r in rows];r=t.patch(url+'/records',headers=H,json=dict(base_revision=cur['revision'],changes=changes));assert r.status_code==expected,(r.status_code,r.text,expected);return r.json()
    def getrow(code,rid):return next(r for r in latest()['state']['rows'][code] if r['id']==rid)
    def status(t,code,rids,state,expected=200):
        changes=[]
        for rid in rids:
            r=getrow(code,rid);r['status']=state;r['version']+=1;changes.append((code,r))
        return patch(t,changes,expected)
    def dep(rid):return v.get(url+'/financial-reports/'+rid+'/dependency').json()
    p=post(v,'/financial-calculation',request());facts={f['key']:f for f in p['payload']['facts']}
    assert facts['SALES']['value']==1000 and facts['MARGIN_NET']['value']==12.5 and facts['USR_MARGE']['value']==12.5 and facts['CHK_BALANCE']['value']==0
    assert facts['CFO']['state']=='missing' and facts['CFO']['value'] is None
    assert len(p['diagnostics'][0]['checks'])==12 and p['counts'][0]['total']==104
    assert latest()['revision']==request()['revision']
    post(o,'/financial-calculation',request(),404);post(v,'/financial-reports',request(),403)
    bad=request();bad['selections'][0]['snapshot_id']='outside';post(e,'/financial-calculation',bad,422)
    bad=request();bad['config']['custom'][0]['expr']='process.exit(0)';post(e,'/financial-calculation',bad,422)
    bad=request();bad['revision']-=1;post(e,'/financial-reports',bad,409)
    bad=request();bad['selections'][0]['mapping']={'UNKNOWN':'sales'};post(e,'/financial-calculation',bad,422)
    created=post(e,'/financial-reports',request());rid=created['report_id'];r=getrow(REPORT,rid);frozen=json.loads(r['values']['frozen_payload']);assert frozen['server_calculation']['source_digest']==p['proof']['source_digest'];assert dep(rid)['state']=='current'
    # A client cannot introduce the same marker on a fabricated capture, even if source manifest matches.
    fake=copy.deepcopy(r);fake['id']='forged';fake['values']['revision']=2;payload=json.loads(fake['values']['frozen_payload']);payload['capture_id']='forged';payload['facts'][0]['value']=999999
    for f in payload['facts']:f['id']=f['id'].replace(rid,'forged',1)
    for l in payload['lineage']:l['fact_id']=l['fact_id'].replace(rid,'forged',1)
    fake['values']['frozen_payload']=json.dumps(payload);patch(e,[(REPORT,fake)],422)
    # Unrelated changes do not stale the report. Source changes do, without rewriting the capture.
    patch(e,[('core.establishment',rr('site',dict(code='SITE',name='Synthetic site'),'') )]);assert dep(rid)['state']=='current'
    r2=getrow('accounting.statement_line','sales');r2['values']['amount']='2000';r2['version']+=1;patch(e,[('accounting.statement_line',r2)]);assert dep(rid)['state']=='stale';assert json.loads(getrow(REPORT,rid)['values']['frozen_payload'])==frozen
    status(e,REPORT,[rid],'submitted',409)
    # New capture of a draft can be submitted and reviewed but cannot be approved.
    draft_id=post(e,'/financial-reports',request())['report_id'];status(e,REPORT,[draft_id],'submitted');status(e,REPORT,[draft_id],'reviewed',403);status(a,REPORT,[draft_id],'reviewed');status(a,REPORT,[draft_id],'approved',422)
    # Approve the actual sources through a separate user before a fresh capture.
    for code,rids in [('accounting.statement_line',['sales','net','assets','liabs']),('accounting.statement_snapshot',['s'])]:
        status(e,code,rids,'submitted');status(a,code,rids,'reviewed');status(a,code,rids,'approved')
    no_notes=request();no_notes['notes']='';rid_no_notes=post(e,'/financial-reports',no_notes)['report_id'];status(e,REPORT,[rid_no_notes],'submitted');status(a,REPORT,[rid_no_notes],'reviewed');status(a,REPORT,[rid_no_notes],'approved',422)
    rid2=post(e,'/financial-reports',request())['report_id'];assert dep(rid2)['source_approved'];status(e,REPORT,[rid2],'submitted');status(a,REPORT,[rid2],'reviewed');status(a,REPORT,[rid2],'approved');assert getrow(REPORT,rid2)['status']=='approved';assert dep(draft_id)['state']=='stale'
    assert o.get(url+'/financial-reports/'+rid2+'/dependency').status_code==404
    # New exercise: an approved but imbalanced statement is still blocked.
    cur=latest();state=cur['state'];state['rows']['core.fiscal_year'].append(rr('fy26',dict(label='2026',start_date='2026-01-01',end_date='2026-12-31'),''));state['rows']['core.period'].append(rr('p26',dict(fiscal_year_id='fy26',period_type='year',label='2026',start_date='2026-01-01',end_date='2026-12-31'),'fy26'));state['rows']['accounting.statement_snapshot'].append(rr('s26',dict(period_id='p26',label='Situation 2026',revision=1),'fy26'))
    for key,side,amount in [('ASSETS','asset',800),('LIABS','liability',790)]:state['rows']['accounting.statement_line'].append(rr('bad-'+key,dict(snapshot_id='s26',statement_type='balance_sheet',line_code='DF_'+key,line_label=key,side=side,unit='MAD',amount=str(amount)),'fy26'))
    e.put(url,headers=H,json=dict(revision=cur['revision'],state=state)).raise_for_status()
    for code,rids in [('accounting.statement_line',['bad-ASSETS','bad-LIABS']),('accounting.statement_snapshot',['s26'])]:
        status(e,code,rids,'submitted');status(a,code,rids,'reviewed');status(a,code,rids,'approved')
    b=request();b['selections']=[dict(snapshot_id='s26')];b['anchor_year']='fy26';b['config']=dict(metrics=['CHK_BALANCE'],custom=[])
    badid=post(e,'/financial-reports',b)['report_id'];assert dep(badid)['blocking_checks'][0]['key']=='CHK_BALANCE';status(e,REPORT,[badid],'submitted');status(a,REPORT,[badid],'reviewed');status(a,REPORT,[badid],'approved',422)
    # Persist receipts and restore a copy. A changed receipt is detected even if all SQL rows agree.
    from backend.restore_copy import restore_copy
    from sqlalchemy import update
    from backend.financial_server import proofs
    candidate=Path(td)/'restore.sqlite3';rr=restore_copy(Path(td)/'rc3.sqlite3',candidate);assert rr['financial_proofs_verified']>=4
    # A real but unrelated user cannot authenticate another user's capture.
    original=dep(rid2)
    assert original['state']!='legacy'
    with c.engine().begin() as conn:
        assert conn.execute(update(proofs).where(proofs.c.report_id==rid2).values(actor_id=reader)).rowcount==1
    assert dep(rid2)['state']=='legacy', 'Mismatched receipt author accepted'
    try:
        restore_copy(Path(td)/'rc3.sqlite3',Path(td)/'wrong-actor.sqlite3')
    except ValueError as exc:
        assert 'auteur' in str(exc) and reader not in str(exc)
    else:
        raise AssertionError('Receipt author mismatch accepted on restore')
    assert not (Path(td)/'wrong-actor.sqlite3').exists()
    with c.engine().begin() as conn:
        conn.execute(update(proofs).where(proofs.c.report_id==rid2).values(actor_id=editor))
    assert dep(rid2)==original
    print('PASS: receipt author matched to original creation, independent of later approvals')
    with c.engine().begin() as conn:conn.execute(update(proofs).where(proofs.c.report_id==rid2).values(payload_sha256='0'*64))
    assert dep(rid2)['state']=='legacy'
    try:restore_copy(Path(td)/'rc3.sqlite3',Path(td)/'tampered.sqlite3');raise AssertionError('Receipt alteration accepted')
    except ValueError as exc:assert 'Preuve financière incohérente' in str(exc)
    print('PASS RC3: server FI/custom KPI, missing values, access, stale revision, forged proof refused, unrelated edit stable, changed source stale, immutable capture, independent workflow and approved sources.')
