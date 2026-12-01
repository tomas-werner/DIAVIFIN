"""Synthetic neutral adapter workflow and adversarial checks."""
import tempfile,sys,copy,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_integration_rc7 import setup,H,grant
from backend.restore_copy import restore_copy
from tests.test_real_estate_rc19 import fixture
from tests.test_closing_review_rc274 import setup_closing

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,_=setup(td);a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];base=url+'/external-adapter'
    def raw():return a.get(url).json()
    def rev():return raw()['revision']
    def req(t,path,b,status=200):
        r=t.post(base+path,headers=H,json=b);assert r.status_code==status,(r.status_code,r.text);return r.json()
    def event(**kw):return dict(system='avialux',dossier='AV-DEMO',event_id='E-1',entity='accounting.account',external_id='ACC-1',external_version=1,local_id='cash',fields={'code':'5141','name':'Banque'},evidence='Export fictif independant',**{})|kw
    def send(ev=None,t=e,status=200,**kw):return req(t,'/events',dict(revision=rev(),year_id='fy',event=ev or event())|kw,status)
    def decision(x,choice='attest_match',t=a,status=200,**kw):return req(t,'/reviews',dict(revision=rev(),event_id=x['id'],event_sha256=x['sha256'],decision=choice,evidence='Controle independant fictif',confirm_independent=True)|kw,status)
    assert o.get(base).status_code==404 and v.get(base).status_code==403
    send(t=v,status=403);send(t=o,status=404);send(event(fields={'code':'5141'}),status=422);send(event(fields={'code':'5141','name':'Banque','evil':'foo'}),status=422);send(event(local_id='nope'),status=422);send(year_id='unknown',status=422)
    before=raw()['state']['rows']['accounting.account'];first=send();assert not first['business_write'] and not first['native_transfer'];r=rev();again=send();assert again['replayed'] and again['id']==first['id'] and rev()==r
    send(event(fields={'code':'5141','name':'Autre'}),status=409);send(event(event_id='E-2',external_version=2),status=409)
    decision(first,t=e,status=403);decision(first,event_sha256='0'*64,status=409);decision(first,confirm_independent=False,status=403);decision(first);decision(first,status=409)
    send(event(event_id='E-2',external_version=1),status=409);send(event(event_id='E-2',external_version=2,local_id='sales'),status=409);send(event(event_id='E-3',external_id='OTHER'),status=409);send(event(event_id='E-4',dossier='OTHER'),status=409)
    conflict=send(event(event_id='E-2',external_version=2,fields={'code':'5141','name':'Divergent'}));assert next(x for x in e.get(base).json()['events'] if x['id']==conflict['id'])['state']=='conflict';decision(conflict,status=409);decision(conflict,'reject');assert before==raw()['state']['rows']['accounting.account']
    third=send(event(event_id='E-3',external_version=3));s=raw();s['state']['rows']['accounting.account'][0]['values']['name']='Banque modifiee';a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status()
    assert not next(x for x in e.get(base).json()['events'] if x['id']==third['id'])['fresh'];decision(third,status=409);decision(third,'reject')
    assert next(x for x in e.get(base).json()['events'] if x['id']==first['id'])['state']=='attest_match'
    s=raw();row=next(r for r in s['state']['rows']['imports.batch'] if r['id']==first['id']);row['values']['target_code']='other';assert a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).status_code==422
    s=raw();row=copy.deepcopy(next(r for r in s['state']['rows']['imports.batch'] if r['id']==first['id']));row['id']='forged';s['state']['rows']['imports.batch'].append(row);assert a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).status_code==403
    # Same actor reviewer is not independent.
    self_event=send(event(system='sage',dossier='SAGE-FICTIF',event_id='S1',external_id='SACC',fields={'code':'5141','name':'Banque modifiee'}),t=a);decision(self_event,status=403)
    assert restore_copy(db,Path(td)/'adapter-copy.sqlite3')['status']=='verified_isolated_candidate'
    grant(a,adm,ids['editor']);assert e.get(base).status_code==403
    print('PASS RC28.3: strict envelope, scope, replay, version conflicts, one-to-one mapping, independent review, drift, immutable receipts, restoration, permissions.')
def test_business():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm=fixture(td);a,e=cl['admin'],cl['editor'];base=url+'/external-adapter'
    def recv(obj,local,external,version=1):
        raw=a.get(url).json();r=next(r for r in raw['state']['rows'][obj] if r['id']==local)
        from backend.external_adapter import FIELDS
        fields={k:None if r['values'].get(k) is None else str(r['values'][k]) for k in FIELDS[obj]}
        if obj=='treasury.payment':fields['amount']='900.0000'
        ev=dict(system='avialux',dossier='AV-DEMO',event_id=external,entity=obj,external_id=external,external_version=version,local_id=local,fields=fields,evidence='Export fictif')
        response=e.post(base+'/events',headers=H,json={'revision':raw['revision'],'year_id':'fy','event':ev});response.raise_for_status();rid=response.json()['id'];d=next(x for x in e.get(base).json()['events'] if x['id']==rid);assert d['differences']==[],d
    recv('treasury.payment','pay-a','PAY-1');recv('sector.property_unit','u1','UNIT-1');recv('operations.invoice','inv-a','INV-1');recv('operations.party','cust','PARTY-1')
    print('PASS RC28.3 business: explicit payment decimals, property title, invoice header and party references.')
def test_sage_dossier():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,ac,add,approve,post,update,state,rev=setup_closing(td);a,e=cl['admin'],cl['editor'];base=url+'/external-adapter';sx=url+'/sage-exchange'
    d=e.get(sx).json()['candidates'][0];acc=d['accounts'][0];r=next(x for x in state()['state']['rows']['accounting.account'] if x['id']==acc['id'])
    ev=dict(system='sage',dossier='SAGE-A',event_id='S1',entity='accounting.account',external_id='SA1',external_version=1,local_id=acc['id'],fields={k:r['values'][k] for k in ('code','name')},evidence='Export fictif')
    post(e,base+'/events',dict(revision=rev(),year_id='fy',event=ev));b=dict(revision=rev(),year_id=d['year_id'],target_dossier='SAGE-B',mapping_reference='Plan fictif',entry_ids=[d['id']],accounts=[dict(source_id=x['id'],external_code=x['code']) for x in d['accounts']],journals=[dict(source_id=d['journal_id'],external_code=d['journal_code'])],confirm_checked_no_duplicate=True)
    post(e,sx+'/preview',b,409)
    b['target_dossier']='SAGE-A';preview=post(e,sx+'/preview',b);post(e,sx+'/packages',{**b,'preview_sha256':preview['sha256']})
    print('PASS RC28.3 Sage: external dossier consistency with RC28.1; no native transmission.')
if __name__=='__main__':
    from backend import collaboration as c
    for test in (main,test_business,test_sage_dossier):
        if c._engine is not None:c._engine.dispose();c._engine=None
        test()
