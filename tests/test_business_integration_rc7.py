"""Synthetic RC7 API recipe, no production records."""
import os,sys,copy,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from sqlalchemy import select,func
from sqlalchemy.engine import make_url
from backend.server import app
from backend import collaboration as c
from backend.read_access import EDIT_FIELDS
from backend.accounting_review import analyze
from backend.restore_copy import restore_copy
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'}; B='/api/collab'; PW='Synthetic-rc7-only-1!'
def setup(td):
    db=Path(td)/'rc7.sqlite3';pg=os.environ.get('DIAVIFIN_TEST_DATABASE_URL')
    if pg:
        u=make_url(pg);assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1' and u.drivername=='postgresql+psycopg' and (u.database or '').startswith('diavifin_test_')
    os.environ['DIAVIFIN_DATABASE_URL']=pg or 'sqlite:///'+str(db)
    with c.engine().connect() as conn:assert conn.execute(select(func.count()).select_from(c.users)).scalar_one()==0
    ids={n:c.create_account('rc7-'+n,'Synthetic '+n,PW,n=='admin') for n in ('admin','editor','other','viewer','outside')};clients={}
    for n in ids:
        t=TestClient(app);t.post(B+'/login',headers=H,json={'login':'rc7-'+n,'password':PW}).raise_for_status();clients[n]=t
    a=clients['admin'];wid=a.post(B+'/admin/workspaces',headers=H,json={'label':'Societe DEMO 2026'}).json()['id'];url=B+'/workspaces/'+wid;adm=B+'/admin/workspaces/'+wid
    for n in ('editor','other','viewer'):a.put(adm+'/members',headers=H,json={'user_id':ids[n],'role':'viewer' if n=='viewer' else 'editor'}).raise_for_status()
    def r(rid,v,period=True):return row(rid,v,'co','fy' if period else '')
    def line(rid,snap,code,label,amount):return r(rid,{'snapshot_id':snap,'statement_type':'income_statement','line_code':code,'line_label':label,'side':'income','unit':'MAD','amount':amount,'comment':'SECRET-HIDDEN-COMMENT'})
    def bal(rid,aid,de,cr):return r(rid,{'snapshot_id':'bal','account_id':aid,'opening_debit':'0','opening_credit':'0','movement_debit':de,'movement_credit':cr,'closing_debit':de,'closing_credit':cr})
    def entry(rid,num,posting):return r(rid,{'period_id':'period','journal_id':'journal','entry_number':num,'accounting_date':'2026-02-01','posting_state':posting})
    def jl(rid,eid,aid,num,de,cr):return r(rid,{'entry_id':eid,'account_id':aid,'line_number':num,'debit':de,'credit':cr})
    s=c.empty_state();s['rows']={
      'core.company':[row('co',{'code':'DEMO','legal_name':'Synthetic','currency_code':'MAD','capital':'SECRET-CAPITAL'})],
      'core.fiscal_year':[r('fy',{'label':'2026','start_date':'2026-01-01','end_date':'2026-12-31'},False)],
      'core.period':[r('period',{'fiscal_year_id':'fy','period_type':'year','label':'2026','start_date':'2026-01-01','end_date':'2026-12-31'})],
      'accounting.account':[r('cash',{'code':'5141','name':'Banque'},False),r('sales',{'code':'7111','name':'Ventes'},False)],
      'accounting.journal':[r('journal',{'code':'BQ','name':'Banque'},False)],
      'accounting.statement_snapshot':[r('target',{'period_id':'period','label':'CPC recette','revision':1}),r('hidden',{'period_id':'period','label':'SECRET-VERSION','revision':2})],
      'accounting.statement_line':[line('row-a','target','SALES','Chiffre d affaires','1000.00'),line('row-b','target','OTHER','Autres produits','0.00'),line('row-secret','hidden','SALES','SECRET-LINE','999999')],
      'accounting.balance_snapshot':[r('bal',{'period_id':'period','label':'Balance de recette','revision':1})],
      'accounting.balance_line':[bal('bal-cash','cash','1000','0'),bal('bal-sales','sales','0','1000')],
      'accounting.journal_entry':[entry('entry','BQ001','posted'),entry('draft-entry','BQ002','draft')],
      'accounting.journal_line':[jl('jl1','entry','cash',1,'1000','0'),jl('jl2','entry','sales',2,'0','1000'),jl('jl3','draft-entry','cash',1,'99','0')]}
    a.put(url,headers=H,json={'revision':0,'state':s}).raise_for_status()
    return db,ids,clients,wid,url,adm,s

def grant(a,adm,uid,snapshot='target'):
    from backend.write_access import catalog
    family=catalog()[0]['accounting.statement_line']
    a.put(adm+'/members/'+uid+'/write-policy',headers=H,json={'restricted':True,'families':{family:['edit']}}).raise_for_status()
    a.put(adm+'/members/'+uid+'/read-policy',headers=H,json={'mode':'filtered','approved_only':False,'forms':{'accounting.statement_line':sorted(EDIT_FIELDS)},'edit_snapshot':snapshot}).raise_for_status()

def main():
  with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm,s=setup(td);a,e,f,v,o=[clients[n] for n in ('admin','editor','other','viewer','outside')]
    result=a.get(url+'/accounting-review',params={'snapshot_id':'bal'});result.raise_for_status();d=result.json()
    assert d['balance_complete'] and d['balance_gaps']=={'opening':'0','movements':'0','closing':'0'} and d['posted_entries']==1 and d['excluded_entries']==1
    assert {x['result'] for x in d['comparison']}=={'concordant'} and any(x['code']=='JOURNAL_UNBALANCED' for x in d['issues'])
    assert o.get(url+'/accounting-review').status_code==404
    broken=copy.deepcopy(s);broken['rows']['accounting.balance_line'][0]['values']['closing_debit']='900';broken['rows']['accounting.balance_line'][1]['values']['movement_credit']=''
    bd=analyze(broken,'bal');assert bd['balance_gaps']['closing'] is None and not bd['balance_complete'] and {'BALANCE_CLOSING','BALANCE_AMOUNT'}<={x['code'] for x in bd['issues']}
    discrepancy=copy.deepcopy(s);discrepancy['rows']['accounting.journal_line'][0]['values']['debit']='900';discrepancy['rows']['accounting.journal_line'][1]['values']['credit']='900';assert {x['result'] for x in analyze(discrepancy,'bal')['comparison']}=={'ecart'}
    bad=copy.deepcopy(s);bad['rows']['accounting.journal_line'][0]['values']['debit']='900';assert all(x['result']=='non_comparable' for x in analyze(bad,'bal')['comparison'])
    policy={'mode':'filtered','approved_only':False,'forms':{'accounting.statement_line':sorted(EDIT_FIELDS)},'edit_snapshot':'target'};purl=adm+'/members/'+ids['editor']+'/read-policy'
    for b in [dict(policy,approved_only=True),dict(policy,edit_snapshot='missing'),dict(policy,forms={'accounting.statement_line':['amount']})]:assert a.put(purl,headers=H,json=b).status_code==422
    assert a.put(adm+'/members/'+ids['viewer']+'/read-policy',headers=H,json=policy).status_code==422
    grant(a,adm,ids['editor']);grant(a,adm,ids['other'])
    def fetch(t):
        r=t.get(url+'/filtered/records',params={'form_code':'accounting.statement_line'});r.raise_for_status();d=r.json();assert d['total']==2 and 'SECRET' not in r.text and 'record_id' not in r.text;return d
    def upd(t,token,amount,**kw):return t.patch(url+'/filtered/amount',headers=H,json=dict(token=token,amount=amount,**kw))
    first=fetch(e);assert len(first['edit_tokens'])==2 and all(first['edit_tokens']);token=first['edit_tokens'][0];assert e.get(url+'/accounting-review?snapshot_id=bal').status_code==403
    assert e.get(url).status_code==403 and e.get(url+'/records/row-a/history').status_code==403
    assert upd(f,token,'1100').status_code==409 and upd(o,token,'1100').status_code==404
    assert upd(e,token[:20]+('A' if token[20]!='A' else 'B')+token[21:],'1100').status_code==409 and upd(e,token,'1.12345').status_code==422 and upd(e,token,'1100',values={'comment':'bad'}).status_code==422
    r=upd(e,token,'1250.25');r.raise_for_status();assert r.json()=={'ok':True};assert upd(e,token,'1300').status_code==409
    current=a.get(url).json();r=current['state']['rows']['accounting.statement_line'][0];assert r['values']['amount']=='1250.25' and r['values']['comment']=='SECRET-HIDDEN-COMMENT'
    hist=a.get(url+'/records/row-a/history').json();assert hist[0]['actor']=='Synthetic editor'
    token=fetch(e)['edit_tokens'][0];a.put(adm+'/members/'+ids['editor']+'/write-policy',headers=H,json={'restricted':True,'families':{}}).raise_for_status();assert upd(e,token,'1400').status_code==403;assert all(x is None for x in fetch(e)['edit_tokens'])
    grant(a,adm,ids['editor']);token=fetch(e)['edit_tokens'][0]
    current=a.get(url).json();parent=current['state']['rows']['accounting.statement_snapshot'][0];parent['status']='submitted';a.patch(url+'/records',headers=H,json={'base_revision':current['revision'],'changes':[{'form_code':'accounting.statement_snapshot','record':parent,'expected_revision':current['row_revisions']['target']}]}).raise_for_status()
    assert upd(e,token,'1500').status_code==403 and all(x is None for x in fetch(e)['edit_tokens'])
    if not os.environ.get('DIAVIFIN_TEST_DATABASE_URL'):assert restore_copy(db,Path(td)/'copy.sqlite3')['read_policies_verified']==2
    print('PASS RC7: balance/journal comparison, missing amounts, discrepancy, filtered edit scope, token tampering, wrong user, replay, revocation, locked parent, restore.')
if __name__=='__main__':main()
