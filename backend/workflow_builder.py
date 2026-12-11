"""RC30.2: versioned, opt-in approval routing for selected pilot records.
Never grants an action; the existing role, ACL and business gates remain mandatory.
RC31.4 adds time-bounded routing delegation without granting ACL rights.
Cloud10 protects invoice details and checks contribution history across linked rows.
"""
import hashlib,json,time
from decimal import Decimal
from fastapi import APIRouter,Depends,HTTPException,Request
from pydantic import BaseModel,ConfigDict,Field,StrictInt,StrictBool
from sqlalchemy import select,insert
from . import collaboration as c
from .write_access import get_policy,catalog
from .read_access import get_policy as read_policy
from .business_cycle import d

router=APIRouter(prefix='/api/collab',tags=['workflow-builder'])
FORMS={'accounting.journal_entry':'Ecriture comptable controlee','operations.invoice':'Facture / avoir','treasury.payment':'Reglement','planning.scenario':'Budget / Forecast mensuel'}
THRESHOLD_FORMS={'accounting.journal_entry','treasury.payment'}

def reject(message,status=422):raise HTTPException(status,message)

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

class Delegation(BaseModel):
    model_config=ConfigDict(extra='forbid')
    slot:str=Field(max_length=32)
    principal_id:str=Field(min_length=1,max_length=36)
    delegate_id:str=Field(min_length=1,max_length=36)
    starts_at:StrictInt=Field(ge=1,le=2147483646)
    ends_at:StrictInt=Field(ge=1,le=2147483646)
    reason:str=Field(min_length=8,max_length=500)

class Rule(BaseModel):
    model_config=ConfigDict(extra='forbid')
    reviewers:list[str]=Field(min_length=1,max_length=100)
    approvers:list[str]=Field(min_length=1,max_length=100)
    distinct:StrictBool=True
    threshold_mad:str|None=Field(default=None,max_length=32)
    senior_approvers:list[str]=Field(default_factory=list,max_length=100)
    delegations:list[Delegation]=Field(default_factory=list,max_length=50)

class Change(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_version:StrictInt=Field(ge=0,le=2147483645)
    rules:dict[str,Rule]=Field(max_length=4)
    reason:str=Field(min_length=8,max_length=500)

def canonical(rules):
    # Used on restore as well: malformed persisted configuration fails closed.
    if not isinstance(rules,dict) or not set(rules)<=set(FORMS):raise ValueError('Operation inconnue')
    result={}
    for code,raw in sorted(rules.items()):
        r=Rule.model_validate(raw).model_dump()
        for k in ('reviewers','approvers','senior_approvers'):
            if any(not isinstance(x,str) or not 1<=len(x)<=36 for x in r[k]) or len(set(r[k]))!=len(r[k]):raise ValueError('Identifiants invalides ou dupliques')
            r[k]=sorted(r[k])
        if code=='planning.scenario' and not r['distinct']:raise ValueError('Controle et approbation budgetaires distincts obligatoires')
        threshold=r['threshold_mad']
        if threshold is not None:
            amount=d(threshold)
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

def policy_digest(row):
    fields={k:row[k] for k in ('workspace_id','version','base_revision','actor_id','created','rules','reason')}
    return hashlib.sha256(c.dumps(fields).encode()).hexdigest()

def verify_history(wid,rows,events,workspace_revision):
    """Strict audit reconciliation, including deletion of the most recent version."""
    expected=[];previous=-1
    for n,row in enumerate(rows,1):
        rules=json.loads(row['rules'])
        if (row['workspace_id']!=wid or row['version']!=n or not previous<=row['base_revision']<=workspace_revision
                or row['base_revision']<0 or rules!=canonical(rules) or not 8<=len(row['reason'].strip())<=500):raise ValueError('Workflow history invalid')
        previous=row['base_revision'];expected.append((wid+':'+str(n)+':'+policy_digest(row),row['actor_id']))
    if sorted(expected)!=sorted((x['target'],x['actor_id']) for x in events):raise ValueError('Workflow audit mismatch')

def current(conn,wid):
    rows=[dict(x) for x in conn.execute(select(c.workflow_policies).where(c.workflow_policies.c.workspace_id==wid).order_by(c.workflow_policies.c.version)).mappings()]
    events=[dict(x) for x in conn.execute(select(c.actions.c.target,c.actions.c.actor_id).where(c.actions.c.action=='workflow_policy_set',c.actions.c.target.like(wid+':%'))).mappings()]
    try:
        rev=conn.execute(select(c.spaces.c.revision).where(c.spaces.c.id==wid)).scalar_one()
        verify_history(wid,rows,events,rev)
    except (ValueError,TypeError,KeyError) as e:raise HTTPException(503,'Historique du circuit de validation incoherent.') from e
    if not rows:return {'version':0,'rules':{},'base_revision':0,'reason':'Circuit historique'}
    return dict(rows[-1],rules=json.loads(rows[-1]['rules']))

def eligible(conn,wid,uid,code,action):
    u=conn.execute(select(c.users.c.active).where(c.users.c.id==uid).with_for_update(read=True)).scalar_one_or_none()
    if not u:return False
    role=conn.execute(select(c.members.c.role).where(c.members.c.workspace_id==wid,c.members.c.user_id==uid)).scalar_one_or_none()
    if role!='reviewer' or read_policy(conn,wid,uid)['mode']!='full':return False
    p=get_policy(conn,wid,uid)
    return p is None or action in p['families'].get(catalog()[0][code],[])

def routing_principal(conn,wid,uid,code,r,slot,at):
    """Returns a direct principal or one explicitly delegated principal; never grants ACL."""
    act=SLOTS[slot]
    if not eligible(conn,wid,uid,code,act):return None
    if uid in r[slot]:return uid
    for g in r.get('delegations',[]):
        if g['slot']==slot and g['delegate_id']==uid and g['starts_at']<=at<g['ends_at']:
            if eligible(conn,wid,g['principal_id'],code,act):return g['principal_id']
    return None

def routing_readiness(conn,wid,rules,at):
    """Assess saved routing availability, not permission for a specific record."""
    result={}
    for code,r in rules.items():
        routes={}
        for slot in SLOTS:
            candidates=set(r[slot])|{g['delegate_id'] for g in r.get('delegations',[]) if g['slot']==slot}
            routes[slot]=[(uid,principal) for uid in sorted(candidates)
                          if (principal:=routing_principal(conn,wid,uid,code,r,slot,at)) is not None]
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


def contributors_for(conn,wid,prior,records,code,rid,uid,links):
    ids=sorted({rid}|links.get((code,rid),set()))
    events=c.record_events.c
    contributors=set()
    # Bound SQL parameters even with large journals and SQLite test databases.
    for start in range(0,len(ids),400):
        contributors.update(conn.execute(select(events.actor_id).where(events.workspace_id==wid,
            events.record_id.in_(ids[start:start+400]),events.action.in_(PREPARATION_ACTIONS)).distinct()).scalars())
    for child_id in ids:
        old,new=prior.get(child_id),records.get(child_id)
        if child_id==rid or old==new:continue
        if not old or not new or material(old[1])!=material(new[1]) or (new[1]['status']=='submitted' and old[1]['status']!='submitted'):
            contributors.add(uid)
    return contributors


def roster(conn,wid):
    return [dict(r) for r in conn.execute(select(c.users.c.id,c.users.c.name,c.users.c.active,c.members.c.role).join(c.members,c.members.c.user_id==c.users.c.id).where(c.members.c.workspace_id==wid).order_by(c.users.c.name)).mappings()]

def admin_lock(conn,wid,user):
    c.serialize_workspace(conn,wid)
    if not conn.execute(select(c.users.c.id).where(c.users.c.id==user['id'],c.users.c.active==True,c.users.c.admin==True).with_for_update(read=True)).scalar_one_or_none():reject('Administration requise.',403)
    return conn.execute(select(c.spaces).where(c.spaces.c.id==wid)).mappings().one()

@router.get('/admin/workspaces/{wid}/workflow-policy')
def get_admin(wid:str,user=Depends(c.require_admin)):
    with c.engine().begin() as conn:
        space=admin_lock(conn,wid,user);p=current(conn,wid)
        hist=[dict(x) for x in conn.execute(select(c.workflow_policies.c.version,c.workflow_policies.c.base_revision,c.workflow_policies.c.actor_id,c.workflow_policies.c.created,c.workflow_policies.c.reason).where(c.workflow_policies.c.workspace_id==wid).order_by(c.workflow_policies.c.version.desc()).limit(50)).mappings()]
        return {'policy':p,'forms':FORMS,'threshold_forms':sorted(THRESHOLD_FORMS),'members':roster(conn,wid),
                'history':hist,'label':space['label'],'company_id':space['company_id'],
                'readiness':routing_readiness(conn,wid,p['rules'],int(time.time()))}

@router.put('/admin/workspaces/{wid}/workflow-policy',dependencies=[Depends(c.write_guard)])
def set_admin(wid:str,b:Change,request:Request,user=Depends(c.require_admin)):
    try:rules=canonical({k:v.model_dump() for k,v in b.rules.items()})
    except ValueError as e:reject(str(e))
    if not 8<=len(b.reason.strip())<=500:reject('Motif documente obligatoire.')
    with c.engine().begin() as conn:
        c.serialize_workspace(conn,wid)
        ids={uid for r in rules.values() for k in SLOTS for uid in r[k]} | {g['delegate_id'] for r in rules.values() for g in r.get('delegations',[])}
        if ids and set(conn.execute(select(c.users.c.id).where(c.users.c.id.in_(ids))).scalars())!=ids:reject('Membre ou delegue inconnu.')
        c.lock_accounts(conn,user['id'],*ids)
        c.live_session(conn,request,user,admin=True)
        space=conn.execute(select(c.spaces).where(c.spaces.c.id==wid)).mappings().one();old=current(conn,wid)
        if old['version']!=b.expected_version:reject('Version de politique modifiee.',409)
        state=json.loads(space['state']);records=c.record_map(state)
        changed={k for k in set(rules)|set(old['rules']) if rules.get(k)!=old['rules'].get(k)}
        if not changed:reject('Politique inchangee.',409)
        # Pure withdrawal is safe during an in-flight operation; it never creates
        # a new route. A withdrawn review delegation invalidates that review.
        def withdrawal_only(code):
            before=old['rules'].get(code);after=rules.get(code)
            if not before or not after:return False
            return ({k:v for k,v in before.items() if k!='delegations'}=={k:v for k,v in after.items() if k!='delegations'}
                    and all(g in before.get('delegations',[]) for g in after.get('delegations',[])))
        if any(code in changed and not withdrawal_only(code) and not r.get('deleted') and r['status'] in ('submitted','reviewed') for code,r in records.values()):reject('Retourner ou terminer les dossiers en cours avant de changer leur circuit (sauf retrait pur de delegation).',409)
        # Account locks above cover all routing principals and delegates.
        for code,r in rules.items():
            for k,act in [('reviewers','review'),('approvers','approve'),('senior_approvers','approve')]:
                if any(not eligible(conn,wid,uid,code,act) for uid in r[k]):reject('Membre inactif, non controleur, lecture filtree ou action non habilitee.')
            now=int(time.time())
            for g in r.get('delegations',[]):
                prior=g in old['rules'].get(code,{}).get('delegations',[])
                if not prior and (g['ends_at']<=now or g['starts_at']<now-300):reject('Nouvelle delegation expiree ou retroactive.')
                if g['ends_at']>now and not eligible(conn,wid,g['delegate_id'],code,SLOTS[g['slot']]):reject('Delegue non habilite pour cette action.')
        version=old['version']+1
        if version>2000:reject('Limite de versions atteinte : audit requis.',409)
        row=dict(workspace_id=wid,version=version,base_revision=space['revision'],actor_id=user['id'],created=int(time.time()),rules=c.dumps(rules),reason=b.reason.strip())
        conn.execute(insert(c.workflow_policies).values(**row))
        c.admin_event(conn,user['id'],'workflow_policy_set',wid+':'+str(version)+':'+policy_digest(row))
        return {'version':version,'rules':rules}

@router.get('/workspaces/{wid}/workflow-policy')
def get_member(wid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        _,role=c.lock_workspace(conn,wid,user);p=current(conn,wid)
        # Show routing for this member only, not the complete administrator roster.
        now=int(time.time());uid=user['id']
        return {'version':p['version'],'rules':{code:{'distinct':r['distinct'],'threshold_mad':r['threshold_mad'],
            'can_review':routing_principal(conn,wid,uid,code,r,'reviewers',now) is not None,
            'can_approve':routing_principal(conn,wid,uid,code,r,'approvers',now) is not None,
            'can_approve_senior':routing_principal(conn,wid,uid,code,r,'senior_approvers',now) is not None,
            'delegations':[{'slot':g['slot'],'starts_at':g['starts_at'],'ends_at':g['ends_at'],'active':routing_principal(conn,wid,uid,code,r,g['slot'],now)==g['principal_id']} for g in r.get('delegations',[]) if g['delegate_id']==uid]} for code,r in p['rules'].items()},'role':role}


def operation_amount(code,row,records):
    # Currency must be explicit, no FX and no inferred zero.
    co=records.get(row.get('company'))
    if not co or co[0]!='core.company' or co[1]['values'].get('currency_code')!='MAD':reject('Seuil applicable uniquement aux dossiers MAD.')
    if code=='treasury.payment':
        v=row['values'];amt=d(v.get('amount'))
        if v.get('currency_code')!='MAD' or amt is None or amt<=0:reject('Montant ou devise du reglement invalide pour le seuil.')
        return amt
    from .accounting_ledger import managed,group,validate_entry,amount
    if not managed(row):reject('Seuil exige une ecriture controlee RC22.')
    _,lines=group(records);ls=lines.get(row['id'],[])
    validate_entry(records,row,ls,require_open=True)
    return sum((amount(x['values'].get('debit')) for x in ls),Decimal(0))

def enforce(conn,wid,user,prev,records,at=None):
    # All canonical writes share the workspace lock; ACL and membership changes
    # use the same lock. History is server-owned, never the client audit array.
    p=current(conn,wid);rules=p['rules']
    if not rules:return
    prior=c.record_map(prev);uid=user['id'];now=int(time.time()) if at is None else at
    if 'operations.invoice' in rules:guard_invoice_details(prior,records)
    if 'planning.scenario' in rules:
        from . import budget_approval as ba
        state={**prev,'rows':{}}
        for form,row in records.values():state['rows'].setdefault(form,[]).append(row)
        ba.guard(conn,wid,prior,records,state)
    links=linked_details(prior,records)
    for rid,(code,row) in records.items():
        r=rules.get(code);old=prior.get(rid)
        if not r or not old or old[1]['status']==row['status']:continue
        if code=='planning.scenario' and not (ba.has_budget(prior,rid) or ba.has_budget(records,rid)):continue
        after=row['status']
        if after=='draft':continue # existing independent return rights remain, to recover from revocation
        if after not in ('submitted','reviewed','approved'):continue
        if code=='accounting.journal_entry':
            from .accounting_ledger import managed
            if not managed(row):reject('Circuit configure reserve aux ecritures controlees RC22.')
        senior=False
        if r['threshold_mad'] is not None:senior=operation_amount(code,row,records)>=Decimal(r['threshold_mad'])
        if after=='submitted':
            if not conn.execute(select(c.users.c.active).where(c.users.c.id==uid).with_for_update(read=True)).scalar_one_or_none():reject('Compte inactif.',403)
            continue
        slot='reviewers' if after=='reviewed' else 'senior_approvers' if senior else 'approvers'
        principal=routing_principal(conn,wid,uid,code,r,slot,now)
        if principal is None:reject('Action hors circuit de validation configure ou delegation inactive.',403)
        # Do not let a preparer become a reviewer just because another user submitted.
        contributors=contributors_for(conn,wid,prior,records,code,rid,uid,links)
        if {uid,principal}&contributors:reject('Un preparateur ne peut ni controler ni approuver cette operation.',403)
        if after=='approved':
            hist=conn.execute(select(c.record_events.c.actor_id,c.record_events.c.revision,c.record_events.c.created).where(c.record_events.c.workspace_id==wid,c.record_events.c.record_id==rid,c.record_events.c.action=='reviewed').order_by(c.record_events.c.revision.desc()).limit(1)).first()
            submitted=conn.execute(select(c.record_events.c.revision).where(c.record_events.c.workspace_id==wid,c.record_events.c.record_id==rid,c.record_events.c.action=='submitted').order_by(c.record_events.c.revision.desc()).limit(1)).scalar_one_or_none()
            if not hist or submitted is None or hist.revision<=submitted:reject('Controle independant courant non prouve.',409)
            reviewer_principal=routing_principal(conn,wid,hist.actor_id,code,r,'reviewers',hist.created)
            current_principal=routing_principal(conn,wid,hist.actor_id,code,r,'reviewers',now)
            if reviewer_principal is None or reviewer_principal!=current_principal or {hist.actor_id,reviewer_principal}&contributors:
                reject('Habilitation ou delegation du controleur expiree/revoquee : retourner et controler de nouveau.',409)
            if r['distinct'] and {hist.actor_id,reviewer_principal}&{uid,principal}:reject('Approbateur et titulaire distincts du controleur obligatoires.',403)
