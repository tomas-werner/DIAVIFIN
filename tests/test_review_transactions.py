"""RC1 group and risk controls on synthetic records and the actual pilot API."""
import copy, os, sys, tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from backend import collaboration as c
from backend.server import app
from tests.test_records import row
from backend.review_controls import PACK,ELIM,risk_summary,group
H={'X-DIAVIFIN-Request':'workspace'}

def run():
 with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'review.sqlite3')
    c.create_account('review-admin','Admin','Synthetic-test-1!',True)
    eid=c.create_account('review-editor','Editor','Synthetic-test-2!')
    vid=c.create_account('review-viewer','Viewer','Synthetic-test-3!')
    c.create_account('review-other','Other','Synthetic-test-4!')
    admin,editor,viewer,other=[TestClient(app) for _ in range(4)]
    for t,n,i in [(admin,'admin',1),(editor,'editor',2),(viewer,'viewer',3),(other,'other',4)]:t.post('/api/collab/login',headers=H,json={'login':'review-'+n,'password':f'Synthetic-test-{i}!'}).raise_for_status()
    wid=admin.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic review'}).json()['id'];url='/api/collab/workspaces/'+wid
    for u,role in [(eid,'editor'),(vid,'viewer')]:admin.put('/api/collab/admin/workspaces/'+wid+'/members',headers=H,json={'user_id':u,'role':role}).raise_for_status()
    rr=lambda rid,v,y='fy':row(rid,v,'co',y)
    state=c.empty_state();state['rows']={'core.company':[row('co',dict(code='C',legal_name='Fictive',currency_code='MAD'))],'core.fiscal_year':[rr('fy',dict(label='2026',start_date='2026-01-01',end_date='2026-12-31'),'')],'core.period':[rr('p',dict(fiscal_year_id='fy',period_type='year',label='2026',start_date='2026-01-01',end_date='2026-12-31'))]}
    editor.put(url,headers=H,json={'revision':0,'state':state}).raise_for_status()
    def patch(t,changes,expected=200):
        live=admin.get(url).json();r=t.patch(url+'/records',headers=H,json={'base_revision':live['revision'],'changes':[{'form_code':code,'record':record,'expected_revision':live['row_revisions'].get(record['id'])} for code,record in changes]});assert r.status_code==expected,(expected,r.status_code,r.text);return r
    def update(r,**kw):
        out=copy.deepcopy(r);out['values'].update(kw);return out
    base=dict(period_id='p',group_code='G',currency_code='MAD',source_reference='Liasse V1',assets='1000',liabilities='600',equity='400',revenue='500',expenses='400',internal_receivables='200',internal_payables='100',internal_revenue='150',internal_expenses='100')
    a=rr('a',dict(base,entity_code='A',entity_label='Alpha'));b=rr('b',dict(base,entity_code='B',entity_label='Beta'))
    patch(editor,[(PACK,update(a,equity='399'))],422);patch(editor,[(PACK,update(a,currency_code='EUR'))],422)
    patch(viewer,[(PACK,a)],403);patch(editor,[(PACK,a),(PACK,b)])
    dup=copy.deepcopy(a);dup['id']='a2';patch(editor,[(PACK,dup)],422)
    e=rr('elim',dict(period_id='p',group_code='G',reference='R-1',entity_a='A',entity_b='B',kind='balance',amount='100'))
    bad=update(e,amount='101');patch(editor,[(ELIM,bad)],422);patch(editor,[(ELIM,e)])
    dup=copy.deepcopy(e);dup['id']='elim2';patch(editor,[(ELIM,dup)],422)
    i=rr('inc',dict(e['values'],reference='R-2',kind='income',amount='75'));patch(editor,[(ELIM,i)])
    # Lowering a declared internal amount would invalidate an existing elimination.
    patch(editor,[(PACK,update(b,internal_payables='99'))],422)
    deleted=copy.deepcopy(b);deleted['deleted']='2026-11-30';patch(editor,[(PACK,deleted)],422)
    risk=rr('r',dict(period_id='p',code='R1',category='Liquidité',label='Risque fictif',probability='0.8',impact_level='5',residual_probability='0.3',residual_impact_level='3',residual_impact_amount='1000',appetite_threshold='250'))
    patch(editor,[('risk.register',update(risk,probability='1.01'))],422);patch(editor,[('risk.register',update(risk,impact_level='2.5'))],422);patch(editor,[('risk.register',risk)])
    dup=copy.deepcopy(risk);dup['id']='r2';patch(editor,[('risk.register',dup)],422)
    sc=rr('sc',dict(period_id='p',model_code='M1',label='Modèle',methodology='Note manuelle',version_no=1));patch(editor,[('risk.scorecard',sc)])
    c1=rr('crit1',dict(scorecard_id='sc',indicator_code='A',weight='0.6',score_value='80'));c2=rr('crit2',dict(scorecard_id='sc',indicator_code='B',weight='0.4',score_value='40'))
    patch(editor,[('risk.score_criterion',c1),('risk.score_criterion',update(c2,weight='0.5'))],422);patch(editor,[('risk.score_criterion',c1),('risk.score_criterion',c2)])
    ob=rr('ob',dict(tax_code='TVA',regime='Test',frequency='Test',valid_from='2026-01-01'));patch(editor,[('tax.obligation',ob)])
    tr=rr('tr',dict(obligation_id='ob',period_id='p',filing_due_date='2026-11-30',filed_on='2026-11-29'));patch(editor,[('tax.return_header',update(tr,filing_due_date='2026-02-30'))],422);patch(editor,[('tax.return_header',tr)])
    pay=rr('pay',dict(obligation_id='ob',return_id='tr',period_id='p',due_date='2026-11-30',expected_amount='100',paid_amount='40',paid_on='2026-11-28'));patch(editor,[('tax.tax_payment',update(pay,paid_on=''))],422);patch(editor,[('tax.tax_payment',pay)])
    u=url+'/review-summary?year_id=fy&period_id=p&group_code=G';assert other.get(u).status_code==404
    result=viewer.get(u).json();assert result['group']['net']['assets']==19000000 and result['group']['net']['liabilities']==11000000 and result['group']['net']['balance_gap']==0;assert result['group']['net']['revenue']==9250000 and result['group']['net']['result']==2000000
    assert result['risks'][0]['score']==20 and result['risks'][0]['residual']==6 and result['risks'][0]['above_appetite'] is True
    assert viewer.get(url+'/review-summary?year_id=wrong&period_id=p').status_code==422
    assert risk_summary(dict(probability='0',impact_level='1',impact_amount='0'))['exposure']==0
    assert risk_summary({})['score'] is None
    print('PASS RC1 API: permission, scope, balanced packages, duplicate/overallocations, deletion, scoring weight, risk bounds, dates, payment, server recalculation.')
if __name__=='__main__':run()
