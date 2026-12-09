"""RC01: deterministic offline annual workpaper bundle, never a publication.
Reuses the validated analytical engines. No SQL, credentials, HTTP or business writes.
Only use authorized local data; synthetic examples are distributed with source.
"""
import argparse
import json
from pathlib import Path
import re
from . import normalized_statements as st
from . import normalized_funding as funding
from . import normalized_etic as etic
from . import cloud_journal as base

CONTRACT='diavifin.v5.annual-review-package.v1'
MAX_INPUT=32_000_000
require=st.require


def read_json(path):
    require(path.is_file() and path.stat().st_size<=MAX_INPUT,'Invalid local file')
    return json.loads(path.read_text(encoding='utf-8'),object_pairs_hook=base.unique_object,parse_constant=base.bad_constant)


def seal(bundle):
    return st.digest({k:v for k,v in bundle.items() if k!='package_sha256'})


def check_previous(parent,co,yr):
    require(isinstance(parent,dict) and parent.get('contract')==CONTRACT and parent.get('recipe_only') is True
            and parent.get('published') is False and parent.get('production_authorized') is False
            and type(parent.get('company_id')) is int and parent['company_id']==co
            and type(parent.get('fiscal_year_id')) is int and parent['fiscal_year_id']==yr
            and type(parent.get('revision')) is int and 1<=parent['revision']<2147483647
            and isinstance(parent.get('package_sha256'),str) and re.fullmatch(r'[0-9a-f]{64}',parent['package_sha256'])
            and parent['package_sha256']==seal(parent),'Invalid predecessor integrity or scope')
    return parent['revision']+1,parent['package_sha256']


def build(request, sources, parent=None):
    require(isinstance(request,dict) and set(request)=={'funding','etic'},'Invalid package request')
    q=funding.parse(json.dumps(request['funding'],ensure_ascii=False,allow_nan=False))
    e=etic.parse(json.dumps(request['etic'],ensure_ascii=False,allow_nan=False))
    require(isinstance(sources,dict) and set(sources)==({'current','previous'} if 'previous' in q else {'current'}),'Invalid sources')
    co,yr=q['current']['company_id'],q['current']['fiscal_year_id']
    require((co,yr)==(e['company_id'],e['fiscal_year_id']),'Cross-scope dossier')
    current=sources['current'];require(isinstance(current,dict) and 'annual' in current,'Invalid annual archive')
    # The ETIC and CAF are computed from the exact same pre-closing snapshot,
    # rather than accepting separately supplied, potentially mismatched reports.
    cur=funding.calculate(q['current'],current['annual']);caf,statements,_=cur
    annexes=etic.build(e,current)
    require(caf['source_sha256']==statements['source_sha256']==annexes['source_sha256']
            and caf['closure_request_id']==annexes['closure_request_id']
            and caf['result_request_id']==annexes['result_request_id']
            and statements['mapping_version']==annexes['mapping_version']
            and statements['end_date']==annexes['cutoff'],'Inconsistent annual provenance')
    require(caf['net_result']==statements['cpc']['net_result'],'Result mismatch')
    previous=None;table=None
    if 'previous' in q:
        prev=funding.calculate(q['previous'],sources['previous'])
        previous={'statements':prev[1],'caf':prev[0]}
        table=funding.funding(q['funding'],cur,prev)
    revision,prior_sha=(1,None) if parent is None else check_previous(parent,co,yr)
    blockers=[{'code':'REGULATORY_REVIEW','detail':'Modele CGNC analytique, non certifie.'},
              {'code':'ETIC_PARTIAL','detail':'ETIC reglementaire et exhaustivite des pieces non verifiees.'},
              {'code':'PHYSICAL_ACCEPTANCE','detail':'Recette et provenance physique non prouvees par ce dossier local.'},
              {'code':'APPROVAL_REQUIRED','detail':'Revue independante, approbation et publication authentifiees non implementees.'}]
    if table is None: blockers.append({'code':'FUNDING_COMPARATIVE_MISSING','detail':'Exercice comparatif et flux documentes absents.'})
    elif table['unexplained_difference']!='0.00': blockers.append({'code':'FUNDING_RESIDUAL','detail':'Ecart de financement : '+table['unexplained_difference']+' MAD.'})
    for row in annexes['rows']:
        if row['status']!='reconciled': blockers.append({'code':'ETIC_ACCOUNT_REVIEW','detail':f"Compte {row['account_code']}: {row['status']}"})
    for note in annexes['notes']:
        if note['status']=='missing': blockers.append({'code':'ETIC_NOTE_MISSING','detail':note['code']})
    for section in annexes['sections']:
        if section['status']=='no_source_account': blockers.append({'code':'ETIC_SECTION_REVIEW','detail':section['section']})
    out={'contract':CONTRACT,'recipe_only':True,'production_authorized':False,'published':False,
         'status':'draft_blocked_for_publication','company_id':co,'fiscal_year_id':yr,'currency':'MAD',
         'revision':revision,'previous_package_sha256':prior_sha,'request_sha256':st.digest(request),
         'source_input_sha256':st.digest(sources),'annual_source_sha256':statements['source_sha256'],
         'closure_request_id':annexes['closure_request_id'],'result_request_id':annexes['result_request_id'],
         'mapping_version':statements['mapping_version'],'cutoff':annexes['cutoff'],
         'reports':{'statements':statements,'caf':caf,'funding':table,'etic':annexes,'previous':previous},
         'blockers':blockers,'integrity_note':'Empreinte de contenu, pas signature, approbation ni preuve de stockage durable.'}
    out['package_sha256']=seal(out)
    return out


def verify(bundle,request,sources,parent=None):
    # Full replay, not simply checking a self-supplied digest.
    require(isinstance(bundle,dict) and bundle.get('package_sha256')==seal(bundle),'Package digest mismatch')
    expected=build(request,sources,parent)
    require(st.digest(expected)==st.digest(bundle),'Replay mismatch')
    return {'integrity_verified':True,'replayed':True,'package_sha256':expected['package_sha256'],
            'published':False,'production_authorized':False}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--recipe-only',action='store_true',required=True)
    p.add_argument('--request',type=Path,required=True);p.add_argument('--sources',type=Path,required=True)
    p.add_argument('--parent',type=Path);mode=p.add_mutually_exclusive_group(required=True);mode.add_argument('--output',type=Path);mode.add_argument('--verify',type=Path);a=p.parse_args()
    try:
        request=read_json(a.request);sources=read_json(a.sources);parent=read_json(a.parent) if a.parent else None
        if a.verify: print(json.dumps(verify(read_json(a.verify),request,sources,parent)));return 0
        bundle=build(request,sources,parent)
        # Exclusive creation preserves earlier candidates; caller selects private path.
        with a.output.open('x',encoding='utf-8') as f:json.dump(bundle,f,ensure_ascii=False,indent=2,allow_nan=False)
        print(json.dumps({'status':bundle['status'],'package_sha256':bundle['package_sha256'],'production_authorized':False}));return 0
    except (ValueError,TypeError,KeyError,ArithmeticError,OSError):
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False}));return 2

if __name__=='__main__':raise SystemExit(main())
