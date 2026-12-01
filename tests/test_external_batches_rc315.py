"""RC31.5: atomic neutral batches on synthetic pilot, optional isolated PG."""
import copy,json,os,sys,tempfile
from pathlib import Path
from unittest.mock import patch
from fastapi import HTTPException
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_integration_rc7 import setup,H,grant
from backend import collaboration as c,external_adapter as ea,sage_exchange as sx
from backend.restore_copy import restore_copy

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,_=setup(td);a,e,f,v,o=[cl[x] for x in ('admin','editor','other','viewer','outside')];base=url+'/external-adapter'
    def raw():return a.get(url).json()
    def rev():return raw()['revision']
    def post(t,path,b,status=200):
        r=t.post(base+path,headers=H,json=b);assert r.status_code==status,(r.status_code,r.text);return r.json()
    def event(n,local,code,name,**kw):return dict(system='avialux',dossier='AV-TEST',event_id='E-'+n,entity='accounting.account',external_id='ACC-'+n,external_version=1,local_id=local,fields={'code':code,'name':name},evidence='Fichier de recette independant')|kw
    cash=event('1','cash','5141','Banque');sales=event('2','sales','7111','Autre libelle')
    journal=event('3','journal','BQ','Banque',entity='accounting.journal',external_id='J-1')
    def body(events,**kw):return dict(revision=rev(),year_id='fy',events=events)|kw
    def preview(b,t=e,status=200):return post(t,'/batches/preview',b,status)
    def publish(b,p,t=e,status=200,**kw):return post(t,'/batches',b|{'preview_sha256':p['preview_sha256'],'confirm_receipts':True}|kw,status)
    initial=raw();b=body([cash,sales]);p=preview(b)
    assert p['ready'] and p['counts']=={'blocked':0,'replay':0,'conflict':1,'pending_review':1} and p['rows'][1]['differences']==['name']
    assert raw()==initial and not p['business_write'] and not p['native_transfer']
    preview(b,t=o,status=404);preview(b,t=v,status=403);preview(body([cash],year_id='bad'),status=422)
    preview(body([]),status=422);preview(body([cash]*51),status=422)
    for events in ([cash,cash],[cash,sales|{'event_id':cash['event_id']}],[cash,sales|{'local_id':'cash'}],[cash,sales|{'external_id':cash['external_id']}],[cash,sales|{'system':'sage'}],[cash,sales|{'dossier':'OTHER'}],[cash,sales|{'local_id':'missing'}],[cash,sales|{'fields':{'code':'7111'}}]):
        result=preview(body(events));assert not result['ready'] and result['counts']['blocked'] and result['preview_sha256'] is None
    assert raw()==initial
    publish(b,p,t=f,status=409);publish(b,p,status=409,preview_sha256='0'*64);publish(b,p,status=422,confirm_receipts=False)
    publish(b|{'events':[cash,sales|{'evidence':'Different'}]},p,status=409)
    # Force an error AFTER all data, index and history changes have been staged.
    orig=c.commit_workspace
    def interrupted(*args,**kwargs):
        orig(*args,**kwargs);raise HTTPException(503,'Synthetic interruption before commit')
    with patch.object(c,'commit_workspace',side_effect=interrupted):publish(b,p,status=503)
    assert raw()==initial
    result=publish(b,p);assert result['created']==2 and result['replayed']==0 and result['revision']==b['revision']+1
    assert not result['native_transfer'] and not result['business_write']
    now=raw();assert all(now['state']['rows'][k]==vs for k,vs in initial['state']['rows'].items())
    rr=result['receipts'];records=c.record_map(now['state']);ev,dec,*_=ea.receipts(records);assert len(ev)==2
    assert {m['batch']['position'] for m in ev.values()}=={1,2} and all(m['batch']['sha256']==p['preview_sha256'] and m['batch']['new_count']==2 for m in ev.values())
    # A truncated receipt group is detected even if all remaining hashes are valid.
    incomplete={k:v for k,v in records.items() if k!=rr[0]['id']}
    try:ea.receipts(incomplete);raise AssertionError('Incomplete batch accepted')
    except HTTPException as exc:assert exc.status_code==409
    forged=copy.deepcopy(now);r=copy.deepcopy(forged['state']['rows']['imports.batch'][0]);r['id']='forged';forged['state']['rows']['imports.batch'].append(r)
    assert a.put(url,headers=H,json={'revision':now['revision'],'state':forged['state']}).status_code==403
    publish(b,p,status=409) # stale revision
    replay=body([cash,sales]);rp=preview(replay);assert rp['counts']['replay']==2
    again=publish(replay,rp);assert again['created']==0 and again['replayed']==2 and rev()==replay['revision'] and [x['id'] for x in again['receipts']]==[x['id'] for x in rr]
    assert not preview(body([cash|{'event_id':'OTHER-ID','external_id':'OTHER-ACC'}]))['ready'] # ambiguous pending local binding
    # Mixed replay/new. Receipt positions describe only newly created receipts.
    mix=body([cash,journal]);mp=preview(mix);assert mp['counts']['replay']==1 and mp['counts']['pending_review']==1
    mixed=publish(mix,mp);assert mixed['created']==1 and mixed['replayed']==1 and mixed['revision']==mix['revision']+1
    # Existing review remains the only attestation route.
    def review(r,decision,t=a,status=200):return post(t,'/reviews',dict(revision=rev(),event_id=r['id'],event_sha256=r['sha256'],decision=decision,evidence='Controle independant de recette',confirm_independent=True),status)
    review(rr[0],'attest_match',t=e,status=403);review(rr[1],'attest_match',status=409);review(rr[1],'reject');review(rr[0],'attest_match')
    next_event=cash|{'event_id':'E-1-V2','external_version':2};b2=body([next_event]);p2=preview(b2);assert p2['ready']
    state=raw();state['state']['rows']['accounting.account'][0]['values']['name']='Banque modifiee';a.put(url,headers=H,json={'revision':state['revision'],'state':state['state']}).raise_for_status()
    publish(b2,p2,status=409);b2=body([next_event]);p2=preview(b2);assert p2['counts']['conflict']==1;last=publish(b2,p2);review(last['receipts'][0],'reject')
    # The preview must not leak data after the rights change.
    grant(a,adm,ids['editor']);preview(body([journal]),status=403)
    if not os.environ.get('DIAVIFIN_TEST_DATABASE_URL'):
        assert restore_copy(db,Path(td)/'batch-copy.sqlite3')['status']=='verified_isolated_candidate'
    else:print('SKIP SQLite copy restore in PostgreSQL profile')
    print('PASS RC31.5: preflight without writes, row conflicts, identity isolation, actor/revision/hash, transactional rollback, exact replay, mixed lots, review, immutability, complete groups, restore and revocation.')
if __name__=='__main__':main()
