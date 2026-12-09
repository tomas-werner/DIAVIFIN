"""V5 Alpha: annual ETIC documentary workpaper; not a regulatory ETIC or publication."""
import argparse
import json
from pathlib import Path
import re
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import cloud_journal as base
from . import normalized_ledger_report as ledger
from . import normalized_statements as st
from . import normalized_funding as funding
from .cloud_config import ROOT, load_project_env

ROLE = 'diavifin_v5_etic_reader'
require = st.require
keys = funding.keys
money = st.money
cents = ledger.cents
# Indicative CGNC general-model families, not a sector-specific statutory template.
ROLL = {
    'immobilisations': (('acquisitions', 'transfers_in', 'other_in'), ('disposals', 'transfers_out', 'other_out')),
    'amortissements': (('dotations', 'other_in'), ('disposals', 'other_out')),
    'provisions': (('dotations', 'other_in'), ('reprises', 'other_out')),
}
MATURITY = ('overdue', 'within_year', 'beyond_year', 'unknown')
NOTES = ('methods', 'derogations', 'method_changes', 'subsequent_events', 'other_significant_information')
SECTIONS = tuple(ROLL) + ('creances', 'dettes')
MANUAL_KINDS = ('purchase_commitment', 'sale_commitment', 'lease_commitment', 'other_commitment')


def family(code):
    for name,prefix,sign in (
        ('immobilisations', ('21','22','23','24','25','26','27'), 1),
        ('amortissements', ('28',), -1),
        ('provisions', ('15','29','39','45','49','59'), -1),
        ('creances', ('34',), 1), ('dettes', ('14','44'), -1),
    ):
        if code.startswith(prefix): return name,sign
    return None


def fields(section):
    return ROLL[section][0]+ROLL[section][1] if section in ROLL else MATURITY


def ids(values, limit=2000):
    require(isinstance(values,list) and len(values)<=limit and all(ledger.ident(v) for v in values),'Invalid ID list')
    require(len(values)==len(set(values)),'Duplicate identity')
    return values


def check_request(q):
    require(keys(q,('company_id','fiscal_year_id','confirm_general_cgnc','review_reference','declarations','notes','guarantees','commitments','commitments_review_document_id')),'Unexpected ETIC request')
    require(ledger.ident(q['company_id']) and ledger.ident(q['fiscal_year_id']) and q['confirm_general_cgnc'] is True and st.evidence(q['review_reference']),'Invalid ETIC scope')
    d=q['declarations']; require(isinstance(d,list) and len(d)<=10000,'Invalid declarations')
    seen=set(); documents=set(); guarantees=[]
    def doc(x):
        require(ledger.ident(x),'Document ID required');documents.add(x)
    for r in d:
        require(keys(r,('account_id','section','amounts','document_id')) and ledger.ident(r['account_id']) and r['account_id'] not in seen and isinstance(r['section'],str) and r['section'] in SECTIONS,'Invalid or duplicate account declaration')
        seen.add(r['account_id']); require(keys(r['amounts'],fields(r['section'])),'Invalid breakdown fields')
        for v in r['amounts'].values(): cents(v)
        doc(r['document_id'])
    n=q['notes'];require(isinstance(n,dict) and set(n)<=set(NOTES),'Invalid narrative notes')
    for r in n.values():
        require(keys(r,('status','text','document_id')) and r['status'] in ('documented','not_applicable') and st.evidence(r['text']),'Invalid narrative note')
        doc(r['document_id'])
    g=q['guarantees'];require(isinstance(g,list) and len(g)<=2000,'Invalid guarantee list')
    for r in g:
        require(keys(r,('guarantee_id','document_id')) and ledger.ident(r['guarantee_id']),'Invalid guarantee selection');guarantees.append(r['guarantee_id']);doc(r['document_id'])
    ids(guarantees)
    c=q['commitments'];require(isinstance(c,list) and len(c)<=2000,'Invalid commitments list')
    references=set()
    for r in c:
        require(keys(r,('reference','kind','direction','amount','document_id','description')) and st.evidence(r['reference']) and isinstance(r['kind'],str) and r['kind'] in MANUAL_KINDS and r['direction'] in ('given','received') and st.evidence(r['description']),'Invalid commitment')
        ref=r['reference'].strip().casefold();require(ref not in references,'Duplicate commitment reference');references.add(ref)
        require(cents(r['amount'])>0,'Positive commitment required');doc(r['document_id'])
    if q['commitments_review_document_id'] is not None:doc(q['commitments_review_document_id'])
    return ids(sorted(documents)),sorted(guarantees)


def parse(raw):
    require(isinstance(raw,str) and len(raw.encode('utf-8'))<=4000000,'Input too large')
    q=json.loads(raw,object_pairs_hook=base.unique_object,parse_constant=base.bad_constant);check_request(q);return q


def build(q,raw):
    document_ids,guarantee_ids=check_request(q);co,yr=q['company_id'],q['fiscal_year_id']
    require(keys(raw,('recipe_only','company_id','fiscal_year_id','cutoff','annual','documents','guarantees')) and raw['recipe_only'] is True and ledger.ident(raw['company_id']) and ledger.ident(raw['fiscal_year_id']) and (raw['company_id'],raw['fiscal_year_id'])==(co,yr),'Invalid ETIC source scope')
    # Reuse the closed-year archived source and exact statement checks. No independent live ledger.
    scope=dict(company_id=co,fiscal_year_id=yr,classification_evidence=q['review_reference'],distribution_evidence=q['review_reference'],classifications=[])
    report,source,_,_=funding.archived(scope,raw['annual']);cutoff=ledger.iso(raw['cutoff']);require(raw['cutoff']==report['end_date'],'Archive cutoff mismatch')
    require(isinstance(raw['documents'],list) and len(raw['documents'])==len(document_ids),'Incomplete evidence source')
    docs={}
    for d in raw['documents']:
        require(keys(d,('document_id','company_id','sha256','issued_on')) and ledger.ident(d['document_id']) and d['document_id'] in document_ids and d['document_id'] not in docs and ledger.ident(d['company_id']) and d['company_id']==co and isinstance(d['sha256'],str) and re.fullmatch(r'[0-9a-f]{64}',d['sha256']) is not None,'Invalid document scope or digest')
        if d['issued_on'] is not None:ledger.iso(d['issued_on'])
        docs[d['document_id']]=d
    require(set(docs)==set(document_ids),'Missing evidence')
    declared={r['account_id']:r for r in q['declarations']};rows=[];seen=set()
    for t in report['account_trace']:
        f=family(t['account_code']);aid=t['account_id']
        if not f:continue
        section,sign=f;seen.add(aid);od,oc,md,mc,cd,cc=[cents(t[k]) for k in ledger.AMOUNTS]
        opening=(od-oc)*sign;closing=(cd-cc)*sign;inflow,outflow=(md,mc) if sign==1 else (mc,md)
        r=declared.get(aid);status='missing_declaration';calc=gap=ingap=outgap=unknown=None
        if r:
            require(r['section']==section,'Account family mismatch');v={k:cents(x) for k,x in r['amounts'].items()}
            if section in ROLL:
                inc,dec=ROLL[section];a=sum(v[k] for k in inc);b=sum(v[k] for k in dec)
                calc=opening+a-b;gap=calc-closing;ingap=a-inflow;outgap=b-outflow
                status='reconciled' if gap==ingap==outgap==0 else 'unexplained_difference'
            else:
                calc=sum(v.values());gap=calc-closing;unknown=v['unknown']
                status='unexplained_difference' if gap else 'unknown_maturity' if unknown else 'reconciled'
        if opening<0 or closing<0 or (calc is not None and calc<0):status='abnormal_sign'
        fmt=lambda n:None if n is None else money(n)
        rows.append(dict(section=section,account_id=aid,account_code=t['account_code'],account_name=t['account_name'],mapping_rule_id=t['rule_id'],mapping_rule_version=t['rule_version'],opening=money(opening),closing=money(closing),movement_in=money(inflow),movement_out=money(outflow),declared=r['amounts'] if r else None,document_id=r['document_id'] if r else None,calculated=fmt(calc),closing_gap=fmt(gap),movement_in_gap=fmt(ingap),movement_out_gap=fmt(outgap),unknown_maturity=fmt(unknown),status=status))
    require(set(declared)<=seen,'Declaration outside ETIC account perimeter')
    selected={g['guarantee_id']:g['document_id'] for g in q['guarantees']};got=set();gar=[]
    require(isinstance(raw['guarantees'],list) and len(raw['guarantees'])==len(guarantee_ids),'Incomplete guarantees source')
    for g in raw['guarantees']:
        require(keys(g,('guarantee_id','company_id','direction','amount','currency','start_date','expiry_date','document_id','row_version','guarantee_type')) and ledger.ident(g['guarantee_id']) and g['guarantee_id'] in selected and g['guarantee_id'] not in got and ledger.ident(g['company_id']) and g['company_id']==co and g['direction'] in ('given','received') and g['currency']=='MAD' and ledger.ident(g['document_id']) and g['document_id']==selected[g['guarantee_id']] and st.version(g['row_version']) and st.evidence(g['guarantee_type']),'Invalid guarantee scope or document')
        start=ledger.iso(g['start_date']);require(start<=cutoff and (g['expiry_date'] is None or ledger.iso(g['expiry_date'])>=cutoff) and cents(g['amount'])>0,'Invalid guarantee date or amount')
        got.add(g['guarantee_id']);gar.append(g)
    require(got==set(guarantee_ids),'Missing guarantees')
    sections=[]
    for name in SECTIONS:
        rr=[r for r in rows if r['section']==name]
        sections.append(dict(section=name,accounts=len(rr),reconciled=sum(r['status']=='reconciled' for r in rr),status='no_source_account' if not rr else 'reconciled_in_scope' if all(r['status']=='reconciled' for r in rr) else 'review_required'))
    notes=[{'code':k,**q['notes'].get(k,{'status':'missing','text':None,'document_id':None})} for k in NOTES]
    totals=lambda rr:{d:money(sum(cents(r['amount']) for r in rr if r['direction']==d)) for d in ('given','received')}
    out=dict(recipe_only=True,production_authorized=False,published=False,complete_etic=False,company_id=co,fiscal_year_id=yr,cutoff=raw['cutoff'],currency='MAD',status='draft_partial',source_sha256=report['source_sha256'],evidence_sha256=st.digest({'documents':raw['documents'],'guarantees':raw['guarantees']}),review_sha256=st.digest(q),closure_request_id=raw['annual']['closure_request_id'],result_request_id=raw['annual']['result']['request_id'],mapping_version=report['mapping_version'],review_reference=q['review_reference'],sections=sections,rows=rows,notes=notes,documents=sorted(docs.values(),key=lambda d:d['document_id']),guarantees={'rows':sorted(gar,key=lambda g:g['guarantee_id']),'selected_totals':totals(gar),'historical_snapshot_verified':False},other_commitments={'rows':q['commitments'],'declared_totals':totals(q['commitments']),'review_document_id':q['commitments_review_document_id'],'completeness_verified':False},excluded_accounts=[{'account_id':t['account_id'],'account_code':t['account_code']} for t in report['account_trace'] if t['account_id'] not in seen],note='Indicative net-account review. Gross underlying items, fixed asset register, document contents and statutory ETIC completeness not verified. Guarantee register is current and selected; no combined commitment totals or historical certification.')
    out['digest']=st.digest(out);return out


def execute(raw,env=None):
    q=parse(raw);documents,guarantees=check_request(q);target=base.target_url(env)
    engine=create_engine(target,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':5},isolation_level='REPEATABLE READ')
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL statement_timeout='60s'"));conn.execute(text("SET LOCAL lock_timeout='10s'"))
            info=conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,pg_has_role(session_user,'diavifin_v5_etic_reader','MEMBER'),rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication FROM pg_roles WHERE rolname=session_user")).one()
            require(info[0]==target.database and info[1]>=150000 and info[2]==target.username==info[3] and info[4] and not any(info[5:]),'Restricted individual reader required')
            require(not conn.execute(text("SELECT to_regclass('public.pilot_records') IS NOT NULL")).scalar_one(),'Pilot forbidden')
            src=conn.execute(text('SELECT cloud4.etic_source(:co,:yr,CAST(:docs AS bigint[]),CAST(:guarantees AS bigint[]))'),{'co':q['company_id'],'yr':q['fiscal_year_id'],'docs':documents,'guarantees':guarantees}).scalar_one()
            return build(q,src)
    finally:engine.dispose()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--recipe-only',action='store_true',required=True);p.add_argument('--input',type=Path,required=True);a=p.parse_args()
    try:
        require(a.input.is_file() and a.input.stat().st_size<=4000000,'Invalid input file');load_project_env(ROOT/'.env');print(json.dumps(execute(a.input.read_text(encoding='utf-8')),ensure_ascii=False));return 0
    except Exception:
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False}));return 2


if __name__=='__main__':raise SystemExit(main())
