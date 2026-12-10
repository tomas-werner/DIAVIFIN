"""Offline strict SQL source contract regression. No external database."""
import sys
from copy import deepcopy
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import market_pg_adapter_rc073 as adapter
from backend.market_certificate_rc073 import calculate
from test_market_certificate_rc073 import fixture


def fixture_source():
    inputs=fixture()
    ids={r['document_id'] for r in inputs['revisions']}
    ids.update(c['document_id'] for c in inputs['certificates'])
    ids.update(a['document_id'] for c in inputs['certificates'] for a in c['adjustments'])
    ids.update(a['document_id'] for a in inputs['advances'])
    request=dict(company_id=1,contract_id=2,certificate_no=2,actor_id=10)
    source=dict(schema=adapter.SOURCE_SCHEMA,**request,project_id=3,party_id=4,author_id=10,
                actual_state='draft',row_version=1,market_row_version=2,
                document_evidence=[dict(document_id=i,sha256=format(i,'064x')) for i in sorted(ids)],
                calculation_inputs=dict(inputs,currency='MAD'),recipe_only=True,
                approval_authorized=False,production_authorized=False)
    return request,source


def main():
    req,source=fixture_source();original=deepcopy((req,source))
    result=adapter.build(req,source)
    assert (req,source)==original and adapter.build(req,source)==result
    assert result['report']==calculate(**source['calculation_inputs'])
    assert result['report']['certificates'][-1]['net_to_pay']=='205000.00'
    assert result['report']['remaining_quantity_estimate_ht']=='600000.00'
    assert result['document_count']==8
    assert len(result['source_snapshot_sha256'])==64
    for k in ('source_completeness_verified','document_content_verified','approval_authorized','posting_authorized','production_authorized'):
        assert result[k] is False
    other=deepcopy(source);other['document_evidence'][0]['sha256']='f'*64
    changed=adapter.build(req,other)
    assert changed['report']==result['report'] and changed['source_snapshot_sha256']!=result['source_snapshot_sha256']
    reviewed=deepcopy(source);reviewed.update(actual_state='submitted',row_version=2,actor_id=12)
    assert adapter.build(dict(req,actor_id=12),reviewed)['actual_state']=='submitted'
    checks=0
    def reject(change):
        nonlocal checks
        r,s=fixture_source();change(r,s);baseline=deepcopy((r,s))
        try:adapter.build(r,s)
        except ValueError:pass
        else:raise AssertionError('Invalid source accepted')
        assert (r,s)==baseline
        checks+=1
    for change in [
        lambda r,s:r.update(company_id=2),
        lambda r,s:s.update(contract_id=5),
        lambda r,s:r.update(actor_id=12),
        lambda r,s:r.update(certificate_no=True),
        lambda r,s:r.update(certificate_no=10001),
        lambda r,s:s.update(author_id=12),
        lambda r,s:s.update(project_id=0),
        lambda r,s:s.update(party_id=True),
        lambda r,s:s.update(row_version=2),
        lambda r,s:s.update(actual_state='validated'),
        lambda r,s:s.update(schema='unknown'),
        lambda r,s:s.update(recipe_only=False),
        lambda r,s:s.update(approval_authorized=True),
        lambda r,s:s.update(production_authorized=True),
        lambda r,s:s.update(extra='unexpected'),
        lambda r,s:s['document_evidence'].pop(),
        lambda r,s:s['document_evidence'].append(deepcopy(s['document_evidence'][0])),
        lambda r,s:s['document_evidence'].append(dict(document_id=999,sha256='a'*64)),
        lambda r,s:s['document_evidence'][0].update(sha256='bad'),
        lambda r,s:s['document_evidence'][0].update(storage_key='not allowed'),
        lambda r,s:s['calculation_inputs'].update(currency='EUR'),
        lambda r,s:s['calculation_inputs'].update(cutoff='2027-03-01'),
        lambda r,s:s['calculation_inputs']['certificates'].pop(0),
        lambda r,s:s['calculation_inputs']['certificates'][-1].update(state='draft'),
        lambda r,s:s['calculation_inputs']['certificates'][-1]['lines'][0].update(period_quantity='10000'),
        lambda r,s:s['calculation_inputs']['certificates'][-1]['lines'][0].update(period_quantity=200.0),
        lambda r,s:s['calculation_inputs']['revisions'][0]['items'].extend([{}]*10001),
    ]:reject(change)
    print(f'PASS RC07.3 PostgreSQL source contract: deterministic preview and {checks} rejection cases; no physical database')

if __name__=='__main__':main()
