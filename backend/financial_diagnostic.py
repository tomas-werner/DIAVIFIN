"""RC32.4B: comparable annual analytical receipts and exact variation bridges.
No sector benchmarks, annualisation, causality, scoring, or write to the ledger.
"""
from datetime import date, timedelta
from fractions import Fraction
from typing import Annotated, Literal
import csv, io, json
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import Field
from . import collaboration as c, financial_analysis as fa, statement_builder as sb
from .accounting_reference import Strict
from .bi_portfolio import csv_cell
from .vat_declaration_review import Digest

router=APIRouter(prefix='/api/collab',tags=['financial-diagnostic'])
NOTE=('Diagnostic arithmetique de brouillons RC15 annuels, non certifies. Variations annuelles uniquement entre exercices consecutifs de dates homologues et de classement compatible. '
      'Les ajouts/retraits de comptes suspendent les variations des indicateurs concernes et les ponts globaux. Les autres variations restent indicatives, sans retraitement des methodes comptables. '
      'Les ponts sont des decompositions algebriques, pas des causes economiques ni des flux bruts. Un signe positif ou negatif ne constitue pas un score, un seuil sectoriel ou un avis de solvabilite. '
      'Les zeros confirmes ne constituent pas une verification independante; aucune ecriture ni sauvegarde.')
Id=Annotated[str,Field(min_length=1,max_length=128)]
class Request(Strict):
    revision:int=Field(ge=0,le=2147483646,strict=True)
    receipt_ids:list[Id]=Field(min_length=2,max_length=5)
class Export(Request):
    expected_digest:Digest
    dataset:Literal['metrics','bridges','json']='metrics'


def comparison(new,old):
    comp=fa.compare(new,old)
    consecutive=date.fromisoformat(new[0]['period_start'])-date.fromisoformat(old[0]['period_end'])==timedelta(days=1)
    if not consecutive:
        comp['eligible']=False;comp['reasons'].append('Exercices non consecutifs : variation annuelle suspendue.')
    changed=set(comp['accounts_added'])|set(comp['accounts_removed'])
    comp.update(consecutive=consecutive,scope_changed=bool(changed),changed_buckets=sorted({a['bucket'] for a in new[2]+old[2] if a['account_code'] in changed}))
    return comp


def report(state,company_id,ids):
    if len(set(ids))!=len(ids):fa.fail('Recu selectionne plusieurs fois.')
    rec=c.record_map(state);sources=[fa.read_source(state,rec,rid) for rid in ids]
    if any(s[0]['company_id']!=company_id for s in sources):fa.fail('Source hors societe du dossier.',404)
    if any(not s[0]['full_year'] for s in sources):fa.fail('Selectionner exclusivement des exercices complets.')
    if len({s[0]['currency'] for s in sources})!=1:fa.fail('Devises differentes : conversion non implementee.')
    sources.sort(key=lambda s:s[0]['period_start']);meta=[s[0] for s in sources]
    if len({m['year_id'] for m in meta})!=len(meta) or any(a['period_end']>=b['period_start'] for a,b in zip(meta,meta[1:])):fa.fail('Exercices dupliques ou se chevauchant.')
    tables=[];quality=[];signals=[]
    for s in sources:
        rows=fa.metrics(s[1])+fa.vertical(s[1]);quality.append(fa.enrich(rows,s[1],s[2]));tables.append({r['code']:r for r in rows})
        if not s[0]['source_approved']:signals.append({'receipt_id':s[0]['receipt_id'],'code':'SOURCE','kind':'review','message':'Source non entierement approuvee : verifier la balance.'})
        for code in ('CP','EBE','REX','RN','FRNG','TN'):
            if fa.exact_value(tables[-1][code])<0:signals.append({'receipt_id':s[0]['receipt_id'],'code':code,'kind':'negative','message':'Valeur negative : examiner les composantes et le contexte.'})
        liq=fa.exact_value(tables[-1]['LIQ_GENERALE'])
        if liq is not None and liq<1:signals.append({'receipt_id':s[0]['receipt_id'],'code':'LIQ_GENERALE','kind':'arithmetic','message':'Actifs circulants inferieurs aux passifs circulants selon le classement.'})
    pairs=[];bridges=[]
    for i,(old,new) in enumerate(zip(sources,sources[1:])):
        comp=comparison(new,old);pairs.append({'from':old[0]['receipt_id'],'to':new[0]['receipt_id'],**comp})
        if not comp['eligible'] or comp['scope_changed']:
            bridges.append({'from':old[0]['receipt_id'],'to':new[0]['receipt_id'],'status':'withheld','reason':'Comparabilite ou perimetre a documenter.','items':[]});continue
        before,after=tables[i:i+2]
        def delta(code):return fa.exact_value(after[code])-fa.exact_value(before[code])
        # Tax amount is a primitive RC15 line, not its vertical percentage.
        tax=[Fraction(next(x['amount'] for x in s[1] if x['line_code']==fa.B['TAX'])) for s in (old,new)]
        entries=[('RN',[('REX',delta('REX')),('RFIN',delta('RFIN')),('RNC',delta('RNC')),('TAX',tax[0]-tax[1])]),('TN',[('FRNG',delta('FRNG')),('BFR',-delta('BFR'))])]
        items=[]
        for code,components in entries:
            total=delta(code);gap=total-sum((v for _,v in components),Fraction(0))
            if gap:fa.fail('Pont de variation non rapproche : '+code,409)
            items.append({'code':code,'delta':fa.round_exact(total),'gap':fa.round_exact(gap),'components':[{'code':k,'contribution':fa.round_exact(v)} for k,v in components]})
        bridges.append({'from':old[0]['receipt_id'],'to':new[0]['receipt_id'],'status':'reconciled','reason':None,'items':items})
    result=[]
    for code,r in tables[-1].items():
        series=[{'receipt_id':m['receipt_id'],**{k:t[code][k] for k in ('value','numerator','denominator','multiplier','calculation_status','zero_confirmed_buckets')}} for m,t in zip(meta,tables)]
        transitions=[];signs=[]
        for i,pair in enumerate(pairs):
            a,b=fa.exact_value(tables[i][code]),fa.exact_value(tables[i+1][code]);delta=None;growth=None
            status='calculated'
            if not pair['eligible']:status='incompatible'
            elif set(r['buckets'])&set(pair['changed_buckets']):status='scope_changed'
            elif a is None or b is None:status='not_calculable'
            else:
                diff=b-a;delta=fa.round_exact(diff);signs.append((diff>0)-(diff<0))
                if r['unit']=='currency' and a>0:growth=fa.round_exact(diff/a*100)
            transitions.append({'from':pair['from'],'to':pair['to'],'status':status,'delta':delta,'delta_unit':'pp' if r['unit']=='pct' else r['unit'],'growth_pct':growth})
        trend='unavailable' if len(signs)!=len(pairs) else 'stable' if not any(signs) else 'rising' if min(signs)>=0 else 'falling' if max(signs)<=0 else 'mixed'
        result.append({**{k:r[k] for k in ('code','label','unit','group','formula','buckets','source_lines')},'series':series,'transitions':transitions,'trend':trend})
    return {'engine':'diavifin.financial-diagnostic.rc324b.v1','sources':meta,'quality':quality,'comparisons':pairs,'rows':result,'bridges':bridges,'signals':signals,'note':NOTE}


def snapshot(wid,q,user):
    with c.engine().begin() as conn:
        sp,_=c.indexed_read(conn,wid,user)
        if sp['revision']!=q.revision:fa.fail('Revision modifiee : actualiser les sources.',409)
        d=report(json.loads(sp['state']),sp['company_id'],q.receipt_ids)
        d.update(revision=sp['revision'],label=sp['label']);d['digest']=sb.digest(d);return d

@router.post('/workspaces/{wid}/financial-diagnostic/report',dependencies=[Depends(c.write_guard)])
def get_report(wid:str,q:Request,user=Depends(c.require_user)):
    return snapshot(wid,q,user)

@router.post('/workspaces/{wid}/financial-diagnostic/export',dependencies=[Depends(c.write_guard)])
def export_report(wid:str,q:Export,user=Depends(c.require_user)):
    d=snapshot(wid,q,user)
    if d['digest']!=q.expected_digest:fa.fail('Sources ou selection modifiees : recalculer.',409)
    filename='DIAVIFIN_diagnostic_'+q.dataset
    if q.dataset=='json':return Response(json.dumps(d,ensure_ascii=False,indent=2),media_type='application/json',headers={'Content-Disposition':f'attachment; filename="{filename}.json"','Cache-Control':'no-store'})
    buf=io.StringIO(newline='');w=csv.writer(buf,delimiter=';');sources={s['receipt_id']:s for s in d['sources']}
    common=['revision','digest','receipt_id','source_sha256','start','end','currency','source_approved','previous_receipt_id','previous_source_sha256']
    def prefix(cur,prev=None):
        s=sources[cur];p=sources.get(prev,{});return [csv_cell(x) for x in (d['revision'],d['digest'],cur,s['source_digest'],s['period_start'],s['period_end'],s['currency'],s['source_approved'],prev,p.get('source_digest'))]
    if q.dataset=='metrics':
        w.writerow(common+['code','label','group','unit','value','numerator','denominator','multiplier','calculation_status','comparison_status','delta','delta_unit','growth_pct','trend','formula'])
        for r in d['rows']:
            for i,s in enumerate(r['series']):
                t=r['transitions'][i-1] if i else {};w.writerow(prefix(s['receipt_id'],t.get('from'))+[csv_cell(r[k]) for k in ('code','label','group','unit')]+[s[k] for k in ('value','numerator','denominator','multiplier','calculation_status')]+[t.get(k) for k in ('status','delta','delta_unit','growth_pct')]+[r['trend'],csv_cell(r['formula'])])
    else:
        w.writerow(common+['status','bridge','component','contribution','total_delta','gap','reason'])
        for b in d['bridges']:
            if not b['items']:w.writerow(prefix(b['to'],b['from'])+[b['status'],'','','','','',csv_cell(b['reason'])])
            for item in b['items']:
                for x in item['components']:w.writerow(prefix(b['to'],b['from'])+[b['status'],item['code'],x['code'],x['contribution'],item['delta'],item['gap'],''])
    return Response('\ufeff'+buf.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="{filename}.csv"','Cache-Control':'no-store'})
