"""Test verified rendering and refuse tampered or cross-source financial drafts."""
from pathlib import Path
from copy import deepcopy
import sys, subprocess, tempfile
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend import normalized_financial_package as p
from tools import v5_financial_view as view
from test_normalized_etic_v5alpha import make_fixture
from test_normalized_funding_v5alpha import fixture

def main():
    scope,_=fixture();eq,raw=make_fixture();request={'funding':{'current':scope},'etic':eq};sources={'current':raw}
    bundle=p.build(request,sources);page=view.render(bundle,request,sources)
    for value in ('34000.00','39000.00','159000.00','104000.00','non publié','Comparatif et flux documentés absents',bundle['package_sha256'],'id="etic"','id="comptes"','id="preuve"'):
        assert value in page,value
    assert '<script' not in page and 'default-src' in page
    # Include hostile notes as ordinary text, not markup.
    q=deepcopy(request);q['etic']['notes']['methods']['text']='<img src=x onerror=alert(1)>'
    b=p.build(q,sources);s=view.render(b,q,sources);assert '&lt;img src=x onerror=alert(1)&gt;' in s and '<img src=x' not in s
    fake=deepcopy(bundle);fake['reports']['caf']['caf']='999.00';fake['package_sha256']=p.seal(fake)
    try:view.render(fake,request,sources)
    except (ValueError,TypeError,KeyError,ArithmeticError):pass
    else:raise AssertionError('forgery accepted')
    prior,prior_raw=fixture(2024)
    ledger=raw['annual']['result']['plan']['source']['ledger']['ledger']
    cap=next(z for z in ledger if z['account_code'].startswith('111') and z['credit']!='0.00')
    asset=next(z for z in ledger if z['account_code'].startswith('23') and z['debit']!='0.00')
    q=deepcopy(request);q['funding'].update(previous=prior,funding={'comparability_evidence':'Synthetic comparative','completeness_evidence':'Synthetic review','flows':[{'line_id':cap['line_id'],'category':'capital_contribution','evidence_ref':'Synthetic capital'},{'line_id':asset['line_id'],'category':'fixed_acquisition','evidence_ref':'Synthetic asset'}]})
    src={**sources,'previous':prior_raw};b=p.build(q,src);page=view.render(b,q,src)
    assert 'Flux documentés' in page and 'Variations nettes' in page and b['reports']['funding']['unexplained_difference'] in page
    second=p.build(request,sources,bundle);assert second['package_sha256'] in view.render(second,request,sources,bundle)
    try:view.render(second,request,sources)
    except (ValueError,TypeError,KeyError,ArithmeticError):pass
    else:raise AssertionError('missing predecessor accepted')
    with tempfile.TemporaryDirectory() as td:
        d=Path(td);base=ROOT/'integrations/neutral/v5_financial_package';out=d/'draft.html'
        cmd=[sys.executable,str(ROOT/'tools/v5_financial_view.py'),'--recipe-only','--request',str(base/'01_REQUETE_FICTIVE.json'),'--sources',str(base/'02_SOURCES_FICTIVES.json'),'--bundle',str(base/'03_DOSSIER_FICTIF.json'),'--output',str(out)]
        subprocess.run(cmd,check=True,capture_output=True);original=out.read_bytes();assert original.startswith(b'<!doctype html>')
        assert subprocess.run(cmd,capture_output=True).returncode==2 and out.read_bytes()==original
        if sys.platform.startswith('linux'):assert out.stat().st_mode&0o077==0
    print('PASS: replay, exact amounts, HTML escaping, revision lineage, no publication and exclusive local export.')
if __name__=='__main__':main()
