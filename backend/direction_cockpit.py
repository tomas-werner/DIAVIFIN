"""RC32.4F: read-only multi-workspace cockpit on one locked revision per dossier."""
from collections import Counter
from decimal import Decimal
from datetime import date
import csv, io, json, zipfile
from fastapi import APIRouter, Depends, Response
from pydantic import Field, StrictInt
from . import collaboration as c, statement_builder as sb, financial_analysis as fa, analytic_budget as ab, tax_calendar as tc, bi_portfolio as bi

router=APIRouter(prefix='/api/collab', tags=['direction-cockpit'])
ENGINE='diavifin.direction-cockpit.rc324f.v1'
NOTE=('Pilotage documentaire, non certifie. Aucun total ni comparaison automatique entre societes ou devises. '
      'Les KPI RC15 et le realise partiel du journal controle ont des bases distinctes. '
      'Budget approuve uniquement, meme periode exacte, classes 6/7 en MAD ; aucune valeur manquante assimilee a zero. '
      'Calendrier fiscal du registre actuel, sans preuve de conformite ni reconstitution historique. '
      'Signaux financiers arithmetiques et alertes fiscales documentaires, sans score de defaillance ni estimation de dette fiscale. '
      'Les exports reprennent la selection complete, et non les filtres locaux.')
KEYS=('CA','EBE','RN','FRNG','BFR','TN','CP','MARGE_NETTE','AUTONOMIE','LIQ_GENERALE','ENDETTEMENT')
class Selection(sb.StrictBody):
    workspace_id:bi.Ident
    receipt_id:bi.Ident
    revision:StrictInt=Field(ge=0,le=2147483646)
    scenario_id:bi.Ident|None=None
class Request(sb.StrictBody):
    selections:list[Selection]=Field(min_length=1,max_length=6)
    as_of:str=Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    horizon_days:StrictInt=Field(default=30,ge=0,le=365)
class Export(Request):
    expected_digest:str=Field(pattern=r'^[a-f0-9]{64}$')

def fail(s,status=422):sb.fail(s,status)

def source_options(space):
    state=json.loads(space['state']);cid=space['company_id'];rec=c.record_map(state)
    receipts=[]
    for r in sb.active(state,sb.BATCH):
        if r.get('company')==cid and (m:=sb.receipt(r)):
            p=m['proof'];receipts.append({'receipt_id':r['id'],'year_id':r.get('year'),'period_id':p['period_id'],'mapping_version':p['mapping_version']})
    scenarios=[ab.brief(r) for r in ab.live(rec,'planning.scenario',cid) if r['status']=='approved']
    return {'revision':space['revision'],'label':space['label'],'receipts':sorted(receipts,key=lambda r:r['receipt_id']),'scenarios':sorted(scenarios,key=lambda r:r['id'])}

@router.get('/direction-cockpit/workspaces')
def workspaces(user=Depends(c.require_user)):
    return bi.workspaces(user)

@router.get('/workspaces/{wid}/direction-cockpit')
def options(wid:str,response:Response,user=Depends(c.require_user)):
    response.headers['Cache-Control']='no-store'
    with c.engine().begin() as conn:
        space,_=c.indexed_read(conn,wid,user);return source_options(space)

# Flat tables with explicit source keys; source, basis and period are never implicit.
SCHEMA={
    'Sources':['source_id','workspace_id','workspace_label','revision','company_id','company','year_id','period_id','period_start','period_end','currency','coverage','receipt_id','source_digest','source_approved','mapping_version','budget_state','scenario_id','budget_digest','budget_comparable','budget_only','actual_only','budget_exclusions','budget_approved_entries','budget_actual_lines','calendar_state','calendar_digest','calendar_tasks','calendar_issues'],
    'Indicateurs':['source_id','code','label','unit','value_4dp','numerator','denominator','multiplier','formula','reason','source_lines','basis'],
    'Budget':['source_id','scenario_id','period_id','account_id','account_code','account_name','project_id','project_code','cost_center_id','cost_center_code','budget','actual','delta','delta_pct','assessment','state','budget_id','actual_line_ids','basis'],
    'Echeances':['source_id','task_id','record_id','obligation_id','tax_code','period_id','kind','due_date','event_date','status','timing','remaining_as_of','responsible_id','issue_codes','basis'],
    'Alertes':['source_id','domain','code','priority','reference','message','action'],
}
NUMERIC={'revision','mapping_version','budget_comparable','budget_only','actual_only','budget_approved_entries','budget_actual_lines','calendar_tasks','calendar_issues','value_4dp','numerator','denominator','multiplier','budget','actual','delta','delta_pct','remaining_as_of'}


def dataset(q,user):
    try:date.fromisoformat(q.as_of)
    except ValueError:fail('Date de suivi invalide.')
    sels=sorted(q.selections,key=lambda s:s.workspace_id)
    if len({s.workspace_id for s in sels})!=len(sels):fail('Un seul recu par dossier.')
    tables={k:[] for k in SCHEMA}
    with c.engine().begin() as conn:
        spaces=[c.indexed_read(conn,s.workspace_id,user)[0] for s in sels]
        for s,sp in zip(sels,spaces):
            if s.revision!=sp['revision']:fail('Dossier modifie : recharger la selection.',409)
            state=json.loads(sp['state']);rec=c.record_map(state);cid=sp['company_id']
            if len(rec)>50000:fail('Dossier trop volumineux.',413)
            meta,statements,accounts=fa.read_source(state,rec,s.receipt_id)
            if meta['company_id']!=cid:fail('Source hors societe.',404)
            _,_,_,period,*_=sb.context(state,meta['balance_snapshot_id']);pid=period['id'];sid=sb.digest([s.workspace_id,s.receipt_id])
            src={'source_id':sid,'workspace_id':s.workspace_id,'workspace_label':sp['label'],'revision':sp['revision'],**{k:meta[k] for k in ('company_id','company','year_id','period_start','period_end','currency','receipt_id','source_digest','source_approved','mapping_version')},'period_id':pid,'coverage':'full' if meta['full_year'] else 'interim','budget_state':'not_selected','scenario_id':s.scenario_id,'budget_digest':None,'budget_comparable':None,'budget_only':None,'actual_only':None,'budget_exclusions':None,'budget_approved_entries':None,'budget_actual_lines':None,'calendar_state':'not_supported_currency','calendar_digest':None,'calendar_tasks':None,'calendar_issues':None}
            tables['Sources'].append(src)
            def alert(domain,code,priority,ref,message,action):
                tables['Alertes'].append(dict(source_id=sid,domain=domain,code=code,priority=priority,reference=ref,message=message,action=action))
            if not meta['source_approved']:alert('finance','SOURCE_UNAPPROVED','review',s.receipt_id,'Balance ou sources non approuvees.','Verifier et valider les sources comptables.')
            for r in fa.metrics(statements):
                if r['code'] not in KEYS:continue
                tables['Indicateurs'].append({'source_id':sid,**{k:r[k] for k in ('code','label','unit','numerator','denominator','multiplier','formula','reason','source_lines')},'value_4dp':r['value'],'basis':'actual_analytical_rc15'})
                x=fa.exact_value(r)
                if x is None:alert('finance','KPI_UNAVAILABLE','review',r['code'],r['reason'],'Controler le denominateur et les sources RC15.')
                elif r['code'] in ('EBE','RN','FRNG','TN','CP') and x<0:alert('finance','NEGATIVE_KPI','priority',r['code'],r['label']+' negatif.','Analyser les causes et le contexte avant decision.')
            if s.scenario_id:
                # Journal-based actual deliberately not represented as the RC15 balance actual.
                budget=ab.report(state,cid,ab.Request(revision=s.revision,scenario_id=s.scenario_id,period_id=pid,plan_type='budget',budget_scope='approved'))
                if budget['period']['start_date']!=meta['period_start'] or budget['period']['end_date']!=meta['period_end'] or budget['year_id']!=meta['year_id'] or budget['currency']!=meta['currency']:fail('Periode ou devise budget/RC15 incompatible.')
                src.update(budget_state='documentary_partial',budget_digest=sb.digest(budget),budget_comparable=budget['counts']['comparable'],budget_only=budget['counts']['budget_only'],actual_only=budget['counts']['actual_only'],budget_exclusions=budget['excluded'],budget_approved_entries=budget['approved_entry_count'],budget_actual_lines=budget['actual_line_count'])
                alert('budget','PARTIAL_JOURNAL','review',s.scenario_id,'Realise partiel du journal controle ; exhaustivite non demontree.','Rapprocher avec la balance et les ecritures hors perimetre.')
                if not budget['rows']:alert('budget','EMPTY_BUDGET_COMPARISON','review',s.scenario_id,'Aucune ligne comparable ou documentee.','Verifier le budget et la periode selectionnes.')
                for r in budget['rows']:
                    tables['Budget'].append({'source_id':sid,'scenario_id':s.scenario_id,'period_id':pid,**{k:r[k] for k in SCHEMA['Budget'] if k not in ('source_id','scenario_id','period_id','basis')},'basis':'approved_budget_vs_controlled_journal'})
                    ref=r['budget_id'] or r['account_id']
                    if r['state']!='comparable':alert('budget','MISSING_SIDE','review',ref,'Budget ou realise absent pour ce compte et ces axes.','Documenter le cote manquant sans supposer un zero.')
                    elif r['assessment']=='unfavorable':alert('budget','UNFAVORABLE_VARIANCE','priority',ref,'Ecart positif sur la convention debit moins credit.','Justifier cet ecart budgetaire au grain exact.')
            else:alert('budget','NOT_SELECTED','review',None,'Aucun scenario budgetaire selectionne.','Selectionner un budget approuve, si disponible.')
            if meta['currency']=='MAD':
                calendar=tc.report(rec,cid,tc.Request(revision=s.revision,year_id=meta['year_id'],as_of=q.as_of,horizon_days=q.horizon_days))
                src.update(calendar_state='documentary',calendar_digest=calendar['digest'],calendar_tasks=len(calendar['tasks']),calendar_issues=len(calendar['issues']))
                for r in calendar['tasks']:
                    tables['Echeances'].append({'source_id':sid,**{k:r[k] for k in SCHEMA['Echeances'] if k not in ('source_id','basis')},'basis':'current_tax_register'})
                    if r['status'] in ('completed','no_amount_due'):continue
                    if r['status']=='completed_late':alert('fiscal','COMPLETED_LATE','review',r['task_id'],'Accomplissement documentaire tardif.','Verifier la preuve et les consequences eventuelles.')
                    elif r['timing'] in ('overdue','due_today','upcoming'):alert('fiscal','DUE_'+r['timing'].upper(),'priority' if r['timing'] in ('overdue','due_today') else 'review',r['task_id'],'Echeance documentaire '+r['timing']+' : '+r['status']+'.','Verifier la situation et les justificatifs.')
                for r in calendar['issues']:alert('fiscal',r['code'],'review',r['record_id'],r['message'],'Examiner le registre fiscal et documenter la correction.')
            else:alert('fiscal','UNSUPPORTED_CURRENCY','review',None,'Calendrier disponible en MAD uniquement.','Verifier les obligations hors perimetre.')
            if sum(len(x) for x in tables.values())>40000:fail('Perimetre trop volumineux pour le cockpit.',413)
    result={'engine':ENGINE,'as_of':q.as_of,'horizon_days':q.horizon_days,'note':NOTE,'summary':{'workspaces':len(sels),'alert_counts':dict(Counter(r['priority'] for r in tables['Alertes'])),'budget_selected':sum(bool(s.scenario_id) for s in sels),'calendar_supported':sum(r['calendar_state']=='documentary' for r in tables['Sources'])},'tables':tables,'production_authorized':False}
    result['digest']=sb.digest(result);return result

@router.post('/direction-cockpit/report',dependencies=[Depends(c.write_guard)])
def report(body:Request,response:Response,user=Depends(c.require_user)):
    response.headers['Cache-Control']='no-store';return dataset(body,user)

@router.post('/direction-cockpit/export',dependencies=[Depends(c.write_guard)])
def export(body:Export,user=Depends(c.require_user)):
    d=dataset(body,user)
    if d['digest']!=body.expected_digest:fail('Empreinte modifiee : recalculer avant export.',409)
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        for name,fields in SCHEMA.items():
            out=io.StringIO(newline='');w=csv.writer(out,delimiter=';',quoting=csv.QUOTE_ALL,lineterminator='\r\n');w.writerow(['dataset_digest',*fields])
            for r in d['tables'][name]:
                def cell(k):
                    v=r[k]
                    if k in NUMERIC and v is not None:
                        # Mapping version may be documentary text, never bypass CSV escaping for arbitrary text.
                        if k=='mapping_version' and not str(v).isdigit():return bi.csv_cell(v)
                        return str(v)
                    return bi.csv_cell(json.dumps(v,ensure_ascii=False,separators=(',',':')) if isinstance(v,(list,dict)) else v)
                w.writerow([d['digest'],*[cell(k) for k in fields]])
            z.writestr(name+'.csv',('\ufeff'+out.getvalue()).encode('utf-8'))
        z.writestr('manifest.json',json.dumps({'engine':ENGINE,'digest':d['digest'],'as_of':d['as_of'],'horizon_days':d['horizon_days'],'note':NOTE,'schema':SCHEMA,'counts':{k:len(v) for k,v in d['tables'].items()},'relationships':[f'Sources.source_id 1:N {k}.source_id' for k in SCHEMA if k!='Sources']},ensure_ascii=False,indent=2))
    return Response(buf.getvalue(),media_type='application/zip',headers={'Content-Disposition':f'attachment; filename="DIAVIFIN_Cockpit_{d["digest"][:12]}.zip"','Cache-Control':'no-store'})
