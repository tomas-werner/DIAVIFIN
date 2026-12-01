"""RC32.2B: funding workpaper based on two verified RC15 analytical receipts.
Balances give net variations, not gross stable flows. Gross flow assertions
are optional, documentary, never inferred or independently certified.
"""
from datetime import date, timedelta
from decimal import Decimal
import csv, io, json
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import Field
from . import collaboration as c, financial_analysis as fa, statement_builder as sb
from .advanced_finance import Evidence
from .accounting_reference import Strict
from .bi_portfolio import csv_cell

router = APIRouter(prefix='/api/collab', tags=['funding-table'])
ENGINE = 'diavifin.funding-table.rc322b.v1'
ZERO = Decimal(0)
FIELDS = {
    'caf': ('CAF documentee (signee)', 1),
    'dividends': ('Distributions de dividendes', -1),
    'disposals': ('Cessions et reductions des immobilisations', 1),
    'equity_increase': ('Augmentations des capitaux propres et assimiles', 1),
    'new_debt': ('Augmentations des dettes de financement', 1),
    'other_resources': ('Autres ressources stables justifiees', 1),
    'acquisitions': ('Acquisitions et augmentations des immobilisations', -1),
    'equity_reduction': ('Remboursements des capitaux propres', -1),
    'debt_repayment': ('Remboursements des dettes de financement', -1),
    'other_uses': ('Autres emplois stables justifies', -1),
}
NOTE = ('Papier de travail analytique non reglementaire, inspire du modele normal CGNC. '
        'Variations nettes sur bilans RC15 reconstitues avant cloture des comptes de resultat. '
        'Flux stables de N declares par analyste, hors virements internes et ecarts de conversion, non verifies independamment. '
        'Aucun flux brut deduit des variations nettes; aucun flux N-1 fourni. '
        'Les sous-totaux FRF/BFG/TN ne sont pas a additionner aux masses elementaires. '
        'Une concordance arithmetique ne prouve ni exhaustivite, ni conformite, ni approbation.')

class Request(Strict):
    revision: int = Field(ge=0, le=2147483646, strict=True)
    receipt_id: str = Field(min_length=1, max_length=128)
    previous_id: str = Field(min_length=1, max_length=128)
    scope_reference: str = Field(min_length=1, max_length=500)
    confirm_scope: bool = Field(strict=True)
    flows: dict[str, Evidence] | None = Field(default=None, max_length=len(FIELDS))

class Export(Request):
    expected_digest: str = Field(pattern=r'^[a-f0-9]{64}$')

def reference_ok(s):
    return bool(s.strip()) and not any(ord(ch)<32 for ch in s)

def masses(statements):
    v = {x['line_code']: Decimal(x['amount']) for x in statements}
    def get(k): return v[fa.B.get(k,k)]
    fp = get('DF_EQUITY')+get('DEBT')+get('STABLE_OTHER')
    ai = get('FIXED')
    ac = sum((get(k) for k in ('STOCK','CLIENT','OCA','NOCA')),ZERO)
    pc = sum((get(k) for k in ('SUPPLIER','OCL','NOCL')),ZERO)
    ta,tp = get('CASH_A'),get('CASH_L')
    if ai+ac+ta != get('RC15_TOTAL_ASSETS') or fp+pc+tp != get('RC15_TOTAL_LIABS') or ai+ac+ta != fp+pc+tp:
        fa.fail('Bilan source desequilibre ou masses incoherentes.',409)
    return {'FP':fp,'AI':ai,'FRF':fp-ai,'AC':ac,'PC':pc,'BFG':ac-pc,'TA':ta,'TP':tp,'TN':ta-tp}

ROWS = [('FP','Financement permanent',1,'mass'),('AI','Actif immobilise net',-1,'mass'),
        ('FRF','Fonds de roulement fonctionnel',1,'subtotal'),('AC','Actif circulant hors tresorerie',-1,'mass'),
        ('PC','Passif circulant hors tresorerie',1,'mass'),('BFG','Besoin de financement global',-1,'subtotal'),
        ('TA','Tresorerie-actif',-1,'mass'),('TP','Tresorerie-passif',1,'mass'),('TN','Tresorerie nette',-1,'subtotal')]

def split(signed_resource):
    return max(-signed_resource,ZERO),max(signed_resource,ZERO)

def row(code,label,kind,now,old,direction):
    delta=now-old;use,res=split(delta*direction)
    return dict(code=code,label=label,kind=kind,current=fa.fmt(now),previous=fa.fmt(old),delta=fa.fmt(delta),employment=fa.fmt(use),resource=fa.fmt(res))

def flow_row(code,label,signed,origin,reference=None):
    use,res=split(signed)
    return dict(code=code,label=label,employment=fa.fmt(use),resource=fa.fmt(res),origin=origin,reference=reference)

def report(current,prior,q):
    a,sa,_=current;b,sb_,_=prior
    comp=fa.compare(current,prior)
    if (not comp['eligible'] or not a['full_year'] or not b['full_year'] or a['year_id']==b['year_id'] or
        date.fromisoformat(b['period_end'])+timedelta(days=1)!=date.fromisoformat(a['period_start']) or a['currency']!='MAD'):
        fa.fail('Deux exercices annuels consecutifs, meme societe, MAD et classifications compatibles requis. '+ ' '.join(comp['reasons']))
    if not q.confirm_scope or not reference_ok(q.scope_reference):fa.fail('Confirmer et documenter le perimetre comparable.')
    x,y=masses(sa),masses(sb_);d={k:x[k]-y[k] for k in x}
    gaps={'current':x['FRF']-x['BFG']-x['TN'],'previous':y['FRF']-y['BFG']-y['TN'],'variation':d['FRF']-d['BFG']-d['TN']}
    if any(gaps.values()):fa.fail('Identite financiere non respectee.',409)
    # Only the three subtotal rows enter this control; never double-count masses.
    total_use,total_res=map(sum,zip(*(split(d[k]*sign) for k,sign in [('FRF',1),('BFG',-1),('TN',-1)])))
    detail=None
    if q.flows is not None:
        if set(q.flows)!=set(FIELDS):fa.fail('Renseigner toutes les rubriques de flux, zeros explicites et references inclus.')
        if any(not reference_ok(e.reference) for e in q.flows.values()):fa.fail('Reference documentaire invalide.')
        vals={k:Decimal(e.amount) for k,e in q.flows.items()}
        if any(v<0 for k,v in vals.items() if k!='caf'):fa.fail('Seule la CAF peut etre negative; autres montants positifs ou nuls.')
        af=vals['caf']-vals['dividends']
        stable=[flow_row('AF','Autofinancement net des distributions',af,'calculated_assertions')]
        for k,(label,sign) in FIELDS.items():
            if k not in ('caf','dividends'):stable.append(flow_row(k,label,vals[k]*sign,'analyst_assertion',q.flows[k].reference))
        stable_use=sum((Decimal(r['employment']) for r in stable),ZERO);stable_res=sum((Decimal(r['resource']) for r in stable),ZERO)
        rows=stable+[flow_row('BFG','Variation nette du BFG',-d['BFG'],'verified_balance'),flow_row('TN','Variation nette de la tresorerie',-d['TN'],'verified_balance')]
        use=sum((Decimal(r['employment']) for r in rows),ZERO);res=sum((Decimal(r['resource']) for r in rows),ZERO)
        gap=stable_res-stable_use-d['FRF']
        detail={'inputs':[dict(code=k,label=FIELDS[k][0],amount=fa.fmt(vals[k]),reference=q.flows[k].reference,origin='analyst_assertion') for k in FIELDS],
            'autofinancing':fa.fmt(af),'rows':rows,'stable_employment':fa.fmt(stable_use),'stable_resource':fa.fmt(stable_res),
            'stable_net':fa.fmt(stable_res-stable_use),'frf_gap':fa.fmt(gap),'total_employment':fa.fmt(use),'total_resource':fa.fmt(res),
            'total_gap':fa.fmt(res-use),'reconciled':gap==0 and res==use,'period_role':'current','evidence_independently_verified':False}
    result={'engine':ENGINE,'revision':q.revision,'source':a,'previous_source':b,'comparison':comp,'scope_reference':q.scope_reference,
        'rows':[row(k,label,kind,x[k],y[k],sign) for k,label,sign,kind in ROWS],
        'checks':{k:fa.fmt(v) for k,v in gaps.items()},'summary_employment':fa.fmt(total_use),'summary_resource':fa.fmt(total_res),
        'flows':detail,'flow_state':'not_documented' if detail is None else 'reconciled' if detail['reconciled'] else 'gap',
        'published':False,'note':NOTE}
    result['digest']=sb.digest(result);return result

def snapshot(wid,q,user):
    with c.engine().begin() as conn:
        sp,_=c.indexed_read(conn,wid,user)
        if sp['revision']!=q.revision:fa.fail('Dossier modifie : actualiser et recalculer.',409)
        state=json.loads(sp['state']);rec=c.record_map(state)
        a=fa.read_source(state,rec,q.receipt_id);b=fa.read_source(state,rec,q.previous_id)
        if any(t[0]['company_id']!=sp['company_id'] for t in (a,b)):fa.fail('Source hors societe.',404)
        return report(a,b,q)

@router.post('/workspaces/{wid}/financial-analysis/funding',dependencies=[Depends(c.write_guard)])
def preview(wid:str,q:Request,user=Depends(c.require_user)):
    return Response(json.dumps(snapshot(wid,q,user),ensure_ascii=False),media_type='application/json',headers={'Cache-Control':'no-store'})

@router.post('/workspaces/{wid}/financial-analysis/funding-export',dependencies=[Depends(c.write_guard)])
def export(wid:str,q:Export,user=Depends(c.require_user)):
    d=snapshot(wid,q,user)
    if d['digest']!=q.expected_digest:fa.fail('Selection ou flux modifies : recalculer avant export.',409)
    a,b=d['source'],d['previous_source'];buf=io.StringIO(newline='');w=csv.writer(buf,delimiter=';',quoting=csv.QUOTE_ALL)
    w.writerow(['revision','digest','company_id','receipt_n','sha256_n','start_n','end_n','approved_n','receipt_n1','sha256_n1','start_n1','end_n1','approved_n1','currency','scope_reference','flow_state','note','kind','code','label','current','previous','delta','employment','resource','origin','reference'])
    common=[d['revision'],d['digest'],a['company_id'],a['receipt_id'],a['source_digest'],a['period_start'],a['period_end'],a['source_approved'],b['receipt_id'],b['source_digest'],b['period_start'],b['period_end'],b['source_approved'],a['currency'],d['scope_reference'],d['flow_state'],d['note']]
    common=[csv_cell(v) for v in common]
    for r in d['rows']:
        w.writerow(common+[r['kind'],r['code'],r['label'],r['current'],r['previous'],r['delta'],r['employment'],r['resource'],'verified_rc15',''])
    w.writerow(common+['summary_total','TOTAL','FRF/BFG/TN uniquement','','','',d['summary_employment'],d['summary_resource'],'calculated',''])
    if d['flows'] is not None:
        for r in d['flows']['inputs']:w.writerow(common+['input',r['code'],r['label'],r['amount'],'','','','',r['origin'],csv_cell(r['reference'])])
        for r in d['flows']['rows']:w.writerow(common+['flow',r['code'],r['label'],'','','',r['employment'],r['resource'],r['origin'],csv_cell(r['reference'])])
        for k in ('autofinancing','stable_net','frf_gap','total_gap'):w.writerow(common+['control',k,k,d['flows'][k],'','','','','calculated',''])
        w.writerow(common+['flow_total','TOTAL','Flux documentes et variations nettes','','','',d['flows']['total_employment'],d['flows']['total_resource'],'calculated',''])
    return Response('\ufeff'+buf.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="DIAVIFIN_funding_workpaper.csv"','Cache-Control':'no-store'})
