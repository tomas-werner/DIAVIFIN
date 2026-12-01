"""RC32.2C - annual ETIC workpaper, not a published or statutory statement.
Verified RC15 balance, explicit documentary amounts, no inferred gross flows.
"""
import csv, io, json, re
from decimal import Decimal
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import Field
from . import collaboration as c, financial_analysis as fa, statement_builder as sb
from .accounting_reference import Strict, effective_profile
from .funding_table import reference_ok
from .bi_portfolio import csv_cell

router = APIRouter(prefix='/api/collab', tags=['etic-review'])
ENGINE = 'diavifin.etic-review.rc322c.v1'
ROLL = ('increase', 'decrease')
AGING = ('overdue', 'within_year', 'beyond_year', 'unknown')
SECTIONS = {
    'B2': ('Immobilisations incorporelles et corporelles (22/23)', 1, ROLL),
    'B2bis': ('Amortissements correspondants (282/283)', -1, ROLL),
    'B5': ('Provisions et depreciations (15/45/29/39/49/59)', -1, ROLL),
    'B6': ('Creances clients (342)', 1, AGING),
    'B7': ('Dettes de financement et fournisseurs (14/441)', -1, AGING),
}
NOTES = {'A1':'Methodes comptables','A2':'Derogations','A3':'Changements de methodes',
         'B8':'Suretes donnees ou recues','B9':'Engagements financiers hors bilan',
         'C2':'Affectation du resultat'}
NOTE = ('Papier de travail ETIC partiel, non reglementaire, modele general CGNC, MAD. '
        'Seuls les comptes des prefixes affiches sont rapproches. Soldes normaux orientés par compte, sans compensation. '
        'Les mouvements, echeances et references sont declares par analyste, non verifies sur pieces. '
        'Une concordance ne prouve pas l exhaustivite ni la validite des annexes. '
        'Pas de compte absent assimile a zero, pas de validation, publication ou ecriture.')

class Declaration(Strict):
    amounts: dict[str,str] = Field(min_length=2,max_length=4)
    reference: str = Field(min_length=1,max_length=500)

class Narrative(Strict):
    text: str = Field(min_length=1,max_length=2000)
    reference: str = Field(min_length=1,max_length=500)

class Request(Strict):
    revision: int = Field(ge=0,le=2147483646,strict=True)
    receipt_id: str = Field(min_length=1,max_length=128)
    confirm_general: bool = Field(strict=True)
    declarations: dict[str,Declaration] = Field(default_factory=dict,max_length=sb.MAX_ACCOUNTS)
    notes: dict[str,Narrative] = Field(default_factory=dict,max_length=len(NOTES))

class Export(Request):
    expected_digest: str = Field(pattern=r'^[a-f0-9]{64}$')

def section(code):
    if not re.fullmatch(r'[0-9]{3,20}',code): return None
    for s,prefix in [('B2',('22','23')),('B2bis',('282','283')),('B5',('15','45','29','39','49','59')),('B6',('342',)),('B7',('14','441'))]:
        if code.startswith(prefix): return s
    return None

def report(state,source,q):
    meta,_,mapped=source
    if not meta['full_year'] or meta['currency']!='MAD': fa.fail('Recu annuel en MAD requis.')
    ctx=sb.context(state,meta['balance_snapshot_id']); lines,accounts=ctx[9:11]
    profile=effective_profile(c.record_map(state),meta['company_id'],meta['year_id'],ctx[4],ctx[5])
    if not q.confirm_general or (profile and profile[1]['profile']['standard']!='CGNC'): fa.fail('Confirmer le modele general CGNC ; profil sectoriel ou simplifie non couvert.')
    amounts,issues=sb.check_balance(lines)
    if issues: fa.fail('Balance source incoherente.',409)
    # Only declared, verified RC15 accounts. No second data source or automatic valuation.
    provenance={r['account_id']:r for r in mapped}
    rows=[];excluded=[];seen=set()
    for aid,a in sorted(accounts.items(),key=lambda t:(t[1]['values']['code'],t[0])):
        ac=a['values']['code'];s=section(ac);p=provenance[aid]
        if not s:
            excluded.append({'account_id':aid,'account_code':ac,'bucket':p['bucket'],'record_id':p['record_id']})
            continue
        seen.add(aid);label,sign,keys=SECTIONS[s];od,oc,md,mc,cd,cc=amounts[aid]
        opening=(od-oc)*sign;closing=(cd-cc)*sign;inc,dec=(md,mc) if sign==1 else (mc,md)
        d=q.declarations.get(aid);status='missing';calc=gap=in_gap=out_gap=None;vals=None;unallocated=None
        if d is not None:
            if set(d.amounts)!=set(keys) or not reference_ok(d.reference): fa.fail('Ventilation ou reference invalide : '+ac)
            if any(not re.fullmatch(r'(0|[1-9][0-9]{0,15})(\.[0-9]{1,4})?',v) for v in d.amounts.values()): fa.fail('Montants positifs ou nuls explicites requis : '+ac)
            nums={k:Decimal(v) for k,v in d.amounts.items()};vals={k:fa.fmt(nums[k]) for k in keys}
            if keys==ROLL:
                calc=opening+nums['increase']-nums['decrease']
                # Net balance alone cannot validate gross flows; compare both directions
                # to the balance movements, which must have the same declared perimeter.
                in_gap=nums['increase']-inc;out_gap=nums['decrease']-dec
                gross_match=in_gap==0 and out_gap==0
                gap=calc-closing
                status='matched' if gap==0 and gross_match else 'gap'
            else:
                calc=sum(nums.values(),Decimal(0));gap=calc-closing;unallocated=nums['unknown']
                status='gap' if gap else 'unallocated' if unallocated else 'matched'
        if closing<0 or (keys==ROLL and (opening<0 or (calc is not None and calc<0))): status='abnormal_sign'
        rows.append(dict(section=s,section_label=label,account_id=aid,account_code=ac,account_name=a['values'].get('name'),record_id=p['record_id'],bucket=p['bucket'],
            opening=fa.fmt(opening),closing=fa.fmt(closing),movement_in=fa.fmt(inc),movement_out=fa.fmt(dec),fields=list(keys),
            declared=vals,reference=d.reference if d else None,calculated=fa.fmt(calc),gap=fa.fmt(gap),movement_in_gap=fa.fmt(in_gap),movement_out_gap=fa.fmt(out_gap),unallocated=fa.fmt(unallocated),status=status))
    if set(q.declarations)-seen: fa.fail('Compte declare absent du perimetre ETIC.')
    if set(q.notes)-set(NOTES): fa.fail('Rubrique narrative inconnue.')
    notes=[]
    for k,label in NOTES.items():
        n=q.notes.get(k)
        if n and (not reference_ok(n.reference) or not n.text.strip()): fa.fail('Note ou reference manquante : '+k)
        notes.append(dict(code=k,label=label,text=n.text if n else None,reference=n.reference if n else None,status='documented' if n else 'missing'))
    sections=[]
    for s,(label,_,_) in SECTIONS.items():
        rr=[r for r in rows if r['section']==s]
        sections.append(dict(code=s,label=label,accounts=len(rr),matched=sum(r['status']=='matched' for r in rr),
            status='no_source_account' if not rr else 'matched_in_scope' if all(r['status']=='matched' for r in rr) else 'review_required'))
    d=dict(engine=ENGINE,revision=q.revision,source=meta,rows=rows,sections=sections,notes=notes,excluded_accounts=excluded,
        remaining_annexes=['B1','B3','B4','B10','B11','B12','B13','B14','B15 (selon applicable)','C1','C3','C4','C5'],
        complete_etic=False,published=False,evidence_independently_verified=False,note=NOTE)
    d['digest']=sb.digest(d);return d

def snapshot(wid,q,user):
    with c.engine().begin() as conn:
        sp,_=c.indexed_read(conn,wid,user)
        if sp['revision']!=q.revision: fa.fail('Dossier modifie : actualiser et recalculer.',409)
        state=json.loads(sp['state']);src=fa.read_source(state,c.record_map(state),q.receipt_id)
        if src[0]['company_id']!=sp['company_id']: fa.fail('Source hors societe.',404)
        return report(state,src,q)

@router.post('/workspaces/{wid}/financial-analysis/etic',dependencies=[Depends(c.write_guard)])
def preview(wid:str,q:Request,user=Depends(c.require_user)):
    return Response(json.dumps(snapshot(wid,q,user),ensure_ascii=False),media_type='application/json',headers={'Cache-Control':'no-store'})

@router.post('/workspaces/{wid}/financial-analysis/etic-export',dependencies=[Depends(c.write_guard)])
def export(wid:str,q:Export,user=Depends(c.require_user)):
    d=snapshot(wid,q,user)
    if d['digest']!=q.expected_digest: fa.fail('Selection ou declarations modifiees : recalculer avant export.',409)
    s=d['source'];buf=io.StringIO(newline='');w=csv.writer(buf,delimiter=';',quoting=csv.QUOTE_ALL)
    w.writerow(['revision','digest','company_id','receipt_id','source_sha256','period_end','currency','source_approved','kind','section','account_id','account_code','record_id','label','opening','closing','movement_in','movement_out','increase','decrease','overdue','within_year','beyond_year','unknown','calculated','gap','movement_in_gap','movement_out_gap','status','reference','text'])
    common=[d['revision'],d['digest'],s['company_id'],s['receipt_id'],s['source_digest'],s['period_end'],s['currency'],s['source_approved']]
    def emit(*fields):
        assert len(fields)==23
        w.writerow([csv_cell(v) for v in common]+[csv_cell(v) if i not in range(6,20) else (v if v is not None else '') for i,v in enumerate(fields)])
    for r in d['rows']:
        vals=r['declared'] or {}
        emit('account',r['section'],r['account_id'],r['account_code'],r['record_id'],r['account_name'],r['opening'],r['closing'],r['movement_in'],r['movement_out'],*(vals.get(k) for k in ROLL+AGING),r['calculated'],r['gap'],r['movement_in_gap'],r['movement_out_gap'],r['status'],r['reference'],'')
    for r in d['sections']:
        emit('section',r['code'],'','','',r['label'],*(['']*14),r['status'],'','')
    for n in d['notes']:
        emit('note',n['code'],'','','',n['label'],*(['']*14),n['status'],n['reference'],n['text'])
    for r in d['excluded_accounts']:
        emit('excluded','',r['account_id'],r['account_code'],r['record_id'],r['bucket'],*(['']*14),'outside_scope','','')
    for k in d['remaining_annexes']:
        emit('remaining',k,'','','','',*(['']*14),'not_implemented','','')
    emit('disclaimer','','','','','',*(['']*14),'partial_not_published','',d['note'])
    return Response('\ufeff'+buf.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="DIAVIFIN_etic_workpaper.csv"','Cache-Control':'no-store'})
