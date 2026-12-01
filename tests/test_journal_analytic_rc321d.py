"""RC32.1D: actual controlled journal API, analytic reporting, reversals and projection."""
import copy, sys, tempfile
from decimal import Decimal
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import accounting_ledger as l, unified_projection as u
from tests.test_unified_projection_rc312 import setup, local_transaction_adapter
from tests.test_records import H


def exercise(a,e,o,url,wid):
    base=url+'/accounting-ledger'
    def get(**kw):return a.get(base,params=kw).raise_for_status().json()
    def rev():return get()['revision']
    def post(actor,path,body):return actor.post(base+path,headers=H,json=body)
    def act(eid):
        for who,action in [(e,'submit'),(a,'review'),(a,'approve')]:post(who,'/entries/'+eid+'/action',dict(revision=rev(),action=action)).raise_for_status()
    d=get();accounts={r['code']:r['id'] for r in d['accounts']};journals={r['code']:r['id'] for r in d['journals']}
    axes=dict(project_id='project',cost_center_id='child',establishment_id='branch')
    body=dict(revision=rev(),year_id='fy',period_id='period',journal_id=journals['OD'],accounting_date='2026-03-01',entry_number='ANA-01',piece_reference='ANA-01',label='Test analytique',lines=[dict(account_id=accounts['6111'],label='Charge',debit='125.50',credit='0',**axes),dict(account_id=accounts['5141'],label='Banque',debit='0',credit='125.50')])
    assert o.get(base,params={'view':'analytic'}).status_code==404
    for k,rid in [('project_id','child'),('cost_center_id','missing'),('establishment_id','project')]:
        bad=copy.deepcopy(body);bad['lines'][0][k]=rid
        r=post(e,'/entries',bad);assert r.status_code==422,r.text
        assert rev()==body['revision']
    # Disabled axes cannot be selected for new entries.
    raw=a.get(url).json();raw['state']['rows']['core.establishment'][0]['values']['active']=False
    a.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).raise_for_status();body['revision']=rev()
    r=post(e,'/entries',body);assert r.status_code==422,r.text
    raw=a.get(url).json();raw['state']['rows']['core.establishment'][0]['values']['active']=True
    a.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).raise_for_status();body['revision']=rev()
    r=post(e,'/entries',body);r.raise_for_status();eid=r.json()['id']
    assert not any(x['project_id']=='project' for x in get(view='analytic')['items'])
    # Approved only; unassigned sales remain explicit, no inferred project from invoice.
    act(eid);rows=get(view='analytic')['items'];line=next(x for x in rows if x['project_id']=='project')
    assert line['cost_center_id']=='child' and line['establishment_id']=='branch' and Decimal(line['net_charge'])==Decimal('125.50')
    assert any(not x['project_id'] and Decimal(x['net_product'])==1000 for x in rows)
    csv=a.get(base+'/export',params={'year_id':'fy','view':'analytic'});csv.raise_for_status();assert '125.5000' in csv.text and 'project' in csv.text
    raw=a.get(url).json();s=raw['state'];entry=next(x for x in s['rows'][l.LINE] if x['values']['entry_id']==eid and x['values'].get('project_id'))
    entry['values']['project_id']='';assert a.put(url,headers=H,json={'revision':raw['revision'],'state':s}).status_code==422
    raw=a.get(url).json();s=raw['state'];s['rows']['core.project'][0]['values']['code']='CHANGED';assert a.put(url,headers=H,json={'revision':raw['revision'],'state':s}).status_code==422
    raw=a.get(url).json();p=u.prepare(raw['state'],wid,raw['revision']);assert p['report']['analytic']['explicit_journal_links']==3
    assert a.get(url+'/ledger-projection').status_code==409 and o.get(url+'/ledger-projection').status_code==404
    try:u.ledger.publish(None,wid,'co',raw['revision'],p['report']['source_state_sha256'],p['ledger']);raise AssertionError('Legacy publication silently omitted axes')
    except ValueError as ex:assert 'historique interdite' in str(ex)
    bad=copy.deepcopy(raw['state']);bad['rows']['core.project'][0]['company']='foreign'
    try:u.prepare(bad,wid,raw['revision']);raise AssertionError('Foreign axis accepted')
    except ValueError:pass
    # Exact analytic reversal; same axes, inverse accounting amounts.
    rb=dict(revision=rev(),year_id='fy',period_id='period',journal_id=journals['OD'],accounting_date='2026-03-02',entry_number='ANA-R01',piece_reference='ANA-R01',label='Contrepassation analytique')
    r=post(e,'/entries/'+eid+'/reverse',rb);r.raise_for_status();rid=r.json()['id'];act(rid)
    line=next(x for x in get(view='analytic')['items'] if x['project_id']=='project')
    assert Decimal(line['net_charge'])==0 and line['line_count']==2 and Decimal(line['debit'])==Decimal(line['credit'])==Decimal('125.50')
    raw=a.get(url).json();s=raw['state'];rev_=raw['revision'];p=u.prepare(s,wid,rev_);r=p['report']
    assert r['analytic']['explicit_journal_links']==6 and r['analytic']['journal_lines_assigned']==2 and r['analytic']['journal_lines_unassigned']==5
    assert r['approved_entries']==3 and r['approved_lines']==7 and Decimal(r['total_debit'])==Decimal(r['total_credit'])==Decimal('1451')
    bad=copy.deepcopy(s);next(x for x in bad['rows'][l.LINE] if x['values']['entry_id']==rid and x['values'].get('project_id'))['values']['cost_center_id']='parent'
    try:u.prepare(bad,wid,rev_);raise AssertionError('Analytic reversal mismatch accepted')
    except ValueError as ex:assert 'symétrique' in str(ex),str(ex)
    print('PASS RC32.1D analytic API, invalid references, immutability, approved-only grouped results, exact reversal, CSV, explicit legacy refusal')
    return s,rev_,p


def main():
    with tempfile.TemporaryDirectory() as td:
        a,e,o,wid,url,_=setup(td,analytic=True);s,rev,p=exercise(a,e,o,url,wid)
        local_transaction_adapter(s,wid,rev)
if __name__=='__main__':main()
