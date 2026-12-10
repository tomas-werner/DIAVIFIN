"""RC07.3 deterministic synthetic certificate calculation regression."""
import sys
from pathlib import Path
from copy import deepcopy
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.market_certificate_rc073 import calculate

def fixture():
    def rev(n,dt,q,price):
        return dict(revision_no=n,effective_on=dt,reference=f'M-{n}',document_id=n,state='validated',
                    items=[dict(item_code='A',contracted_quantity=q,unit_price_ht=price,tax_fraction='0.2')])
    def adj(n,kind,amount,advance=None):
        return dict(line_no=n,kind=kind,advance_no=advance,amount_ht=None,amount_tax=None,
                    settlement_ttc=amount,reason='Synthetic reviewed adjustment',document_id=10+n)
    def cert(n,dt,start,end,rev,q,adjustments):
        return dict(certificate_no=n,revision_no=rev,measured_on=dt,period_start=start,period_end=end,
                    reference=f'D-{n}',document_id=20+n,state='validated',
                    lines=[dict(item_code='A',period_quantity=q)],adjustments=adjustments)
    return dict(revisions=[rev(1,'2027-01-01','1000','1000'),rev(2,'2027-02-01','1100','1000')],
                certificates=[cert(1,'2027-01-31','2027-01-01','2027-01-31',1,'300',[]),
                              cert(2,'2027-02-28','2027-02-01','2027-02-28',2,'200',
                                   [adj(1,'retention_withheld','10000'),adj(2,'advance_recovery','20000',1),adj(3,'penalty','5000')])],
                advances=[dict(advance_no=1,payment_id=1,paid_on='2027-01-10',document_id=30,amount_ttc='50000')],
                cutoff='2027-02-28')

def main():
    x=fixture();baseline=deepcopy(x);r=calculate(**x)
    assert x==baseline and calculate(**x)==r
    assert r['initial_contract_ht']=='1000000.00' and r['current_contract_ht']=='1100000.00'
    assert r['cumulative_base_ht']=='500000.00' and r['remaining_quantity_estimate_ht']=='600000.00'
    assert r['certificates'][1]['gross_ttc']=='240000.00' and r['certificates'][1]['net_to_pay']=='205000.00'
    assert r['advance_outstanding']=='30000.00' and r['retention_outstanding']=='10000.00'
    assert r['historical_base_ht_over_current_contract_pct']=='45.45' and not r['production_authorized']
    x=fixture();x['revisions'][1]['items'][0]['unit_price_ht']='1100'
    r=calculate(**x)
    assert r['certificates'][0]['base_ht']=='300000.00' and r['cumulative_base_ht']=='520000.00'
    assert r['remaining_quantity_estimate_ht']=='660000.00'
    def reject(change):
        x=fixture();change(x)
        try:calculate(**x)
        except ValueError:return
        raise AssertionError('Invalid certificate accepted')
    for change in [
        lambda x:x['certificates'][1]['lines'][0].update(period_quantity='900'),
        lambda x:x['certificates'][1].update(revision_no=1),
        lambda x:x['certificates'][1].update(state='draft'),
        lambda x:x['certificates'][1].update(certificate_no=3),
        lambda x:x['certificates'][1]['adjustments'][1].update(settlement_ttc='50001'),
        lambda x:x['certificates'][1]['adjustments'][0].update(kind='retention_released'),
        lambda x:x['certificates'][1]['lines'][0].update(period_quantity=200.0),
        lambda x:x['certificates'][1]['lines'].append(deepcopy(x['certificates'][1]['lines'][0])),
        lambda x:x['revisions'][1]['items'][0].update(contracted_quantity='299'),
        lambda x:x['advances'][0].update(paid_on='2027-03-01'),
    ]:reject(change)
    print('PASS RC07.3 certificate calculations and ten rejection cases')

if __name__=='__main__':main()
