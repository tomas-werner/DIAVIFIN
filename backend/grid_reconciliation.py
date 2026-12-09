"""Bounded, exact, read-only structural comparison of two pilot forms.
Never assigns matches, writes records, certifies balances, or converts currencies.
"""
from collections import defaultdict, Counter
from decimal import Decimal, localcontext
import re
from fastapi import HTTPException
from . import grid_query as g

KEY_TEXT = {'text', 'select', 'relation', 'textarea'}
KEY_TYPES = KEY_TEXT | {'date'}
MEASURE_TYPES = {'amount', 'number', 'decimal'}
STATUSES = ('matched', 'difference', 'only_left', 'only_right', 'duplicate',
            'missing_key', 'invalid_key', 'missing_value', 'invalid_value', 'currency_unverified', 'currency_mismatch')
CURRENCY_KEYS = ('currency_code', 'currency', 'foreign_currency_code')
MAX_KEY_LENGTH = 200
MAX_GROUPS = 60000


def key_value(typ, raw):
    if g.blank(raw): return 'missing_key', None
    if not isinstance(raw, str) or not raw.strip() or len(raw)>MAX_KEY_LENGTH or g.typed(typ,raw) is None:
        return 'invalid_key', None
    return None, raw  # deliberately no case folding, trimming or integer conversion


def key_columns(left, right, pairs):
    if not 1<=len(pairs)<=3 or len({p['left'] for p in pairs})!=len(pairs) or len({p['right'] for p in pairs})!=len(pairs):
        g.fail('Choisir une a trois paires de cles distinctes.')
    for p in pairs:
        lt=left.get(p['left'],{}).get('type');rt=right.get(p['right'],{}).get('type')
        if lt not in KEY_TYPES or rt not in KEY_TYPES or (lt=='date')!=(rt=='date') or (lt=='relation')!=(rt=='relation'):
            g.fail('Types de cles incompatibles. Les relations comparent les identifiants stockes.')


def read_side(conn, table, cond, fields, side, pairs, measure, currency, criteria, mode):
    groups=defaultdict(list);bad=[];total=0
    for row,values in g.candidate_rows(conn,table,cond):
        if not g.match_all(values,criteria,mode):continue
        total+=1
        keys=[];problems=[]
        for p in pairs:
            key=p[side];err,val=key_value(fields[key]['type'],values.get(key));keys.append(val)
            if err:problems.append(err)
        item={'id':row['record_id']}
        if measure:
            raw=values.get(measure);d=g.typed(fields[measure]['type'],raw)
            item['value']=d
            item['problem']='missing_value' if g.blank(raw) else 'invalid_value' if d is None else None
            if fields[measure]['type']=='amount':
                val=values.get(currency) if currency else None
                item['currency']=val if isinstance(val,str) and re.fullmatch('[A-Z]{3}',val) else None
        if problems:
            bad.append((('invalid_key' if 'invalid_key' in problems else 'missing_key'),tuple(keys),item))
        else:groups[tuple(keys)].append(item)
    return groups,bad,total


def reconcile(conn, table, left_cond, right_cond, *,left_fields,right_fields,keys,left_measure=None,right_measure=None,left_currency=None,right_currency=None,tolerance='0',confirm_comparable=False,left_filters=(),right_filters=(),left_mode='all',right_mode='all',status=None,offset=0,limit=50):
    key_columns(left_fields,right_fields,keys)
    if not confirm_comparable:g.fail('Confirmer la comparabilite des cles, du grain et des unites.')
    if bool(left_measure)!=bool(right_measure):g.fail('Choisir deux mesures ou aucune.')
    if left_measure:
        lt=left_fields.get(left_measure,{}).get('type');rt=right_fields.get(right_measure,{}).get('type')
        if lt not in MEASURE_TYPES or lt!=rt:g.fail('Mesures numeriques de meme type requises.')
    else:lt=None
    for key,fields in ((left_currency,left_fields),(right_currency,right_fields)):
        if key and (lt!='amount' or key not in CURRENCY_KEYS or fields.get(key,{}).get('type') not in KEY_TEXT):
            g.fail('Choisir une colonne de devise explicite correspondant a la mesure monetaire.')
    if not isinstance(tolerance,str) or not re.fullmatch(r'\d{1,40}(?:\.\d{1,20})?',tolerance):g.fail('Tolerance decimale positive ou nulle requise (40 chiffres, 20 decimales maximum).')
    tol=Decimal(tolerance)
    if not left_measure and tol!=0:g.fail('Tolerance sans mesure interdite.')
    if status is not None and status not in STATUSES:g.fail('Statut de comparaison inconnu.')
    lc=g.prepare_filters(left_fields,filters=left_filters,filter_mode=left_mode)
    rc=g.prepare_filters(right_fields,filters=right_filters,filter_mode=right_mode)
    a,ab,na=read_side(conn,table,left_cond,left_fields,'left',keys,left_measure,left_currency,lc,left_mode)
    b,bb,nb=read_side(conn,table,right_cond,right_fields,'right',keys,right_measure,right_currency,rc,right_mode)
    counts=Counter();page=[];filtered=0;total=0
    def emit(key,ls,rs,problem=None):
        nonlocal filtered,total
        total+=1
        if total>MAX_GROUPS:raise HTTPException(413,'Trop de groupes; affiner les filtres.')
        lv=rv=delta=None
        if problem:result=problem
        elif len(ls)>1 or len(rs)>1:result='duplicate'
        elif not ls:result='only_right'
        elif not rs:result='only_left'
        elif not left_measure:result='matched'
        else:
            l,r=ls[0],rs[0];lv=l['value'];rv=r['value']
            if 'invalid_value' in (l['problem'],r['problem']):result='invalid_value'
            elif 'missing_value' in (l['problem'],r['problem']):result='missing_value'
            elif lt=='amount' and (not l['currency'] or not r['currency']):result='currency_unverified'
            elif lt=='amount' and l['currency']!=r['currency']:result='currency_mismatch'
            else:
                with localcontext() as ctx:
                    ctx.prec=2500
                    delta=lv-rv
                    result='matched' if abs(delta)<=tol else 'difference'
        counts[result]+=1
        if status is not None and status!=result:return
        filtered+=1
        if offset<filtered<=offset+limit:
            def exact(v):return str(v) if v is not None else None
            page.append({'key':list(key),'status':result,'left_count':len(ls),'right_count':len(rs),
                         'left_ids':[x['id'] for x in ls[:5]],'right_ids':[x['id'] for x in rs[:5]],
                         'left_value':exact(lv),'right_value':exact(rv),'difference':exact(delta)})
    for key in sorted(a.keys()|b.keys()):emit(key,a.get(key,[]),b.get(key,[]))
    for problem,key,item in ab:emit(key,[item],[],problem)
    for problem,key,item in bb:emit(key,[],[item],problem)
    return {'left_rows':na,'right_rows':nb,'group_count':total,'counts':{k:counts[k] for k in STATUSES},'total':filtered,'offset':offset,'limit':limit,'groups':page,
            'note':'Comparaison documentaire exacte, sans lettrage. Une cle dupliquee est un groupe ambigu; aucune paire choisie. Les montants sans devise explicite commune ne sont pas compares.'}
