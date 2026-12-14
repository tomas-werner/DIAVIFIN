"""Immutable reporting capture, source lineage and template validation, no I/O."""
import json, re, math
from collections import Counter

TEMPLATE='reporting.dashboard_template'
REPORT='reporting.report_snapshot'
SCHEMA='diavifin.report.v1'
SOURCE_FIELDS=('statement_type','line_code','line_label','side','unit','amount','source_document_id','source_type')

class CaptureError(ValueError):
    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status

def fail(message):
    raise CaptureError(message)

def obj(v):
    try: return json.loads(v) if isinstance(v,str) else v
    except (ValueError,TypeError): return None

def positive_int(v):
    return not isinstance(v,bool) and bool(re.fullmatch(r'[1-9][0-9]{0,8}',str(v)))

def capture(row):
    v=row.get('values',{})
    p=obj(v.get('frozen_payload'))
    return v.get('report_code')=='DF_REPORT' or (isinstance(p,dict) and p.get('schema')==SCHEMA)

def config(v):
    c=obj(v)
    if not isinstance(c,dict) or not isinstance(c.get('metrics'),list) or not isinstance(c.get('custom'),list):fail('Configuration de tableau de bord invalide.')
    ms,cs=c['metrics'],c['custom']
    if not 1<=len(ms)<=12 or not all(isinstance(m,str) and re.fullmatch(r'[A-Z][A-Z0-9_]{0,40}',m) for m in ms) or len(set(ms))!=len(ms) or len(cs)>8:fail('Sélection KPI invalide.')
    keys=set()
    for k in cs:
        if not isinstance(k,dict) or not isinstance(k.get('key'),str) or not re.fullmatch(r'USR_[A-Z0-9_]{1,32}',k['key']) or k['key'] in keys or not isinstance(k.get('label'),str) or not 1<=len(k['label'].strip())<=100 or k.get('unit') not in ('amount','%','x','jours','number') or not isinstance(k.get('expr'),str) or not re.fullmatch(r'[-+*/().0-9\s^A-Za-z_]{1,250}',k['expr']):fail('Définition KPI invalide.')
        keys.add(k['key'])
    if any(m.startswith('USR_') and m not in keys for m in ms):fail('KPI personnalisé inconnu.')
    return c

def ref(records,rid,code,company):
    pair=records.get(rid) if isinstance(rid,str) else None
    if not pair or pair[0]!=code or pair[1].get('deleted') or pair[1].get('company')!=company:fail('Source de rapport absente ou hors société.')
    return pair[1]

def validate_capture(row,records):
    v=row['values'];p=obj(v.get('frozen_payload'));m=obj(v.get('input_manifest'))
    if not isinstance(p,dict) or p.get('schema')!=SCHEMA or p.get('capture_id')!=row['id'] or p.get('company_id')!=row['company'] or not isinstance(m,dict) or m.get('schema')!=SCHEMA or not isinstance(p.get('title'),str) or not 1<=len(p['title'].strip())<=150 or v.get('label')!=p['title'] or v.get('report_code')!='DF_REPORT' or not positive_int(v.get('revision')):fail('Rapport figé invalide.')
    if not isinstance(p.get('notes'),str) or len(p['notes'])>2000 or len(json.dumps(p,ensure_ascii=False))>1000000:fail('Rapport trop volumineux.')
    c=config(p.get('config'));periods=p.get('periods');facts=p.get('facts');trace=p.get('lineage')
    if not isinstance(periods,list) or not 1<=len(periods)<=8 or not isinstance(facts,list) or len(facts)!=len(periods)*len(c['metrics']) or not isinstance(trace,list) or len(trace)>2000:fail('Dimensions du rapport invalides.')
    if not all(isinstance(x,dict) for x in periods+facts+trace):fail('Structure de rapport invalide.')
    ss={};years=set();anchor=False
    for x in periods:
        s=ref(records,x.get('snapshot_id'),'accounting.statement_snapshot',row['company']);period=ref(records,x.get('period_id'),'core.period',row['company']);y=ref(records,x.get('year_id'),'core.fiscal_year',row['company'])
        if s['id'] in ss or y['id'] in years or s.get('year')!=y['id'] or period.get('year')!=y['id'] or s['values'].get('period_id')!=period['id'] or s.get('version')!=x.get('snapshot_version') or s.get('status')!=x.get('snapshot_status') or str(s['values'].get('revision'))!=x.get('snapshot_revision') or period['values'].get('start_date')!=x.get('start') or period['values'].get('end_date')!=x.get('end'):fail('Version financière modifiée ou incohérente : recalculer le rapport.')
        ss[s['id']]=x;years.add(y['id']);anchor|=period['id']==v.get('period_id') and y['id']==row.get('year')
    if not anchor or m.get('periods')!=[{k:x.get(k) for k in ('snapshot_id','snapshot_version','period_id')} for x in periods] or m.get('engine')!=p.get('engine') or m.get('report_engine')!=p.get('report_engine'):fail('Ancrage ou manifeste de rapport invalide.')
    # The whole selected row set is checked, including rows not consumed by a KPI.
    # This prevents a capture of a missing input becoming stale after another user adds it.
    groups=m.get('sources')
    if p.get('manifest')!=m or not isinstance(groups,list) or len(groups)!=len(ss) or not all(isinstance(g,dict) and isinstance(g.get('snapshot_id'),str) and isinstance(g.get('mapping'),dict) and isinstance(g.get('rows'),list) for g in groups):fail('Manifeste complet des sources absent.')
    if {g['snapshot_id'] for g in groups}!=set(ss):fail('Manifeste des versions incomplet.')
    current={k:{} for k in ss}
    for code,r in records.values():
        rv=r['values'];sid=rv.get('snapshot_id')
        if code=='accounting.statement_line' and not r.get('deleted') and r.get('company')==row['company'] and isinstance(sid,str) and sid in current:
            current[sid][r['id']]=dict(id=r['id'],version=r.get('version'),status=r.get('status'),values={k:rv.get(k) for k in SOURCE_FIELDS})
    for g in groups:
        a=g['rows']
        if not all(isinstance(r,dict) and isinstance(r.get('id'),str) for r in a) or len(a)!=len({r['id'] for r in a}) or {r['id']:r for r in a}!=current[g['snapshot_id']]:fail('Ensemble des rubriques sources modifié : recalculer le rapport.')
    ids=set()
    for f in facts:
        if not isinstance(f.get('snapshot_id'),str) or f['snapshot_id'] not in ss or f.get('key') not in c['metrics'] or f.get('id')!=row['id']+'::'+f['snapshot_id']+'::'+f['key'] or f['id'] in ids or f.get('state') not in ('ok','missing','invalid','na'):fail('Fait BI invalide ou dupliqué.')
        value=f.get('value');ok=isinstance(value,(int,float)) and not isinstance(value,bool) and abs(value)<=1e15 and math.isfinite(value)
        if (f['state']=='ok' and not ok) or (f['state']!='ok' and value is not None):fail('Valeur de KPI incohérente.')
        ids.add(f['id'])
    seen=set()
    for x in trace:
        fid=x.get('fact_id');rid=x.get('id')
        if not isinstance(fid,str) or fid not in ids or not isinstance(rid,str) or (fid,rid) in seen:fail('Traçabilité BI invalide.')
        seen.add((fid,rid));r=ref(records,rid,'accounting.statement_line',row['company']);rv=r['values'];sid=rv.get('snapshot_id')
        if not isinstance(sid,str) or sid not in ss or sid!=x.get('snapshot') or r.get('version')!=x.get('version') or r.get('status')!=x.get('status') or str(rv.get('amount',''))!=x.get('amount') or rv.get('unit')!=x.get('unit') or rv.get('line_code')!=x.get('code') or rv.get('statement_type')!=x.get('type'):fail('Rubrique source modifiée : recalculer le rapport.')

def validate_reporting(previous,records,role):
    def keys(d):
        result=[]
        for code,r in d.values():
            v=r['values']
            if code==TEMPLATE:result.append((code,r.get('company'),str(v.get('code')),str(v.get('revision'))))
            elif code==REPORT and capture(r):result.append((code,r.get('company'),str(v.get('period_id')),str(v.get('report_code')),str(v.get('revision'))))
        return Counter(result)
    old=keys(previous)
    for k,n in keys(records).items():
        if n>1 and n>old[k]:fail('Révision de rapport ou de modèle déjà enregistrée.')
    for rid,(code,row) in records.items():
        oldpair=previous.get(rid);prev=oldpair[1] if oldpair else None
        if prev==row:continue
        if code==TEMPLATE:
            if role!='reviewer':raise CaptureError('Les modèles partagés sont réservés au contrôleur.',403)
            if prev:
                if prev['values']!=row['values'] or row.get('deleted')!=prev.get('deleted'):fail('Modèle figé : créer une nouvelle révision.')
            else:
                v=row['values']
                if not isinstance(v.get('code'),str) or not re.fullmatch(r'DASH_[A-Z0-9]{1,24}',v['code']) or not isinstance(v.get('label'),str) or not 1<=len(v['label'].strip())<=150 or not positive_int(v.get('revision')):fail('Identité du modèle invalide.')
                config(v.get('config'))
        elif code==REPORT and (capture(row) or (prev and capture(prev))):
            if prev:
                if prev['values']!=row['values'] or prev.get('deleted')!=row.get('deleted'):fail('Rapport historique figé : créer une nouvelle capture.')
            else:validate_capture(row,records)
