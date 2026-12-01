"""Synthetic end-to-end financial analysis, no production data."""
import copy,csv,io,json,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_statement_builder_rc15 import fixture
from tests.test_records import row
from tests.test_business_integration_rc7 import H,grant
from backend import financial_analysis as fa

ASSIGN=[dict(account_id=aid,bucket=key) for aid,key in [('cash','CASH_A'),('sales','PROD_SALES'),('capital','EQUITY_BASE'),('personnel','PERSONNEL')]]
def generate(a,e,url,snapshot='bal'):
    def post(t,suffix,b):
        r=t.post(url+'/statement-builder/'+suffix,headers=H,json={'revision':a.get(url).json()['revision'],**b});r.raise_for_status();return r.json()
    v=post(a,'mapping',dict(snapshot_id=snapshot,assignments=ASSIGN))['mapping_version'];p=dict(snapshot_id=snapshot,mapping_version=v,confirm_complete=True,confirm_preclosing=True);r=post(e,'preview',p);assert r['eligible'],r['issues'];return post(e,'commit',{**p,'preview_id':r['preview_id']})['batch_id']

def add_year(a,url,year,end,rev,cost):
    s=a.get(url).json();rows=s['state']['rows'];y='fy'+str(year);p='p'+str(year);b='bal'+str(year);d=str(year)+'-01-01'
    rows['core.fiscal_year'].append(row(y,{'label':str(year),'start_date':d,'end_date':str(year)+'-12-31'},'co',''))
    rows['core.period'].append(row(p,{'fiscal_year_id':y,'period_type':'year' if end.endswith('12-31') else 'custom','label':str(year),'start_date':d,'end_date':end},'co',y))
    rows['accounting.balance_snapshot'].append(row(b,{'period_id':p,'revision':1,'label':str(year)},'co',y))
    for aid,od,oc,md,mc,cd,cc in [('cash',200,0,rev,cost,200+rev-cost,0),('capital',0,200,0,0,0,200),('sales',0,0,0,rev,0,rev),('personnel',0,0,cost,0,cost,0)]:
        v=dict(zip(('opening_debit','opening_credit','movement_debit','movement_credit','closing_debit','closing_credit'),map(str,[od,oc,md,mc,cd,cc])));rows['accounting.balance_line'].append(row(b+'-'+aid,{'snapshot_id':b,'account_id':aid,**v},'co',y))
    a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();return b

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm=fixture(td);a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];base=url+'/financial-analysis'
    assert v.get(base).json()['receipts']==[] and o.get(base).status_code==404
    cur=generate(a,e,url);prior=generate(a,e,url,add_year(a,url,2025,'2025-12-31',800,300));interim=generate(a,e,url,add_year(a,url,2024,'2024-09-30',500,100))
    def report(previous=None,client=v):
        r=client.get(base+'/report',params={'receipt_id':cur,**({'previous_id':previous} if previous else {})});r.raise_for_status();return r.json()
    before=a.get(url).json()['revision'];d=report(prior);assert a.get(url).json()['revision']==before
    assert len(d['rows'])==73 and len(d['accounts'])==4 and len(d['previous_accounts'])==4 and d['comparison']['eligible']
    r={x['code']:x for x in d['rows']};assert r['CA']['value']=='1000.0000' and r['CA']['previous']=='800.0000' and r['CA']['growth_pct']=='25.0000'
    assert r['EBE']['value']=='600.0000' and r['RN']['value']=='600.0000' and r['FRNG']['value']=='800.0000' and r['BFR']['value']=='0.0000' and r['TN']['value']=='800.0000'
    assert r['MARGE_NETTE']['value']=='60.0000' and r['MARGE_NETTE']['previous']=='62.5000' and r['MARGE_NETTE']['delta']=='-2.5000' and r['MARGE_NETTE']['delta_unit']=='pp' and r['MARGE_NETTE']['growth_pct'] is None
    assert r['LIQ_GENERALE']['value'] is None and r['LIQ_GENERALE']['reason'] and set(r['TN']['buckets'])=={'CASH_A','CASH_L'}
    assert r['DF_CASH_A']['value']=='100.0000' and r['DF_SALES']['value']=='100.0000' and r['ROE_FIN']['value']=='75.0000'
    assert not d['source']['source_approved'] and d['source']['full_year'] and 'CAF' in {x['code'] for x in d['unavailable']}
    q=dict(receipt_id=cur,previous_id=prior,digest=d['digest']);resp=v.get(base+'/export',params=q);resp.raise_for_status();ex=list(csv.DictReader(io.StringIO(resp.text.lstrip('\ufeff')),delimiter=';'));assert len(ex)==73 and all(x['source_sha256']==d['source']['source_digest'] for x in ex);assert next(x for x in ex if x['code']=='MARGE_NETTE')['delta']=='-2.5000'
    ex=list(csv.DictReader(io.StringIO(v.get(base+'/export',params={**q,'view':'accounts'}).text.lstrip('\ufeff')),delimiter=';'));assert len(ex)==8 and {r['period_role'] for r in ex}=={'current','previous'}
    incompatible=report(interim);assert not incompatible['comparison']['eligible'] and not incompatible['previous_accounts'] and all(x['previous'] is None and x['delta'] is None for x in incompatible['rows'])
    assert not report(cur)['comparison']['eligible'];assert v.get(base+'/report',params={'receipt_id':'target'}).status_code==404;assert o.get(base+'/report',params={'receipt_id':cur}).status_code==404
    # Nonzero structure test, independent of the simple cash-only API fixture.
    from backend import collaboration as c
    state=a.get(url).json()['state'];_,statements,_=fa.read_source(state,c.record_map(state),cur)
    custom={'FIXED':'1000','STOCK':'200','CLIENT':'300','OCA':'100','NOCA':'50','CASH_A':'100','DEBT':'600','STABLE_OTHER':'50','SUPPLIER':'180','OCL':'40','NOCL':'30','CASH_L':'50'}
    replacement={fa.B[k]:v for k,v in custom.items()};replacement.update(DF_EQUITY='800',RC15_TOTAL_ASSETS='1750',RC15_TOTAL_LIABS='1750')
    model=[{**x,'amount':replacement.get(x['line_code'],x['amount'])} for x in statements];m={x['code']:x for x in fa.metrics(model)}
    assert {k:m[k]['value'] for k in ('FRNG','BFRE','BFRHE','BFR','TN','DETTE_NETTE','LIQ_GENERALE','LIQ_REDUITE','ENDETTEMENT','GEARING')}=={'FRNG':'450.0000','BFRE':'380.0000','BFRHE':'20.0000','BFR':'400.0000','TN':'50.0000','DETTE_NETTE':'550.0000','LIQ_GENERALE':'2.5000','LIQ_REDUITE':'1.8333','ENDETTEMENT':'0.8125','GEARING':'0.6875'}
    # With nonpositive equity, ROE and gearing are withheld, not made infinite.
    negative={**replacement,'DF_EQUITY':'-100','DF_DEBT':'1500'};m={x['code']:x for x in fa.metrics([{**x,'amount':negative.get(x['line_code'],x['amount'])} for x in statements])};assert m['GEARING']['value'] is None and m['ROE_FIN']['value'] is None
    # Mapping changes disallow comparisons; separate from source validity.
    current=(d['source'],[],d['accounts']);prev=(d['previous_source'],[],copy.deepcopy(d['previous_accounts']));prev[2][0]['bucket']='FIXED';assert not fa.compare(current,prev)['eligible']
    # Any unrelated revision invalidates the exported digest.
    s=a.get(url).json();s['state']['rows']['accounting.journal'][0]['values']['name']='Journal modifié';a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();assert v.get(base+'/export',params=q).status_code==409
    # Changed source must be rejected, not silently use the previous frozen output.
    s=a.get(url).json();s['state']['rows']['accounting.balance_line'][0]['values']['closing_debit']='799';a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();assert v.get(base+'/report',params={'receipt_id':cur}).status_code==409
    grant(a,adm,ids['editor']);assert e.get(base).status_code==403 and e.get(base+'/report',params={'receipt_id':cur}).status_code==403
    print('PASS RC29.1: verified RC15, 30 indicators + 43 vertical lines, exact ratios, comparative periods, mapping drift, null denominators, CSV trace, revision, stale source, read access.')
if __name__=='__main__':main()
