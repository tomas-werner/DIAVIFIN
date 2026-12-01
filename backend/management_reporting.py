"""RC29.4: read-only management reporting over verified RC15 receipts.
No consolidation, budget blending, posting, or statutory publication.
"""
from collections import Counter, defaultdict
from decimal import Decimal
from typing import Literal
import csv, io, json, zipfile
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field
from . import collaboration as c, statement_builder as sb, financial_analysis as fa, bi_portfolio as bi

router = APIRouter(prefix='/api/collab/management-reporting', tags=['management-reporting'])
VERSION = 'diavifin.management-reporting.v1'
MAX_ACCOUNTS = 10000
MAX_LINKS = 150000

class Selection(sb.StrictBody):
    workspace_id: bi.Ident
    receipt_id: bi.Ident

class Request(sb.StrictBody):
    selections: list[Selection] = Field(min_length=1, max_length=6)

class Export(Request):
    expected_digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    format: Literal['csv','xlsx'] = 'csv'

# Fixed schema, shared by both export formats. Every table carries the same digest.
SCHEMA = {
    'Sources': ['source_id','workspace_id','workspace_label','workspace_revision','company_id','company','receipt_id','statement_snapshot_id','balance_snapshot_id','year_id','period_start','period_end','fiscal_start','fiscal_end','coverage','currency','mapping_version','source_digest','source_approved','source_state','basis'],
    'Indicateurs': ['fact_id','source_id','code','label','group','unit','value','value_exact','state','reason','formula','comparison_key','source_count','basis'],
    'Comptes': ['account_key','source_id','record_id','account_id','account_code','account_name','bucket','amount','amount_exact','rule_id'],
    'Tracabilite': ['fact_id','account_key','source_id'],
    'Etats': ['source_id','line_code','statement_type','side','line_label','unit','amount','amount_exact'],
    'Alertes': ['source_id','fact_id','code','message'],
}
NUMERIC = {'value','amount','workspace_revision','source_count'}
EXACT = {'value_exact','amount_exact'}
UNAVAILABLE = [('CAF','Capacité d’autofinancement','currency','Ventilation des charges et produits non décaissés/encaissés, cessions et reprises nécessaire.'),('DSCR','Couverture du service de la dette','x','Service de la dette et flux disponibles documentés nécessaires.'),('ROIC','Rentabilité du capital investi','pct','Capital investi moyen et résultat opérationnel après impôt documentés nécessaires.'),('DELAIS','Délais du cycle','days','Flux homogènes et encours moyens nécessaires.')]
NOTE = ('États analytiques RC15, non publiés et non certifiés. Une version par dossier. '
        'Aucune somme multisociété ni conversion ; les clés communes indiquent uniquement une compatibilité technique. '
        'Les ratios et rubriques dérivées ne sont pas additifs. Prévisions et réalisé restent séparés. '
        'Les valeurs non calculables restent vides. Les valeurs exactes sont en texte dans les colonnes *_exact ; '
        'la colonne numérique est vide si la précision Excel ne peut pas être garantie.')

def fail(msg, status=422):
    raise HTTPException(status, msg)

def identifier(*parts):
    return sb.digest(list(parts))

def numeric(value):
    """Keep the exact string separately; Excel has a 15-significant-digit limit."""
    if value is None:
        return None
    d = Decimal(value)
    if len(d.normalize().as_tuple().digits) > 15:
        return None
    return format(d, 'f')

def dataset(body, user):
    selections = sorted(body.selections, key=lambda x:x.workspace_id)
    if len({s.workspace_id for s in selections}) != len(selections):
        fail('Une seule version par dossier.')
    tables = {k: [] for k in SCHEMA}
    # Same read gate and deterministic locking order as RC18/RC29.3.
    with c.engine().begin() as conn:
        spaces = [c.indexed_read(conn,s.workspace_id,user)[0] for s in selections]
        for s,sp in zip(selections,spaces):
            state = json.loads(sp['state'])
            meta, statements, accounts = fa.read_source(state,c.record_map(state),s.receipt_id)
            if meta['company_id'] != sp['company_id']:
                fail('Source hors société du dossier.',404)
            sid = identifier(s.workspace_id,s.receipt_id)
            tables['Sources'].append({**{k:meta[k] for k in ('company_id','company','receipt_id','statement_snapshot_id','balance_snapshot_id','year_id','period_start','period_end','fiscal_start','fiscal_end','currency','mapping_version','source_digest','source_approved')},'source_id':sid,'workspace_id':s.workspace_id,'workspace_label':sp['label'],'workspace_revision':sp['revision'],'coverage':'full' if meta['full_year'] else 'interim','source_state':'analytical_draft','basis':'actual_analytical'})
            by_bucket = defaultdict(list)
            seen_accounts=set()
            if len(tables['Comptes'])+len(accounts)>MAX_ACCOUNTS:
                fail('Périmètre trop volumineux : réduire les dossiers pour cet export pilote.')
            for a in sorted(accounts,key=lambda x:x['record_id']):
                aid = identifier(sid,a['record_id'])
                if aid in seen_accounts:fail('Compte source dupliqué.',409)
                seen_accounts.add(aid)
                by_bucket[a['bucket']].append(aid)
                tables['Comptes'].append({'account_key':aid,'source_id':sid,**{k:a[k] for k in ('record_id','account_id','account_code','account_name','bucket','rule_id')},'amount':numeric(a['amount']),'amount_exact':a['amount']})
            if not meta['source_approved']:
                tables['Alertes'].append({'source_id':sid,'fact_id':None,'code':'SOURCE_NON_APPROUVEE','message':'La balance ou ses sources ne sont pas approuvées. Brouillon analytique uniquement.'})
            for r in fa.metrics(statements)+[dict(code=k,label=l,group='Non calculable',unit=u,formula=None,value=None,reason=reason,buckets=[]) for k,l,u,reason in UNAVAILABLE]:
                fid = identifier(sid,r['code'])
                links = sorted({a for bucket in r['buckets'] for a in by_bucket[bucket]})
                if len(tables['Tracabilite'])+len(links)>MAX_LINKS:
                    fail('Traçabilité trop volumineuse : réduire le périmètre.')
                tables['Tracabilite'].extend(dict(fact_id=fid,account_key=a,source_id=sid) for a in links)
                val=r['value']
                cmp=identifier(r['code'],r['unit'],r['formula'],meta['currency'],meta['period_start'],meta['period_end'],meta['fiscal_start'],meta['fiscal_end'],meta['full_year']) if val is not None else None
                tables['Indicateurs'].append({'fact_id':fid,'source_id':sid,**{k:r[k] for k in ('code','label','group','unit','reason','formula')},'value':numeric(val),'value_exact':val,'state':'computed' if val is not None else 'unavailable','comparison_key':cmp,'source_count':len(links),'basis':'actual_analytical'})
                if val is None:
                    tables['Alertes'].append(dict(source_id=sid,fact_id=fid,code='NON_CALCULABLE',message=r['reason']))
                elif r['code'] in ('CP','EBE','REX','RN','FRNG','TN') and Decimal(val)<0:
                    tables['Alertes'].append(dict(source_id=sid,fact_id=fid,code='VALEUR_NEGATIVE',message=r['label']+' négatif : analyser les causes et le contexte.'))
                if val is not None and numeric(val) is None:
                    tables['Alertes'].append(dict(source_id=sid,fact_id=fid,code='PRECISION_EXCEL',message='Valeur exacte disponible en texte, hors précision numérique Excel garantie.'))
            for r in statements:
                tables['Etats'].append({'source_id':sid,**{k:r[k] for k in ('line_code','statement_type','side','line_label','unit')},'amount':numeric(r['amount']),'amount_exact':r['amount']})
        # Digest of the whole data set, including all lineage and revisions.
        fingerprint=sb.digest({'version':VERSION,'tables':tables,'note':NOTE})
        counts=Counter(r['comparison_key'] for r in tables['Indicateurs'] if r['comparison_key'])
        return {'version':VERSION,'digest':fingerprint,'note':NOTE,'summary':{'workspaces':len(spaces),'indicators':len(tables['Indicateurs']),'unavailable':sum(r['state']=='unavailable' for r in tables['Indicateurs']),'alerts':len(tables['Alertes']),'comparison_candidates':sum(n>1 for n in counts.values()),'unapproved_sources':sum(not r['source_approved'] for r in tables['Sources'])},'tables':tables}

@router.get('/workspaces')
def options(user=Depends(c.require_user)):
    return bi.workspaces(user)

@router.post('/report',dependencies=[Depends(c.write_guard)])
def report(body:Request,user=Depends(c.require_user)):
    d=dataset(body,user)
    # Return only management-facing tables; full accounts/lineage are exported together.
    return {**d,'tables':{k:v for k,v in d['tables'].items() if k in ('Sources','Indicateurs','Alertes')}}


def csv_bytes(fields,rows,digest):
    b=io.StringIO(newline='');w=csv.writer(b,delimiter=';',lineterminator='\r\n',quoting=csv.QUOTE_ALL)
    w.writerow(['dataset_digest',*fields])
    for r in rows:
        # Exact signed decimal strings are data, not formulas. Other text is escaped.
        w.writerow([digest,*[(r[k] if k in NUMERIC or k in EXACT else bi.csv_cell(r[k])) for k in fields]])
    return ('\ufeff'+b.getvalue()).encode('utf-8')

def csv_zip(d):
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w',zipfile.ZIP_DEFLATED) as z:
        for name,fields in SCHEMA.items():z.writestr(name+'.csv',csv_bytes(fields,d['tables'][name],d['digest']))
        z.writestr('manifest.json',json.dumps({'version':VERSION,'digest':d['digest'],'note':NOTE,'row_counts':{k:len(v) for k,v in d['tables'].items()},'schema':SCHEMA,'relationships':['Sources.source_id 1:N Indicateurs.source_id','Sources.source_id 1:N Comptes.source_id','Sources.source_id 1:N Etats.source_id','Sources.source_id 1:N Alertes.source_id','Indicateurs.fact_id 1:N Tracabilite.fact_id','Comptes.account_key 1:N Tracabilite.account_key']},ensure_ascii=False,indent=2))
    return b.getvalue()

def xlsx(d):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.table import Table, TableStyleInfo
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.utils import get_column_letter
    w=Workbook();info=w.active;info.title='Notice'
    info.append(['DIAVIFIN RC29.4','Jeu de données de gestion — non certifié'])
    info.append(['Empreinte',d['digest']]);info.append(['Périmètre',NOTE]);info.append(['Relations','Sources → Indicateurs, Comptes, Etats, Alertes. Indicateurs → Tracabilite ; Comptes → Tracabilite (jointure de détail, éviter les chemins de filtrage ambigus).']);info.column_dimensions['A'].width=24;info.column_dimensions['B'].width=110
    from openpyxl.styles import Alignment
    info['B3'].alignment=Alignment(wrap_text=True,vertical='top');info.row_dimensions[3].height=100;info['B4'].alignment=Alignment(wrap_text=True,vertical='top');info.row_dimensions[4].height=42
    for name,fields in SCHEMA.items():
        sh=w.create_sheet(name);cols=['dataset_digest',*fields];sh.append(cols)
        for row_index,r in enumerate(d['tables'][name],2):
            for j,k in enumerate(cols,1):
                v=d['digest'] if k=='dataset_digest' else r[k]
                cell=sh.cell(row_index,j)
                if v is None:continue
                if k in ('period_start','period_end','fiscal_start','fiscal_end'):
                    from datetime import date
                    cell.value=date.fromisoformat(v);cell.number_format='yyyy-mm-dd'
                elif k in NUMERIC and not isinstance(v,int):
                    cell.value=Decimal(v);cell.number_format='#,##0.0000;[Red](#,##0.0000);0.0000'
                elif isinstance(v,(bool,int)):cell.value=v
                else:
                    cell.value=ILLEGAL_CHARACTERS_RE.sub('',str(v));cell.data_type='s'
        sh.freeze_panes='C2'
        for i,k in enumerate(cols,1):sh.column_dimensions[get_column_letter(i)].width=22 if k not in ('label','account_name','message','formula','reason','company','workspace_label') else 42
        if sh.max_row>1:
            tbl=Table(displayName='T_'+name,ref=sh.dimensions);tbl.tableStyleInfo=TableStyleInfo(name='TableStyleMedium2',showRowStripes=True,showColumnStripes=False,showFirstColumn=False,showLastColumn=False);sh.add_table(tbl)
        for cell in sh[1]:cell.font=Font(color='FFFFFF',bold=True);cell.fill=PatternFill('solid',fgColor='173B55')
    for cell in info[1]:cell.font=Font(color='FFFFFF',bold=True);cell.fill=PatternFill('solid',fgColor='173B55')
    b=io.BytesIO();w.save(b);return b.getvalue()

@router.post('/export',dependencies=[Depends(c.write_guard)])
def export(body:Export,user=Depends(c.require_user)):
    d=dataset(body,user)
    if d['digest']!=body.expected_digest:fail('Sources ou révisions modifiées : recalculer avant export.',409)
    content=csv_zip(d) if body.format=='csv' else xlsx(d)
    ext='zip' if body.format=='csv' else 'xlsx'
    media='application/zip' if ext=='zip' else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    return Response(content,media_type=media,headers={'Content-Disposition':f'attachment; filename="DIAVIFIN_Direction_{d["digest"][:12]}.{ext}"','Cache-Control':'no-store'})
