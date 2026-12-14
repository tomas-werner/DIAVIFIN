"""Approval policy, audit reconciliation and linked-row guards; no SQL or HTTP."""
import hashlib,json
from decimal import Decimal

FORMS={'accounting.journal_entry':'Ecriture comptable controlee','operations.invoice':'Facture / avoir','treasury.payment':'Reglement','planning.scenario':'Budget / Forecast mensuel'}
THRESHOLD_FORMS={'accounting.journal_entry','treasury.payment'}

SLOTS={'reviewers':'review','approvers':'approve','senior_approvers':'approve'}
MAX_DELEGATION_SECONDS=90*86400
# Dossiers have exactly one locked company identity (collaboration.normalize_state).
DETAILS={
    'accounting.journal_line':('accounting.journal_entry','entry_id'),
    'operations.invoice_line':('operations.invoice','invoice_id'),
    'operations.invoice_due':('operations.invoice','invoice_id'),
    'planning.budget_line':('planning.scenario','scenario_id'),
}
PREPARATION_ACTIONS=('create','update','submitted','baseline','archive','restore')
LOCKED_STATES={'submitted','reviewed','approved'}

class WorkflowError(ValueError):
    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status

def reject(message,status=422):raise WorkflowError(message,status)

def canonical(rules, *, validate_rule, parse_amount):
    # Used on restore as well: malformed persisted configuration fails closed.
    if not isinstance(rules,dict) or not set(rules)<=set(FORMS):raise ValueError('Operation inconnue')
    result={}
    for code,raw in sorted(rules.items()):
        r=validate_rule(raw)
        for k in ('reviewers','approvers','senior_approvers'):
            if any(not isinstance(x,str) or not 1<=len(x)<=36 for x in r[k]) or len(set(r[k]))!=len(r[k]):raise ValueError('Identifiants invalides ou dupliques')
            r[k]=sorted(r[k])
        if code=='planning.scenario' and not r['distinct']:raise ValueError('Controle et approbation budgetaires distincts obligatoires')
        threshold=r['threshold_mad']
        if threshold is not None:
            amount=parse_amount(threshold)
            if code not in THRESHOLD_FORMS or amount is None or amount<=0 or amount!=amount.quantize(Decimal('.01')) or not r['senior_approvers']:raise ValueError('Seuil MAD ou approbateurs renforces invalides')
            r['threshold_mad']=format(amount,'.2f')
        elif r['senior_approvers']:raise ValueError('Seuil obligatoire pour le niveau renforce')
        for key in ('approvers','senior_approvers'):
            if r[key] and r['distinct'] and (any(not set(r[key])-{x} for x in r['reviewers'])):raise ValueError('Chaque controleur doit avoir un approbateur distinct disponible')
        # Empty lists are omitted to preserve every pre-RC31.4 historical digest.
        delegations=r.pop('delegations');seen=set()
        for g in delegations:
            slot=g['slot'];principal=g['principal_id'];delegate=g['delegate_id']
            g['reason']=g['reason'].strip()
            if (slot not in SLOTS or principal not in r[slot] or delegate in r[slot]
                    or principal==delegate or not 8<=len(g['reason'])<=500
                    or not 0<g['ends_at']-g['starts_at']<=MAX_DELEGATION_SECONDS):
                raise ValueError('Delegation invalide : titulaire direct, delegue distinct, motif et duree maximale 90 jours.')
            key=(slot,delegate)
            if key in seen:raise ValueError('Une seule delegation par delegue et niveau dans une version.')
            seen.add(key)
        if delegations:r['delegations']=sorted(delegations,key=lambda g:(g['slot'],g['delegate_id']))
        result[code]=r
    return result

def policy_digest(row, *, serialize):
    fields={k:row[k] for k in ('workspace_id','version','base_revision','actor_id','created','rules','reason')}
    return hashlib.sha256(serialize(fields).encode()).hexdigest()

def verify_history(wid,rows,events,workspace_revision, *, canonicalize, digest):
    """Strict audit reconciliation, including deletion of the most recent version."""
    expected=[];previous=-1
    for n,row in enumerate(rows,1):
        rules=json.loads(row['rules'])
        if (row['workspace_id']!=wid or row['version']!=n or not previous<=row['base_revision']<=workspace_revision
                or row['base_revision']<0 or rules!=canonicalize(rules) or not 8<=len(row['reason'].strip())<=500):raise ValueError('Workflow history invalid')
        previous=row['base_revision'];expected.append((wid+':'+str(n)+':'+digest(row),row['actor_id']))
    if sorted(expected)!=sorted((x['target'],x['actor_id']) for x in events):raise ValueError('Workflow audit mismatch')

def routing_principal(uid,code,r,slot,at, *, eligible):
    """Returns a direct principal or one explicitly delegated principal; never grants ACL."""
    act=SLOTS[slot]
    if not eligible(uid,code,act):return None
    if uid in r[slot]:return uid
    for g in r.get('delegations',[]):
        if g['slot']==slot and g['delegate_id']==uid and g['starts_at']<=at<g['ends_at']:
            if eligible(g['principal_id'],code,act):return g['principal_id']
    return None

def routing_readiness(rules,at, *, resolve_principal):
    """Assess saved routing availability, not permission for a specific record."""
    result={}
    for code,r in rules.items():
        routes={}
        for slot in SLOTS:
            candidates=set(r[slot])|{g['delegate_id'] for g in r.get('delegations',[]) if g['slot']==slot}
            routes[slot]=[(uid,principal) for uid in sorted(candidates)
                          if (principal:=resolve_principal(uid,code,r,slot,at)) is not None]
        reviewers=routes['reviewers']
        def path(slot):
            return any(not r['distinct'] or not set(rev).intersection(app)
                       for rev in reviewers for app in routes[slot])
        result[code]={
            'eligible_reviewers':len(reviewers),
            'eligible_approvers':len(routes['approvers']),
            'eligible_senior_approvers':len(routes['senior_approvers']),
            'ordinary_route_available':path('approvers'),
            'senior_route_available':path('senior_approvers') if r['threshold_mad'] is not None else None,
        }
    return result


def detail_parent(pair):
    if not pair or pair[0] not in DETAILS:return None
    code,key=DETAILS[pair[0]]
    parent=pair[1]['values'].get(key)
    return (code,parent) if isinstance(parent,str) and parent else None


def material(row):
    # Status/version/timestamps may change through the independent row workflow.
    return {k:v for k,v in row.items() if k not in ('status','version','updated')}


def guard_invoice_details(prior,records):
    """Freeze financial content under a configured invoice, in either direction.

    A return to draft must precede editing in a separate transaction. Child
    status-only transitions remain independent (not an invoice certification).
    """
    for rid in prior.keys()|records.keys():
        old,new=prior.get(rid),records.get(rid)
        if not any(p and p[0] in ('operations.invoice_line','operations.invoice_due') for p in (old,new)):continue
        if old and new and material(old[1])==material(new[1]):continue
        if new and not new[1].get('deleted'):
            ref=detail_parent(new)
            parent=records.get(ref[1]) if ref else None
            if (not parent or parent[0]!='operations.invoice' or parent[1].get('deleted')
                    or any(parent[1].get(k)!=new[1].get(k) for k in ('company','year'))):
                reject('Ligne ou echeance de facture sans en-tete actif du meme exercice.')
        for ref in {detail_parent(old),detail_parent(new)}-{None}:
            parent_code,parent_id=ref
            if parent_code!='operations.invoice':continue
            for source in (prior,records):
                parent=source.get(parent_id)
                if parent and parent[0]==parent_code and (parent[1]['status'] in LOCKED_STATES or parent[1].get('deleted')):
                    reject('Facture sous circuit configure : retourner son en-tete en brouillon avant de modifier ses lignes ou echeances.',409)


def linked_details(prior,records):
    """Index linked details once per transaction, including archived rows."""
    links={}
    for source in (prior,records):
        for child_id,pair in source.items():
            ref=detail_parent(pair)
            if ref:links.setdefault(ref,set()).add(child_id)
    return links


