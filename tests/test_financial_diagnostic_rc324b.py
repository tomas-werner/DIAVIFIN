"""Synthetic three-year diagnostic, guarded exports and comparison limits."""
import copy,csv,io,json,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_statement_builder_rc15 import fixture
from tests.test_financial_analysis_rc291 import generate,add_year,ASSIGN
from tests.test_records import row
from tests.test_business_integration_rc7 import H,grant
from backend import collaboration as c,financial_analysis as fa,financial_diagnostic as fd

def setup(td):
    db,ids,cl,wid,url,adm=fixture(td);a,e=cl['admin'],cl['editor']
    cur=generate(a,e,url);p=generate(a,e,url,add_year(a,url,2025,'2025-12-31',800,300));old=generate(a,e,url,add_year(a,url,2024,'2024-12-31',600,200))
    return db,ids,cl,wid,url,adm,cur,p,old

def main():
    with tempfile.TemporaryDirectory() as td:
        db,ids,cl,wid,url,adm,cur,p,old=setup(td);a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];base=url+'/financial-diagnostic';rev=a.get(url).json()['revision'];q={'revision':rev,'receipt_ids':[cur,old,p]}
        def post(action,body,client=v,status=200):
            r=client.post(base+'/'+action,headers=H,json=body);assert r.status_code==status,(r.status_code,r.text[:1000]);return r
        d=post('report',q).json();assert d['revision']==rev and a.get(url).json()['revision']==rev
        assert [x['receipt_id'] for x in d['sources']]==[old,p,cur] and len(d['rows'])==73 and len(d['comparisons'])==2
        assert all(x['eligible'] and x['consecutive'] and not x['scope_changed'] for x in d['comparisons'])
        assert len(d['quality'])==3 and all(len(x['buckets'])==31 for x in d['quality'])
        m={x['code']:x for x in d['rows']};assert [x['value'] for x in m['CA']['series']]==['600.0000','800.0000','1000.0000'];assert m['CA']['trend']=='rising'
        assert [x['growth_pct'] for x in m['CA']['transitions']]==['33.3333','25.0000'];assert m['MARGE_NETTE']['trend']=='falling';assert [x['delta'] for x in m['MARGE_NETTE']['transitions']]==['-4.1667','-2.5000']
        assert m['LIQ_GENERALE']['trend']=='unavailable' and all(t['delta'] is None and t['status']=='not_calculable' for t in m['LIQ_GENERALE']['transitions'])
        for b in d['bridges']:
            assert b['status']=='reconciled' and [x['delta'] for x in b['items']]==['100.0000','100.0000'] and all(x['gap']=='0.0000' for x in b['items'])
        assert sum(s['code']=='SOURCE' for s in d['signals'])==3
        assert post('report',{**q,'receipt_ids':[p,cur,old]}).json()['digest']==d['digest']
        for dataset,n in [('metrics',219),('bridges',12)]:
            r=post('export',{**q,'expected_digest':d['digest'],'dataset':dataset});lines=list(csv.DictReader(io.StringIO(r.text.lstrip('\ufeff')),delimiter=';'));assert len(lines)==n and all(x['digest']==d['digest'] and x['source_sha256'] for x in lines)
            if dataset=='metrics':assert next(x for x in lines if x['code']=='MARGE_NETTE' and x['receipt_id']==p)['delta']=='-4.1667'
        assert post('export',{**q,'expected_digest':d['digest'],'dataset':'json'}).json()==d
        gap=post('report',{**q,'receipt_ids':[cur,old]}).json();assert not gap['comparisons'][0]['eligible'] and not gap['comparisons'][0]['consecutive'] and gap['bridges'][0]['status']=='withheld';assert all(x['transitions'][0]['delta'] is None and x['trend']=='unavailable' for x in gap['rows'])
        post('report',{**q,'receipt_ids':[cur,cur]},status=422);post('report',{**q,'receipt_ids':[cur]},status=422);post('report',{**q,'receipt_ids':[cur]*6},status=422);post('report',{**q,'receipt_ids':[cur,'absent']},status=404);post('report',q,client=o,status=404);post('export',{**q,'expected_digest':'a'*64},status=409)
        # Isolated comparison variants exercise classification without altering protected records.
        state=a.get(url).json()['state'];rec=c.record_map(state);s=fa.read_source(state,rec,cur);t=fa.read_source(state,rec,p)
        changed=copy.deepcopy(t);changed[2][0]['bucket']='FIXED' if changed[2][0]['bucket']!='FIXED' else 'CASH_A';assert not fd.comparison(s,changed)['eligible']
        added=copy.deepcopy(s);added[2].append({'account_code':'NEW','bucket':'STOCK'});assert fd.comparison(added,t)['scope_changed'] and fd.comparison(added,t)['changed_buckets']==['STOCK']
        # Add a fourth full-year receipt with an extra mapped zero; source is committed normally.
        b=add_year(a,url,2023,'2023-12-31',500,200);state=a.get(url).json();rows=state['state']['rows'];rows['accounting.account'].append(row('stockzero',{'code':'3111','name':'Stock test'},'co',''));rows['accounting.balance_line'].append(row('stockzero-line',{'snapshot_id':b,'account_id':'stockzero',**{k:'0' for k in ('opening_debit','opening_credit','movement_debit','movement_credit','closing_debit','closing_credit')}},'co','fy2023'));a.put(url,headers=H,json={'revision':state['revision'],'state':state['state']}).raise_for_status()
        def sbpost(client,action,payload):
            r=client.post(url+'/statement-builder/'+action,headers=H,json={'revision':a.get(url).json()['revision'],**payload});r.raise_for_status();return r.json()
        mv=sbpost(a,'mapping',{'snapshot_id':b,'assignments':ASSIGN+[{'account_id':'stockzero','bucket':'STOCK'}]})['mapping_version'];x={'snapshot_id':b,'mapping_version':mv,'confirm_complete':True,'confirm_preclosing':True};preview=sbpost(e,'preview',x);assert preview['eligible'];new=sbpost(e,'commit',{**x,'preview_id':preview['preview_id']})['batch_id'];rev2=a.get(url).json()['revision']
        r=post('report',{'revision':rev2,'receipt_ids':[cur,p,old,new]}).json();assert r['comparisons'][0]['scope_changed'] and r['comparisons'][0]['eligible'] and r['bridges'][0]['status']=='withheld';assert r['bridges'][1]['status']=='reconciled';m={x['code']:x for x in r['rows']};assert m['BFR']['transitions'][0]['status']=='scope_changed' and m['BFR']['trend']=='unavailable' and m['CA']['trend']=='rising'
        post('export',{**q,'expected_digest':d['digest']},status=409)
        inter=generate(a,e,url,add_year(a,url,2022,'2022-09-30',400,200));rev3=a.get(url).json()['revision'];post('report',{'revision':rev3,'receipt_ids':[cur,inter]},status=422)
        fifth=generate(a,e,url,add_year(a,url,2021,'2021-12-31',300,100));rev4=a.get(url).json()['revision'];five=post('report',{'revision':rev4,'receipt_ids':[cur,p,old,new,fifth]}).json();assert len(five['sources'])==5 and len(five['comparisons'])==4 and all(len(x['series'])==5 for x in five['rows'])
        grant(a,adm,ids['editor']);post('report',{'revision':a.get(url).json()['revision'],'receipt_ids':[cur,p]},client=e,status=403)
    print('PASS RC32.4B: 3 annual sources, 73 series, exact annual deltas and bridges, 4th year scope change, gap/interim/duplicate limits, three exports, stale revision and access guards.')
if __name__=='__main__':main()
