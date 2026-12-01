"""Synthetic RC32.2E tests; use only temporary workspaces."""
import copy,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_closing_operations_rc275 import setup_ops
from tests.test_opening_continuity_rc322a import setup_locked
from tests.test_business_integration_rc7 import H
from tests.test_records import row
from backend import adjustment_review as ar, annual_close as ac, closing_operations as op, collaboration as c, accounting_ledger as l, statement_builder as s


def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,accounts,approve,post,update,state,rev,journals,result,req=setup_locked(td)
    a=cl['admin'];raw=state();records=c.record_map(raw['state']);lock=next(r for code,r in records.values() if code==ac.BATCH and l.val(r,'target_code')==ac.TARGET);m=ac.receipt(lock)
    assert m['adjustments_sha256']==ar.source_seal(records,'co','fy')
    # A matching six-column post-close balance alone is insufficient when an explicit adjustment is missing.
    t=copy.deepcopy(raw['state']);t['rows'][ac.BATCH]=[r for r in t['rows'][ac.BATCH] if r['id']!=lock['id']]
    x=row('late-adjust',{'period_id':'period','account_id':accounts['6111'],'original_amount':'0','adjusted_amount':'10','delta':'10','reason':'Ajustement fictif','method':ar.METHOD},'co','fy');x['status']='approved'
    t['rows'].setdefault(op.ADJ,[]).append(x);p=ac.plan(t,'co',ac.Preview(revision=0,**m['request']));assert not p['eligible'] and p['adjustment_review']['blocking_count']==1 and all(r['state']=='match' for r in p['rows']) and len(p['issues'])==1,p
    # The new source seal prevents additions to the closed year.
    raw['state']['rows'].setdefault(op.ADJ,[]).append({**x,'status':'draft'})
    r=a.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']});assert r.status_code==409,r.text
    # Historical receipts with the old format remain readable without the new source seal.
    legacy=copy.deepcopy(records);r=legacy[lock['id']][1];old=ac.receipt(r);old.pop('adjustments_sha256');old['sha256']=s.digest({k:v for k,v in old.items() if k!='sha256'});r['values']['mapping']=c.dumps(old);ac.verify_receipts(legacy)
 print('PASS RC32.2E annual gate despite matching balance, source seal and legacy compatibility.')
if __name__=='__main__':main()
