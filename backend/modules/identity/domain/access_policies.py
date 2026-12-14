"""Policy validation and role ceilings; caller supplies the trusted catalog."""
import math

ALLOWED_TYPES={'text','amount','decimal','number','date','select','checkbox'}
BLOCKED_PREFIXES=('reporting.','documents.')
EDIT_FORM='accounting.statement_line'
EDIT_FIELDS={'statement_type','line_code','line_label','side','unit','amount'}
ACTIONS=('create','edit','submit','review','approve','return','delete','restore')
SPECIAL=('imports','configuration','vault_deposit','vault_withdraw')
ROW_ACTIONS={'viewer':(), 'editor':('create','edit','submit','delete','restore'), 'reviewer':ACTIONS}
SPECIAL_CEILING={'viewer':(), 'editor':('imports','vault_deposit'), 'reviewer':SPECIAL}


def read_policy(mode,forms,approved_only,edit_snapshot=None,years=None,*,catalog):
    if mode not in ('full','filtered') or not isinstance(forms,dict) or not isinstance(approved_only,bool):raise ValueError('Politique de lecture invalide.')
    if mode=='full' and forms:raise ValueError('Le mode complet ne contient pas de liste de champs.')
    out={};cat=catalog()[0]
    for code,fields in forms.items():
        if code not in cat or not isinstance(fields,list) or not fields or any(not isinstance(x,str) for x in fields):raise ValueError('Formulaire ou champs non autorisés.')
        known={x['key'] for x in cat[code]['fields']}
        if not set(fields)<=known:raise ValueError('Champ non éligible à la consultation filtrée.')
        out[code]=sorted(set(fields))
    if edit_snapshot is not None:
        if not isinstance(edit_snapshot,str) or not 1<=len(edit_snapshot)<=128 or mode!='filtered' or approved_only or not EDIT_FIELDS<=set(out.get(EDIT_FORM,[])):
            raise ValueError('Saisie partielle : version cible, brouillons visibles et six champs de rubrique obligatoires.')
    result={'mode':mode,'forms':dict(sorted(out.items())),'approved_only':approved_only,'edit_snapshot':edit_snapshot}
    if years is not None:
        if mode!='filtered' or not isinstance(years,list) or not 1<=len(years)<=100 or any(not isinstance(y,str) or not 1<=len(y)<=128 or not y.strip() for y in years) or len(set(years))!=len(years):raise ValueError('Exercices invalides ou incompatibles avec la lecture complete.')
        result['years']=sorted(years)
    return result


def write_policy(families,special,*,catalog):
    known={x['code'] for x in catalog()[1]}
    if not isinstance(families,dict) or not set(families)<=known or not isinstance(special,list) or len(special)>len(SPECIAL) or any(x not in SPECIAL for x in special):raise ValueError('Politique de droits invalide.')
    normalized={}
    for family,acts in families.items():
        if not isinstance(acts,list) or len(acts)>len(ACTIONS) or any(x not in ACTIONS for x in acts):raise ValueError('Action de droit inconnue.')
        if acts:normalized[family]=sorted(set(acts))
    return {'families':dict(sorted(normalized.items())),'special':sorted(set(special))}


def scalar(v):
    # No nested objects, binary blobs, relations or raw payloads are exported.
    if v is None or isinstance(v,(bool,int)):return v
    if isinstance(v,float):return v if math.isfinite(v) else None
    if isinstance(v,str) and len(v)<=512:return v
    return None


def effective_ceiling(role, active, rp, wp, *, catalog):
    full=rp['mode']=='full' and active
    families={f['code']:[a for a in ROW_ACTIONS[role] if wp is None or a in wp['families'].get(f['code'],[])] for f in catalog()[1]} if full else {}
    special=[a for a in SPECIAL_CEILING[role] if wp is None or a in wp['special']] if full else []
    return families, special
