"""RC9: validate additions and non-destructive edits of the shared no-code catalog.
Legacy definitions are retained unchanged. No schema execution or dynamic code.
"""
import ast
import json
import math
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from fastapi import HTTPException

ROOT=Path(__file__).resolve().parent.parent
KEY=re.compile(r'x_[a-z][a-z0-9_]{0,60}\Z')
FORM=re.compile(r'(?:local\.form_|custom\.)[a-zA-Z0-9_-]{1,90}\Z')
MODULE=re.compile(r'local_[a-zA-Z0-9_-]{1,90}\Z')
IDENT=re.compile(r'[A-Za-z_][A-Za-z0-9_]{0,63}\Z')
TOKEN=re.compile(r'\d+(?:\.\d+)?|[A-Za-z_][A-Za-z0-9_]*|[()+*/^\-]')
TYPES={'text','textarea','amount','number','date','checkbox'}
RESERVED={'__proto__','constructor','prototype'}

@lru_cache(maxsize=1)
def catalog():
    return json.loads((ROOT/'frontend'/'catalog.json').read_text(encoding='utf-8'))

def reject(msg):
    raise HTTPException(422,'Configuration RC9 : '+msg)

def label(v):
    return isinstance(v,str) and 1<=len(v.strip())<=160 and len(v)<=160 and not any(ord(ch)<32 or ord(ch)==127 for ch in v)

def by_id(seq,key,max_items):
    if not isinstance(seq,list) or len(seq)>max_items:reject('limite du catalogue dépassée.')
    out={}
    for item in seq:
        if not isinstance(item,dict) or not isinstance(item.get(key),str) or not 1<=len(item[key])<=128 or item[key] in RESERVED or item[key] in out:reject('identifiant absent, dupliqué ou réservé.')
        out[item[key]]=item
    return out

def field(f,optional=False):
    if set(f)!={'key','label','type','required','readonly','mode','settings'} or not KEY.fullmatch(f['key']) or not label(f['label']) or not isinstance(f['type'],str) or f['type'] not in TYPES or type(f['required']) is not bool or f['readonly'] is not False or f['settings']!={} or f['mode']!=('essential' if f['required'] else 'detail') or (optional and f['required']):
        reject('nouveau champ invalide : code x_..., type simple, extension facultative.')

def keep(old,new,mutable=()):
    if not old.keys()<=new.keys():reject('suppression de définition interdite ; conserver les références historiques.')
    for k,prior in old.items():
        current=new[k]
        if {i:v for i,v in prior.items() if i not in mutable}!={i:v for i,v in current.items() if i not in mutable}:reject('identité et définition existante non modifiables.')

def formula(obj):
    if set(obj)!={'id','name','expr','vars'} or not label(obj['name']):reject('formule invalide.')
    e,v=obj['expr'],obj['vars']
    if not isinstance(e,str) or not 1<=len(e)<=500 or not isinstance(v,dict) or len(v)>32:reject('expression ou variables hors limites.')
    if any(not IDENT.fullmatch(k) or k in RESERVED or type(x) not in (int,float) or abs(x)>10**15 or not math.isfinite(x) for k,x in v.items()):reject('variables numériques finies uniquement.')
    tokens=TOKEN.findall(e)
    if len(tokens)>200 or ''.join(tokens)!=re.sub(r'\s+','',e) or '**' in e or '//' in e or re.search(r'[A-Za-z0-9_]\s+[A-Za-z0-9_]',e):reject('expression non autorisée.')
    try:
        tree=ast.parse(''.join(tokens).replace('^','**'),mode='eval')
        allowed=(ast.Expression,ast.BinOp,ast.UnaryOp,ast.Add,ast.Sub,ast.Mult,ast.Div,ast.Pow,ast.UAdd,ast.USub,ast.Name,ast.Load,ast.Constant)
        for n in ast.walk(tree):
            if not isinstance(n,allowed) or isinstance(n,ast.Name) and n.id not in v or isinstance(n,ast.Constant) and (type(n.value) not in (int,float) or abs(n.value)>10**15):raise ValueError()
    except (SyntaxError,ValueError,RecursionError,OverflowError):reject('syntaxe arithmétique invalide.')

def value_ok(f,v):
    if v is None or v=='':return not f.get('required')
    typ=f.get('type')
    if typ=='checkbox':return type(v) is bool
    if typ in ('text','textarea'):return isinstance(v,str) and len(v)<=(2000 if typ=='text' else 16000) and '\x00' not in v
    if typ=='date':
        try:return isinstance(v,str) and date.fromisoformat(v).isoformat()==v
        except ValueError:return False
    if typ in ('amount','number'):
        if type(v) not in (str,int,float) or len(str(v))>64:return False
        try:
            n=Decimal(str(v));return n.is_finite() and abs(n)<=Decimal('900719925474.0991') and n.as_tuple().exponent>=(-4 if typ=='amount' else -12)
        except (InvalidOperation,ValueError):return False
    return False

def validate_configuration(prev,state,previous,records):
    base=catalog();standard={f['code']:f for f in base['forms']};families={f['code'] for f in base['families']}
    config_changed=any(prev[k]!=state[k] for k in ('customModules','customForms','customFields','formulas'))
    # Old catalog metadata can remain as-is, but any catalog edit must preserve
    # existing identities. Previously created invalid objects need admin cleanup.
    if config_changed:
        om,nm=(by_id(s['customModules'],'code',80) for s in (prev,state));keep(om,nm,('label','families'))
        for k,m in nm.items():
            if om.get(k)==m:continue
            if not MODULE.fullmatch(k) or k in {x['code'] for x in base['modules']} or set(m)!={'code','label','families','requires'} or not label(m['label']) or m['requires']!=[] or not isinstance(m['families'],list) or not 1<=len(m['families'])<=20 or any(not isinstance(x,str) or x not in families for x in m['families']) or len(set(m['families']))!=len(m['families']):reject('module personnalisé invalide.')
        of,nf=(by_id(s['customForms'],'code',100) for s in (prev,state));keep(of,nf,('label',))
        for k,f in nf.items():
            if of.get(k)==f:continue
            if k in standard or not FORM.fullmatch(k) or set(f)!={'code','label','family','company','fields'} or not label(f['label']) or not isinstance(f['family'],str) or f['family'] not in families or f['company'] is not True:reject('formulaire personnalisé invalide.')
            if k not in of:
                fields=by_id(f['fields'],'key',50)
                if not fields:reject('formulaire sans champ.')
                for x in fields.values():field(x)
        old_ext,new_ext=prev['customFields'],state['customFields']
        if len(new_ext)>150 or not old_ext.keys()<=new_ext.keys():reject('suppression ou nombre de groupes de champs invalide.')
        for code,fs in new_ext.items():
            if old_ext.get(code)==fs:continue
            if code not in standard and code not in nf:reject('formulaire cible inconnu.')
            old=by_id(old_ext.get(code,[]),'key',50);new=by_id(fs,'key',50);keep(old,new)
            defined={f['key'] for f in (standard.get(code) or nf[code])['fields']}
            if defined & new.keys():reject('collision avec un champ existant.')
            for k,x in new.items():
                if k not in old:field(x,optional=True)
                # No declaration over existing untyped values.
                if k not in old and any(c==code and k in r['values'] for c,r in previous.values()):reject('une valeur historique utilise déjà ce code de champ.')
        op,np=(by_id(s['formulas'],'id',100) for s in (prev,state));keep(op,np,('name',))
        for k,f in np.items():
            if op.get(k)!=f:formula(f)
    # Protect newly defined fields at the value level. Legacy fields outside x_
    # retain their previous behavior; no historical data is automatically rewritten.
    custom={f['code']:f for f in state['customForms'] if isinstance(f,dict) and isinstance(f.get('code'),str)}
    for rid,(code,r) in records.items():
        old=previous.get(rid)
        if old==(code,r) or r.get('deleted'):continue
        fields=custom.get(code,{}).get('fields',[])
        extensions=state['customFields'].get(code,[])
        if not isinstance(fields,list) or not isinstance(extensions,list):reject('catalogue historique invalide ; correction administrateur requise.')
        defs=[*fields,*extensions]
        xfields={f['key']:f for f in defs if isinstance(f,dict) and isinstance(f.get('key'),str) and KEY.fullmatch(f['key'])}
        ov=old[1]['values'] if old else {};v=r['values']
        for key,val in v.items():
            if key.startswith('x_') and key not in xfields and (not old or val!=ov.get(key)):reject('champ personnalisé non déclaré.')
        for key,f in xfields.items():
            if not old or v.get(key)!=ov.get(key) or r['status']!=old[1]['status']:
                if not value_ok(f,v.get(key)):reject('valeur personnalisée invalide ou obligatoire manquante.')
