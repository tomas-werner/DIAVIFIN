"""RC22 structural grid: bounded typed queries over the verified pilot index.
No dynamic SQL, no new storage, no business writes. Keep the pilot authoritative.
"""
import json
import re
import unicodedata
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext

from fastapi import HTTPException
from sqlalchemy import select
from .customization_controls import catalog

MAX_CANDIDATES = 30000
NUMERIC = {'amount', 'number', 'decimal', 'percent'}
TEXT = {'text', 'textarea'}
EXACT_TEXT = {'relation', 'select'}
COMPARABLE = NUMERIC | {'date', 'datetime'}
SUPPORTED = TEXT | EXACT_TEXT | COMPARABLE | {'checkbox'}
EMPTY_OPS = {'empty', 'not_empty'}
COMPARE_OPS = {'eq', 'ne', 'gt', 'gte', 'lt', 'lte'}


def fail(message):
    raise HTTPException(422, message)


def form_fields(state, code):
    forms = [*catalog()['forms'], *state.get('customForms', [])]
    form = next((f for f in forms if f['code'] == code), None)
    if form is None:
        fail('Formulaire inconnu.')
    return {f['key']: f for f in [*form['fields'], *state.get('customFields', {}).get(code, [])]}


def operations(typ):
    if typ in COMPARABLE:
        return COMPARE_OPS | EMPTY_OPS
    if typ in TEXT:
        return {'eq', 'ne', 'contains'} | EMPTY_OPS
    if typ in EXACT_TEXT or typ == 'checkbox':
        return {'eq', 'ne'} | EMPTY_OPS
    return set()


def blank(value):
    return value is None or isinstance(value, str) and value == ''


def normalize(value):
    return ''.join(c for c in unicodedata.normalize('NFD', value) if not unicodedata.combining(c)).casefold()


def typed(typ, value, *, query=False):
    """Return a comparable exact value, or None for missing/invalid input."""
    if blank(value):
        return None
    try:
        if typ in NUMERIC:
            if type(value) is bool or not isinstance(value, (str, int, Decimal)):
                return None
            token = str(value)
            if query:
                token = token.replace(',', '.')
                if not re.fullmatch(r'[+-]?(?:\d+(?:\.\d+)?|\.\d+)', token):
                    return None
            if len(token) > 160:
                return None
            d = Decimal(token)
            return d if d.is_finite() and abs(d.adjusted()) <= 1000 and abs(d.as_tuple().exponent) <= 1100 else None
        if typ in TEXT | EXACT_TEXT:
            if not isinstance(value, str):
                return None
            return normalize(value) if typ in TEXT else value
        if typ == 'checkbox':
            if query:
                return {'true': True, 'false': False}.get(value)
            return value if type(value) is bool else None
        if typ == 'date' and isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            return date.fromisoformat(value)
        if typ == 'datetime' and isinstance(value, str):
            d = datetime.fromisoformat(value.replace('Z', '+00:00'))
            return d.astimezone(timezone.utc) if d.tzinfo is not None else None
    except (ValueError, TypeError, InvalidOperation, OverflowError):
        pass
    return None


def prepare(fields, field, operator, value, sort_field):
    if not field and (operator or value is not None):
        fail('Choisir une colonne de filtre.')
    if field:
        if field not in fields or operator not in operations(fields[field]['type']):
            fail('Colonne ou opérateur de filtre non autorisé.')
        typ = fields[field]['type']
        if operator in EMPTY_OPS:
            if value not in (None, ''):
                fail('Le filtre vide/non vide ne prend pas de valeur.')
            target = None
        else:
            target = typed(typ, value, query=True)
            if target is None:
                fail('Valeur du filtre invalide pour ce type de colonne.')
    else:
        typ, target = None, None
    if sort_field and (sort_field not in fields or fields[sort_field]['type'] not in SUPPORTED):
        fail('Colonne de tri non autorisée.')
    return typ, target, fields[sort_field]['type'] if sort_field else None


def matches(raw, typ, operator, target):
    if operator == 'empty':
        return blank(raw)
    if operator == 'not_empty':
        return not blank(raw)
    v = typed(typ, raw)
    if v is None:
        return False  # missing/invalid never satisfies comparison, including !=
    if operator == 'contains':
        return target in v
    return {'eq': lambda: v == target, 'ne': lambda: v != target,
            'gt': lambda: v > target, 'gte': lambda: v >= target,
            'lt': lambda: v < target, 'lte': lambda: v <= target}[operator]()


def exact_payload(payload):
    return json.loads(payload, parse_float=Decimal)


def serialize_record(r, fields=None):
    out = {'form_code': r['form_code'], 'revision': r['revision'], 'record': json.loads(r['payload'])}
    if fields is not None:
        values = exact_payload(r['payload'])['values']
        # Preserve numeric lexemes from persisted JSON for display. Do not change
        # the legacy record contract or claim to recover earlier JS rounding.
        out['exact_values'] = {key: str(values[key]) for key, f in fields.items()
                               if f['type'] in NUMERIC and key in values
                               and type(values[key]) is not bool
                               and isinstance(values[key], (str, int, Decimal))}
        # Diagnostics are descriptive; never turn a missing value into zero or
        # claim that a syntactically valid field has been approved.
        out['field_quality'] = {}
        for key, f in fields.items():
            raw = values.get(key)
            if blank(raw):
                out['field_quality'][key] = 'required_missing' if f.get('required') else 'missing'
            elif f['type'] in SUPPORTED and typed(f['type'], raw) is None:
                out['field_quality'][key] = 'invalid'
    return out


def prepare_filters(fields, field=None, operator=None, value=None, filters=None, filter_mode='all'):
    if filters and any(x is not None for x in (field, operator, value)):
        fail('Utiliser soit le filtre historique, soit la liste de filtres.')
    if filter_mode not in ('all','any'):
        fail('Mode de combinaison inconnu.')
    items = filters or ([{'field':field,'operator':operator,'value':value}] if any(x is not None for x in (field,operator,value)) else [])
    if len(items)>8:
        fail('Huit filtres maximum.')
    result=[]
    for item in items:
        key, op, val = item['field'], item['operator'], item.get('value')
        if not key: fail('Colonne de filtre obligatoire.')
        typ, target, _ = prepare(fields,key,op,val,None)
        result.append((key,typ,op,target))
    return result


def match_all(values, criteria, mode):
    if not criteria: return True
    checks=(matches(values.get(key),typ,op,target) for key,typ,op,target in criteria)
    return all(checks) if mode=='all' else any(checks)


def candidate_rows(conn,table,cond):
    q=select(table).where(*cond).order_by(table.c.record_id).limit(MAX_CANDIDATES+1)
    for i,row in enumerate(conn.execute(q).mappings()):
        if i>=MAX_CANDIDATES:
            raise HTTPException(413,'Traitement limité à 30 000 lignes candidates ; affiner le contexte.')
        yield row, exact_payload(row['payload'])['values']


def select_page(conn, table, cond, *, fields, field, operator, value, sort_field, descending, offset, limit, filters=None, filter_mode='all'):
    criteria=prepare_filters(fields,field,operator,value,filters,filter_mode)
    _,_,sort_type=prepare(fields,None,None,None,sort_field)
    rows=[]
    for row,values in candidate_rows(conn,table,cond):
        if not match_all(values,criteria,filter_mode): continue
        key=typed(sort_type,values.get(sort_field)) if sort_field else None
        rows.append((row,key))
    if sort_field:
        present=[p for p in rows if p[1] is not None]
        missing=[p for p in rows if p[1] is None]
        present.sort(key=lambda p:p[1],reverse=descending)
        rows=present+missing
    return len(rows), [r for r,_ in rows[offset:offset+limit]]


DIMENSIONS=TEXT | EXACT_TEXT | {'date','datetime','checkbox'}
MAX_GROUPS=500
MAX_AXIS_ROWS=200
MAX_AXIS_COLUMNS=30


def dimension(field,raw):
    if blank(raw): return ('missing',None)
    typ=field['type']
    if typed(typ,raw) is None: return ('invalid',None)
    if typ=='checkbox': return ('value',raw)
    if len(raw)>500: raise HTTPException(413,'Valeur de regroupement trop longue.')
    # Preserve exact original categories (case, accents and IDs), never merge labels.
    return ('value',raw)


def pivot(conn,table,cond,*,fields,row_field,column_field,measure,metric,filters,filter_mode,confirm_comparable):
    axes=[row_field]+([column_field] if column_field else [])
    if len(set(axes))!=len(axes) or any(k not in fields or fields[k]['type'] not in DIMENSIONS for k in axes):
        fail('Axes de regroupement invalides ou identiques.')
    if metric=='count':
        if measure: fail('Le comptage ne prend pas de mesure.')
    elif not measure or measure not in fields or fields[measure]['type'] not in {'amount','number','decimal'}:
        fail('Mesure numérique obligatoire ; ratios et pourcentages exclus.')
    elif not confirm_comparable:
        fail('Confirmer que les valeurs ont un grain et une unité comparables.')
    criteria=prepare_filters(fields,filters=filters,filter_mode=filter_mode)
    groups={};row_keys=set();col_keys=set();currencies=set();matched=0;missing=0;invalid=0
    currency_fields=[k for k in ('currency_code','currency','foreign_currency_code') if k in fields]
    # Sum exactly over the bounded Decimal exponent range plus 30k terms.
    with localcontext() as ctx:
        ctx.prec=2500
        for row,values in candidate_rows(conn,table,cond):
            if not match_all(values,criteria,filter_mode): continue
            matched+=1
            rk=dimension(fields[row_field],values.get(row_field))
            ck=dimension(fields[column_field],values.get(column_field)) if column_field else ('total',None)
            row_keys.add(rk);col_keys.add(ck)
            if len(row_keys)>MAX_AXIS_ROWS or len(col_keys)>MAX_AXIS_COLUMNS:
                raise HTTPException(413,'Trop de modalités : 200 lignes et 30 colonnes maximum.')
            key=(rk,ck)
            if key not in groups:
                if len(groups)>=MAX_GROUPS: raise HTTPException(413,'500 groupes maximum ; affiner les filtres.')
                groups[key]={'count':0,'valid':0,'missing':0,'invalid':0,'value':None}
            cell=groups[key];cell['count']+=1
            if metric=='count': continue
            raw=values.get(measure);v=typed(fields[measure]['type'],raw)
            if v is None:
                flag='missing' if blank(raw) else 'invalid';cell[flag]+=1
                if flag=='missing': missing+=1
                else: invalid+=1
                continue
            if fields[measure]['type']=='amount' and currency_fields:
                currency=tuple(values.get(k) for k in currency_fields)
                if any(not isinstance(x,str) or not re.fullmatch('[A-Z]{3}',x) for x in currency):
                    fail('Devise absente ou non standard : filtrer les lignes ou utiliser le comptage.')
                currencies.add(currency)
                if len(currencies)>1: fail('Devises différentes : filtrer une seule devise.')
            cell['valid']+=1
            if cell['value'] is None: cell['value']=v
            elif metric=='sum': cell['value']+=v
            elif metric=='min': cell['value']=min(cell['value'],v)
            else: cell['value']=max(cell['value'],v)
    cells=[]
    for (rk,ck),cell in groups.items():
        cells.append({'row':list(rk),'column':list(ck),**cell,'value':str(cell['count']) if metric=='count' else format(cell['value'],'f') if cell['value'] is not None else None})
    return {'matched':matched,'missing':missing,'invalid':invalid,'cells':cells,'currency_fields':currency_fields if metric!='count' and fields[measure]['type']=='amount' else [],'currency_values':list(next(iter(currencies))) if currencies else [],'note':'Agrégat documentaire du registre, non certifié. Vérifier le grain et les unités ; aucune conversion de devise ni total financier officiel.'}


# Only explicit, known pilot links. SQL FK metadata alone is not a pilot ID map.
LINKS={
    'core.period':{'fiscal_year_id':'core.fiscal_year'},
    'core.project':{'establishment_id':'core.establishment','cost_center_id':'core.cost_center'},
    'core.cost_center':{'parent_id':'core.cost_center'},
    'accounting.account':{'parent_id':'accounting.account'},
    'accounting.balance_snapshot':{'period_id':'core.period'},
    'accounting.balance_line':{'snapshot_id':'accounting.balance_snapshot','account_id':'accounting.account'},
    'accounting.journal_entry':{'journal_id':'accounting.journal','period_id':'core.period'},
    'accounting.journal_line':{'entry_id':'accounting.journal_entry','account_id':'accounting.account','project_id':'core.project','cost_center_id':'core.cost_center','establishment_id':'core.establishment'},
    'operations.invoice':{'party_id':'operations.party','contract_id':'operations.contract','period_id':'core.period','original_invoice_id':'operations.invoice','project_id':'core.project','cost_center_id':'core.cost_center'},
    'operations.invoice_line':{'invoice_id':'operations.invoice','item_id':'operations.item','account_id':'accounting.account','project_id':'core.project','cost_center_id':'core.cost_center'},
    'operations.invoice_due':{'invoice_id':'operations.invoice'},
    'treasury.bank_statement':{'bank_account_id':'treasury.bank_account','period_id':'core.period'},
    'treasury.bank_transaction':{'statement_id':'treasury.bank_statement','party_id':'operations.party'},
    'operations.asset_movement':{'asset_id':'operations.fixed_asset','period_id':'core.period'},
    'planning.budget_line':{'scenario_id':'planning.scenario','period_id':'core.period','account_id':'accounting.account','cost_center_id':'core.cost_center','project_id':'core.project'},
    'imports.row_error':{'batch_id':'imports.batch'},
}


def related_summary(row):
    record=exact_payload(row['payload'])
    # Keep the relationship response small and documentary, no full record dump.
    labels=('program_code','unit_code','payment_reference','code','entry_number','reference','number','label','title','name','legal_name','full_name','line_label','accounting_date')
    values={key: str(record['values'][key])[:160] for key in labels
            if key in record['values'] and isinstance(record['values'][key],(str,int,Decimal))}
    return {'form_code':row['form_code'],'revision':row['revision'],'record':{'id':row['record_id'],'year':row['fiscal_year_id'],'status':row['status'],'values':values}}


def related(conn,table,wid,rid,state):
    source=conn.execute(select(table).where(table.c.workspace_id==wid,table.c.record_id==rid,table.c.deleted==False)).mappings().first()
    if source is None: raise HTTPException(404,'Enregistrement actif introuvable.')
    code=source['form_code'];fields=form_fields(state,code);values=exact_payload(source['payload'])['values'];parents=[];children=[]
    for field,target in LINKS.get(code,{}).items():
        ref=values.get(field)
        if fields.get(field,{}).get('type')!='relation' or blank(ref):continue
        link={'field':field,'form_code':target,'reference':ref if isinstance(ref,str) else None,'target':None}
        if isinstance(ref,str) and len(ref)<=128:
            match=conn.execute(select(table).where(table.c.workspace_id==wid,table.c.form_code==target,table.c.record_id==ref,table.c.deleted==False,table.c.company_id==source['company_id'])).mappings().first()
            if match is not None:link['target']=related_summary(match)
        parents.append(link)
    incoming=[(f,k) for f,links in LINKS.items() for k,t in links.items() if t==code and form_fields(state,f).get(k,{}).get('type')=='relation']
    grouped={(f,k):{'form_code':f,'field':k,'total':0,'records':[]} for f,k in incoming}
    if incoming:
        cond=[table.c.workspace_id==wid,table.c.deleted==False,table.c.company_id==source['company_id'],table.c.form_code.in_({f for f,k in incoming})]
        for row,val in candidate_rows(conn,table,cond):
            for k,t in LINKS[row['form_code']].items():
                bucket=grouped.get((row['form_code'],k))
                if bucket is not None and val.get(k)==rid:
                    bucket['total']+=1
                    if len(bucket['records'])<25:bucket['records'].append(related_summary(row))
        children=list(grouped.values())
    return {'source':related_summary(source),'parents':parents,'children':children,'note':'Relations explicites du registre pilote uniquement, même dossier/société, tous exercices. Archives exclues. 25 lignes par lien au maximum ; les compteurs couvrent toutes les lignes examinées.'}
