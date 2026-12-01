"""Synthetic CGNC profile, explicit plan, no overwrite, framework gates and restoration."""
import os,tempfile,sys,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_statement_builder_rc15 import fixture
from tests.test_business_integration_rc7 import H
from backend.restore_copy import restore_copy
from backend import collaboration as c

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm=fixture(td);a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];base=url+'/accounting-reference';stat=url+'/statement-builder';ledger=url+'/accounting-ledger'
    def rev():return a.get(url).json()['revision']
    def post(path,b,who=a,status=200):
        r=who.post(path,headers=H,json=b);assert r.status_code==status,(path,r.status_code,r.text);return r.json()
    def profile(standard='CGNC',**kw):return dict(revision=rev(),year_id='fy',standard=standard,valid_from='2026-01-01',valid_until='2026-12-31',source_reference='Document fictif CGNC',confirm_documented=True,**kw)
    opts=a.get(base).json();assert opts['default_framework']=='CGNC' and len(opts['frameworks'])==17
    raw=a.get(url).json()
    for r in raw['state']['rows']['accounting.account']:r['values']['account_class']=r['values']['code'][0]
    a.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).raise_for_status()
    sector=post(base+'/profiles',profile('PCEC'))['id']
    header='code;name;nature;expected_side;parent_code\n';csv=header+'25;Collectif fictif;asset;debit;\n2510;Compte fictif;asset;debit;25\n9001;Analytique fictif;other;mixed;\n'
    def body(pid,txt=csv):return dict(revision=rev(),profile_id=pid,source_reference='Plan fictif v1',csv_text=txt,confirm_documented=True)
    post(base+'/chart-preview',body(sector),status=422)
    post(stat+'/mapping',dict(revision=rev(),snapshot_id='bal',assignments=[]),status=422)
    maps=[{'account_id':i,'bucket':k,'justification':'Document fictif'} for i,k in [('cash','CASH_A'),('sales','PROD_SALES'),('capital','EQUITY_BASE'),('personnel','PERSONNEL')]]
    pid=post(base+'/profiles',profile(mappings=maps))['id']
    post(base+'/chart-preview',body(pid),e,403);post(base+'/chart-preview',body(pid),v,403);post(base+'/chart-preview',body(pid),o,404)
    for bad in (header+'2510;x;asset;debit;25\n2510;y;asset;debit;25', header+'2510;x;asset;debit;99\n'):
        post(base+'/chart-preview',body(pid,bad),status=422)
    assert not post(base+'/chart-preview',body(pid,header+'2510;x;asset;debit;25\n'))['eligible']
    b=body(pid);p=post(base+'/chart-preview',b);assert p['eligible'] and p['counts']['create']==3,p
    post(base+'/chart-commit',{**b,'preview_sha256':'0'*64},status=409)
    saved=post(base+'/chart-commit',{**b,'preview_sha256':p['preview_sha256']});assert saved['created']==3
    post(base+'/chart-commit',{**b,'preview_sha256':p['preview_sha256']},status=409)
    assert post(base+'/chart-preview',body(pid))['counts']=={'create':0,'match':3,'conflict':0}
    q=post(base+'/chart-preview',body(pid,csv.replace('Compte fictif','Compte divergent')));assert not q['eligible'] and q['counts']['conflict']==1
    opts=a.get(base).json();m={r['code']:r for r in opts['accounts']};assert m['2510']['parent_id']==m['25']['id'] and not m['25']['leaf']
    raw=a.get(url).json();receipt=next(x for x in raw['state']['rows']['imports.batch'] if x['id']==saved['id']);receipt['values']['target_code']='other';assert a.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).status_code==409
    hand=post(base+'/mapping',dict(revision=rev(),profile_id=pid,snapshot_id='bal',confirm_mapping=True));req=dict(revision=rev(),snapshot_id='bal',mapping_version=hand['mapping_version'],confirm_complete=True,confirm_preclosing=True)
    assert post(stat+'/preview',req)['eligible'];post(stat+'/mapping',dict(revision=rev(),snapshot_id='bal',assignments=[{'account_id':x['account_id'],'bucket':x['bucket']} for x in maps]),status=409)
    new=post(base+'/profiles',profile(mappings=maps))['id'];post(stat+'/preview',{**req,'revision':rev()},status=409);post(base+'/chart-preview',body(pid),status=409)
    if not os.environ.get('DIAVIFIN_TEST_DATABASE_URL'):
        restore_copy(db,Path(td)/'chart-copy.sqlite3')
    else:print('SKIP SQLite-only restoration in PostgreSQL profile')
    print('PASS RC31.3: CGNC default, sector block, controlled additive chart, hierarchy, conflicts, stale version, protected receipt, independent restore.')
if __name__=='__main__':main()
