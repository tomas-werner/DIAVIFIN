"""RC32.4A: exact rational variations, traceable coverage, synthetic receipts only."""
import copy,csv,io,json,sys,tempfile
from fractions import Fraction
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi import HTTPException
from tests.test_statement_builder_rc15 import fixture
from tests.test_financial_analysis_rc291 import generate,add_year,ASSIGN
from tests.test_records import row
from tests.test_business_integration_rc7 import H
from backend import financial_analysis as fa, collaboration as c

def main():
    for value,expected in [('0.00005','0.0001'),('-0.00005','-0.0001'),('-0.000049999999999999999','0.0000'),('9999999999999999.99995','10000000000000000.0000')]:
        assert fa.round_exact(Fraction(value))==expected
    assert fa.round_exact(Fraction(1,3))=='0.3333'
    with tempfile.TemporaryDirectory() as td:
        db,ids,cl,wid,url,adm=fixture(td);a,e,v,o=[cl[k] for k in ('admin','editor','viewer','outside')];base=url+'/financial-analysis'
        s=a.get(url).json();rows=s['state']['rows'];rows['accounting.account'].append(row('stockzero',{'code':'3111','name':'Stock test'},'co',''))
        for line in rows['accounting.balance_line']:
            x=line['values']
            if x['account_id']=='cash':x.update(movement_debit='3',movement_credit='1',closing_debit='202')
            elif x['account_id']=='sales':x.update(movement_credit='3',closing_credit='3')
            elif x['account_id']=='personnel':x.update(movement_debit='1',closing_debit='1')
        a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status()
        cur=generate(a,e,url);previous_snapshot=add_year(a,url,2025,'2025-12-31',6,1)
        s=a.get(url).json();s['state']['rows']['accounting.balance_line'].append(row('stockzero-line',{'snapshot_id':previous_snapshot,'account_id':'stockzero',**{k:'0' for k in ('opening_debit','opening_credit','movement_debit','movement_credit','closing_debit','closing_credit')}},'co','fy2025'))
        a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status()
        def post(client,action,payload):
            r=client.post(url+'/statement-builder/'+action,headers=H,json={'revision':a.get(url).json()['revision'],**payload});r.raise_for_status();return r.json()
        mv=post(a,'mapping',{'snapshot_id':previous_snapshot,'assignments':ASSIGN+[{'account_id':'stockzero','bucket':'STOCK'}]})['mapping_version']
        q={'snapshot_id':previous_snapshot,'mapping_version':mv,'confirm_complete':True,'confirm_preclosing':True};preview=post(e,'preview',q);assert preview['eligible'],preview['issues'];prior=post(e,'commit',{**q,'preview_id':preview['preview_id']})['batch_id']
        params={'receipt_id':cur,'previous_id':prior};revision=a.get(url).json()['revision'];response=v.get(base+'/report',params=params);response.raise_for_status();d=response.json();assert d['revision']==revision and a.get(url).json()['revision']==revision
        assert d['engine']==fa.MARKER and len(d['rows'])==73 and len(d['quality']['buckets'])==31 and d['comparison']['eligible']
        assert d['quality']['mapped_accounts']==4 and d['quality']['mapped_buckets']==4 and d['quality']['zero_confirmed_buckets']==27
        assert d['previous_quality']['mapped_accounts']==5 and d['previous_quality']['mapped_buckets']==5 and d['previous_quality']['zero_confirmed_buckets']==26
        assert d['quality']['calculated']+d['quality']['not_calculable']==73 and not d['quality']['independent_document_check']
        r={x['code']:x for x in d['rows']};m=r['MARGE_NETTE'];assert (m['value'],m['previous'],m['delta'])==('66.6667','83.3333','-16.6667'),m
        assert (m['numerator'],m['denominator'],m['multiplier'],m['previous_numerator'],m['previous_denominator'])==('2.0000','3.0000',100,'5.0000','6.0000')
        assert m['calculation_status']=='calculated' and not m['comparison_scope_changed'];assert r['BFR']['comparison_scope_changed'] and r['LIQ_GENERALE']['comparison_scope_changed']
        assert r['DF_STOCK']['value']=='0.0000' and 'STOCK' in r['DF_STOCK']['zero_confirmed_buckets'] and 'STOCK' not in r['DF_STOCK']['previous_zero_confirmed_buckets']
        assert r['LIQ_GENERALE']['value'] is None and r['LIQ_GENERALE']['calculation_status']=='zero_denominator' and Fraction(r['LIQ_GENERALE']['denominator'])==0
        assert all(x['value']==fa.round_exact(fa.exact_value(x)) for x in d['rows'])
        assert all(x['source_line_values'] for x in d['rows'])
        assert not d['source']['source_approved'] and d['quality']['mapped_accounts']==len(d['accounts'])
        ex=v.get(base+'/export',params={**params,'digest':d['digest']});ex.raise_for_status();rows=list(csv.DictReader(io.StringIO(ex.text.lstrip('\ufeff')),delimiter=';'));assert len(rows)==73;line=next(x for x in rows if x['code']=='MARGE_NETTE');assert line['delta']=='-16.6667' and line['numerator']=='2.0000' and line['denominator']=='3.0000' and json.loads(line['source_line_values'])==m['source_line_values']
        assert o.get(base+'/report',params=params).status_code==404
        state=a.get(url).json()['state'];meta,statements,accounts=fa.read_source(state,c.record_map(state),cur)
        assert fa.coverage(statements,accounts)['STOCK']['origin']=='zero_confirmed'
        # These are isolated copies; no protected receipt is changed in storage.
        variants=[]
        bad=copy.deepcopy(accounts);bad[0]['amount']='999';variants.append((statements,bad))
        bad=copy.deepcopy(accounts);bad.append(copy.deepcopy(bad[0]));variants.append((statements,bad))
        variants.append((statements,accounts[:-1]));bad=copy.deepcopy(statements);bad.append(copy.deepcopy(bad[0]));variants.append((bad,accounts))
        bad=copy.deepcopy(statements);next(x for x in bad if x['line_code']=='DF_STOCK')['origin']='mapped';variants.append((bad,accounts))
        for st,ac in variants:
            try:fa.coverage(st,ac)
            except HTTPException as exc:assert exc.status_code==409
            else:raise AssertionError('Inconsistent source accepted')
        # Synthetic negative equity: no ratio on a negative denominator.
        neg=fa.calculation(fa.Decimal('5'),fa.Decimal('-2'),100);assert neg['value'] is None and neg['denominator']=='-2'
        s=a.get(url).json();s['state']['rows']['accounting.journal'][0]['values']['name']='Journal modifie';a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();assert v.get(base+'/export',params={**params,'digest':d['digest']}).status_code==409
        print('PASS RC32.4A: 73 traced rows, 31 reconciled buckets, exact unrounded delta, zero attestation versus mapped zero, scope changes, null denominator, 5 inconsistent copies rejected, CSV, access and stale digest.')
if __name__=='__main__':main()
