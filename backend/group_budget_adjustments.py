"""Read-only, explicitly documented reciprocal budget adjustments."""
from collections import defaultdict
from decimal import Decimal
import json
from typing import Literal
from pydantic import Field, StrictStr, StrictBool
from . import budget_builder as b, statement_builder as sb, group_review as gr
from . import group_budget as gb, pilot_budget_exports as ex

Z=Decimal(0)
BASES=('budget','actual','forecast')
PREFIXES={'operating':(('711','712'),('611','612','613','614')),
          'financial_interest':(('738',),('631',))}
HASH='^[a-f0-9]{64}$'
MONEY=r'^\d{1,12}(\.\d{1,4})?$'
NOTE=('Papier de travail non certifie. Elimination symetrique des montants egaux declares, sur deux societes et un meme mois. '
      'Les ecarts ne sont pas elimines. Les references documentaires sont declarees et non verifiees. '
      'Les valeurs inconnues restent inconnues. Le rolling et les ecarts sont recalcules. '
      'Aucun retraitement des stocks, marges internes, participations ou dettes en principal. Aucune ecriture comptable.')

class Match(b.StrictBody):
    reference:StrictStr=Field(min_length=1,max_length=128)
    kind:Literal['operating','financial_interest']
    basis:Literal['budget','actual','forecast']
    revenue_line_key:StrictStr=Field(pattern=HASH)
    expense_line_key:StrictStr=Field(pattern=HASH)
    revenue_amount:StrictStr=Field(pattern=MONEY,max_length=17)
    expense_amount:StrictStr=Field(pattern=MONEY,max_length=17)
    revenue_evidence:StrictStr=Field(min_length=1,max_length=240)
    expense_evidence:StrictStr=Field(min_length=1,max_length=240)

class Request(b.StrictBody):
    portfolio:gb.Portfolio
    gross_digest:StrictStr=Field(pattern=HASH)
    confirm_reciprocity:StrictBool=False
    matches:list[Match]=Field(default_factory=list,max_length=200)

class Export(Request):
    expected_digest:StrictStr=Field(pattern=HASH)
    format:Literal['xlsx','csv']='xlsx'

SCHEMA={
    'Source':{**gb.SCHEMA['Source'],**ex.fields('gross_digest',integer='match_count applied_count difference_count',boolean='reciprocity_declared')},
    'Members':gb.SCHEMA['Members'],'Periods':gb.SCHEMA['Periods'],
    'Matches':ex.fields('reference kind basis month_key revenue_line_key expense_line_key revenue_workspace_id expense_workspace_id revenue_account_code expense_account_code revenue_evidence expense_evidence status',money='revenue_amount expense_amount difference eliminated'),
    'AdjustedDetail':{**gb.SCHEMA['BudgetDetail'],**ex.fields('line_key',money='gross_budget gross_actual gross_forecast gross_rolling_forecast eliminated_budget eliminated_actual eliminated_forecast eliminated_rolling_forecast')},
    'GrossGroupMonthly':gb.SCHEMA['GroupMonthly'],'NetGroupMonthly':gb.SCHEMA['GroupMonthly'],
    'GrossGroupTotals':gb.SCHEMA['GroupTotals'],'NetGroupTotals':gb.SCHEMA['GroupTotals'],
    'ActualExclusions':gb.SCHEMA['ActualExclusions']}
REL=['Members.workspace_id 1:N AdjustedDetail.workspace_id','Periods.month_key 1:N AdjustedDetail.month_key',
     'Periods.month_key 1:N Matches.month_key','Periods.month_key 1:N GrossGroupMonthly.month_key','Periods.month_key 1:N NetGroupMonthly.month_key']

def line_key(row):
    return sb.digest([row[k] for k in ('workspace_id','source_period_id','account_id','project_id','cost_center_id')])

def adjust(gross,matches,confirmed):
    if gross['kind']!='group_budget' or gross['production_authorized'] is not False:b.fail('Source incompatible.',409)
    if matches and not confirmed:b.fail('Confirmer les operations reciproques et les justificatifs declares.')
    src=gross['tables'];rows=src['BudgetDetail'];by_key={line_key(r):r for r in rows}
    if len(by_key)!=len(rows):b.fail('Grain source non unique.',503)
    used=defaultdict(lambda:Z);applied=defaultdict(lambda:Z);refs=set();evidence=set();out=[]
    for m in sorted(matches,key=lambda x:gr.key(x.reference)):
        ref=gr.text_required(m.reference);rk=gr.key(ref)
        if rk in refs:b.fail('Reference de rapprochement en double.')
        refs.add(rk)
        a=by_key.get(m.revenue_line_key);z=by_key.get(m.expense_line_key)
        if not a or not z:b.fail('Ligne source absente du perimetre.')
        if a['workspace_id']==z['workspace_id'] or a['month_key']!=z['month_key']:b.fail('Deux societes distinctes et un meme mois requis.')
        ap,zp=PREFIXES[m.kind]
        if not a['account_code'].startswith(ap) or not z['account_code'].startswith(zp):b.fail('Comptes incompatibles avec la nature.')
        va,vz=Decimal(m.revenue_amount),Decimal(m.expense_amount)
        ea,ez=gr.text_required(m.revenue_evidence),gr.text_required(m.expense_evidence)
        for key,row,value,proof,sign in ((m.revenue_line_key,a,va,ea,-1),(m.expense_line_key,z,vz,ez,1)):
            original=row.get(m.basis)
            if original is None:b.fail('Montant source inconnu.')
            if m.basis=='actual' and not json.loads(row['actual_line_ids']):b.fail('Realise sans lignes comptables controlees.')
            ek=(row['workspace_id'],m.basis,gr.key(proof))
            if ek in evidence:b.fail('Justificatif deja utilise.')
            evidence.add(ek);usage=(key,m.basis);used[usage]+=value
            if value<=0 or Decimal(original)*sign<=0 or used[usage]>Decimal(original)*sign:b.fail('Signe incompatible ou surallocation.')
        amount=va if va==vz else Z
        for key in (m.revenue_line_key,m.expense_line_key):applied[key,m.basis]+=amount
        out.append(dict(reference=ref,kind=m.kind,basis=m.basis,month_key=a['month_key'],
            revenue_line_key=m.revenue_line_key,expense_line_key=m.expense_line_key,
            revenue_workspace_id=a['workspace_id'],expense_workspace_id=z['workspace_id'],
            revenue_account_code=a['account_code'],expense_account_code=z['account_code'],
            revenue_evidence=ea,expense_evidence=ez,revenue_amount=b.fmt(va),expense_amount=b.fmt(vz),
            difference=b.fmt(va-vz),eliminated=b.fmt(amount),status='matched_declared' if amount else 'difference_not_eliminated'))
    adjusted=[];before_sum=defaultdict(lambda:Z);after_sum=defaultdict(lambda:Z)
    for key,row in by_key.items():
        r=dict(row,line_key=key);sign=1 if row['account_code'].startswith('6') else -1
        for basis in BASES:
            value=row[basis];amount=applied[key,basis]
            r['gross_'+basis]=value
            r['eliminated_'+basis]=b.fmt(amount) if value is not None else None
            r[basis]=b.fmt(Decimal(value)-sign*amount) if amount else value
        rolling=row['rolling_source']
        if rolling not in ('actual','forecast') or row['rolling_forecast']!=row[rolling]:b.fail('Rolling brut incoherent.',503)
        r['gross_rolling_forecast']=row['rolling_forecast'];r['rolling_forecast']=r[rolling]
        r['eliminated_rolling_forecast']=r['eliminated_'+rolling]
        for metric,left in (('actual_delta','actual'),('forecast_delta','forecast'),('rolling_delta','rolling_forecast')):
            lv,bv=r[left],r['budget']
            delta=Decimal(lv)-Decimal(bv) if lv is not None and bv is not None else None
            r[metric]=b.fmt(delta);r[metric+'_pct']=b.fmt(delta/abs(Decimal(bv))*100) if delta is not None and Decimal(bv)!=0 else None
        for basis in gb.VALUES:
            if (row[basis] is None)!=(r[basis] is None):b.fail('Couverture modifiee.',503)
            if row[basis] is not None:
                before_sum[row['month_key'],basis]+=Decimal(row[basis]);after_sum[r['month_key'],basis]+=Decimal(r[basis])
        adjusted.append(ex.pick(r,SCHEMA['AdjustedDetail']))
    if dict(before_sum)!=dict(after_sum):b.fail('Conservation du resultat net non respectee.',503)
    count=len(src['Members']);monthly=[];totals=[];ytd=set();by_month=defaultdict(list)
    for r in adjusted:by_month[r['month_key']].append(r)
    for p in src['Periods']:
        month=p['month_key']
        if p['actual_in_scope']:ytd.add(month)
        monthly.extend(dict(month_key=month,**x) for x in gb.summarize(by_month[month],count))
    for horizon,rs in (('full_horizon',adjusted),('year_to_date',[r for r in adjusted if r['month_key'] in ytd])):
        totals.extend(dict(horizon=horizon,**x) for x in gb.summarize(rs,count))
    source=dict(src['Source'][0],gross_digest=gross['digest'],note=NOTE,match_count=len(out),
        applied_count=sum(x['status']=='matched_declared' for x in out),difference_count=sum(x['status']=='difference_not_eliminated' for x in out),
        reciprocity_declared=confirmed,intercompany_eliminated=any(x['status']=='matched_declared' for x in out))
    return ex.finish('group_budget_adjusted',SCHEMA,dict(Source=[source],Members=src['Members'],Periods=src['Periods'],Matches=out,
        AdjustedDetail=adjusted,GrossGroupMonthly=src['GroupMonthly'],NetGroupMonthly=monthly,
        GrossGroupTotals=src['GroupTotals'],NetGroupTotals=totals,ActualExclusions=src['ActualExclusions']),REL,NOTE)

def dataset(body,user,conn=None):
    gross=gb.dataset(body.portfolio,user,conn=conn)
    if gross['digest']!=body.gross_digest:b.fail('Budget brut modifie : recharger le perimetre.',409)
    return adjust(gross,body.matches,body.confirm_reciprocity)
