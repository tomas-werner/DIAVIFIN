"""RC32.5A: admin-only atomic read/write policy configuration.
No new role grants. Matrix is a ceiling for generic operations, not a workflow
or business validation decision. Full-read membership still sees the entire dossier.
"""
import hashlib,json
from fastapi import APIRouter,Depends,HTTPException,Request
from pydantic import BaseModel,ConfigDict,Field,StrictBool
from sqlalchemy import select,insert,delete
from . import collaboration as c,read_access as r,write_access as w
from .deployment import settings
from .workflow_builder import admin_lock

router=APIRouter(prefix='/api/collab',tags=['access-matrix'])
from .modules.identity.domain import access_policies as _policies
from .modules.identity.domain.access_policies import ROW_ACTIONS, SPECIAL_CEILING

class ReadConfig(r.Policy):
    model_config=ConfigDict(extra='forbid')

class WriteConfig(BaseModel):
    model_config=ConfigDict(extra='forbid')
    families:dict[str,list[str]]=Field(default_factory=dict,max_length=21)
    special:list[str]=Field(default_factory=list,max_length=4)

class Change(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_digest:str=Field(pattern=r'^[a-f0-9]{64}$')
    read:ReadConfig
    write:WriteConfig
    confirm:StrictBool


def raw_policy(conn,table,wid,uid):
    return conn.execute(select(table.c.policy).where(table.c.workspace_id==wid,table.c.user_id==uid)).scalar_one_or_none()


def snapshot(conn,space,member):
    wid,uid=space['id'],member['id'];role=member['role']
    rp=r.get_policy(conn,wid,uid);wp=w.get_policy(conn,wid,uid)
    rr=raw_policy(conn,c.read_policies,wid,uid);wr=raw_policy(conn,c.write_policies,wid,uid)
    digest=hashlib.sha256(c.dumps({'workspace':wid,'revision':space['revision'],'member':uid,'role':role,'active':member['active'],'read_raw':rr,'write_raw':wr,'read_required':settings.require_read_policy,'write_required':settings.require_write_policy}).encode()).hexdigest()
    if role not in ROW_ACTIONS:raise HTTPException(503,'Role incoherent.')
    families,special=_policies.effective_ceiling(role,member['active'],rp,wp,catalog=w.catalog)
    warnings=[]
    if rr is None:warnings.append('READ_IMPLICIT')
    if wr is None:warnings.append('WRITE_IMPLICIT')
    if wp is None and role!='viewer':warnings.append('WRITE_UNRESTRICTED')
    if rp['mode']=='full':warnings.append('FULL_READ_ALL_YEARS')
    if rp['mode']=='filtered' and rp.get('years') is None:warnings.append('FILTERED_ALL_YEARS')
    if rp.get('years') is not None and not set(rp['years'])<=set(r.fiscal_years(space)):warnings.append('INVALID_YEAR_SCOPE')
    if not member['active']:warnings.append('INACTIVE')
    partial=bool(member['active'] and rp['mode']=='filtered' and 'INVALID_YEAR_SCOPE' not in warnings and r.can_edit(conn,wid,{'id':uid},rp))
    if rp.get('edit_snapshot') and not partial:warnings.append('PARTIAL_EDIT_UNAVAILABLE')
    return {**member,'read':rp,'write':wp,'read_explicit':rr is not None,'write_explicit':wr is not None,'digest':digest,'effective_row_ceiling':families,'effective_special_ceiling':special,'partial_amount_edit':partial,'warnings':warnings}


def roster(conn,wid):
    return [dict(x) for x in conn.execute(select(c.users.c.id,c.users.c.name,c.users.c.login,c.users.c.active,c.users.c.admin,c.members.c.role).join(c.members,c.members.c.user_id==c.users.c.id).where(c.members.c.workspace_id==wid).order_by(c.users.c.name,c.users.c.id)).mappings()]

def standard_forms(space):
    """Use the same reference fields and restrictions as the generic entry screen."""
    from . import form_center, remote_grid as grid
    state = json.loads(space['state'])
    company = space['company_id']
    refs = form_center.reference()
    forms = []
    for form in grid.g.catalog()['forms']:
        code = form['code']
        _, edit, create = grid.field_contract(state, form, company)
        rights = grid.permissions(None, 'editor', form)
        forms.append(dict(code=code, label=form['label'], family=form['family'],
                          protected=bool(refs[code]['seed_missing']),
                          grid_create=bool(company and create and rights['can_create']),
                          grid_edit=bool(company and edit and rights['can_edit'])))
    return forms


@router.get('/admin/workspaces/{wid}/access-matrix')
def matrix(wid:str,request:Request,user=Depends(c.require_admin)):
    with c.engine().begin() as conn:
        space=admin_lock(conn,wid,user)
        c.live_session(conn,request,user,admin=True)
        forms,_=r.catalog()
        members=[snapshot(conn,space,m) for m in roster(conn,wid)]
        from .commissioning import budget_path
        eligible={m['id']:(m['role'],m['write']['families']) for m in members
                  if m['active'] and m['read_explicit'] and m['write_explicit']
                  and m['read']['mode']=='full' and m['write'] is not None}
        return {'workspace_id':wid,'label':space['label'],'revision':space['revision'],
                'years':r.fiscal_years(space),'members':members,'forms':list(forms.values()),
                'standard_forms':standard_forms(space),'budget_path':budget_path(conn,wid,eligible),
                'families':w.catalog()[1],'actions':w.ACTIONS,'special':w.SPECIAL,
                'mandatory':{'read':settings.require_read_policy,'write':settings.require_write_policy}}

@router.put('/admin/workspaces/{wid}/members/{uid}/access-matrix',dependencies=[Depends(c.write_guard)])
def apply(wid:str,uid:str,body:Change,request:Request,user=Depends(c.require_admin)):
    if not body.confirm:raise HTTPException(422,'Confirmation explicite requise.')
    try:
        rp=r.canonical(body.read.mode,body.read.forms,body.read.approved_only,body.read.edit_snapshot,body.read.years)
        wp=w.canonical(body.write.families,body.write.special)
    except (ValueError,TypeError) as e:raise HTTPException(422,str(e)) from e
    with c.engine().begin() as conn:
        c.serialize_workspace(conn,wid)
        c.lock_accounts(conn,user['id'],uid)
        c.live_session(conn,request,user,admin=True)
        space=conn.execute(select(c.spaces).where(c.spaces.c.id==wid)).mappings().one()
        m=next((x for x in roster(conn,wid) if x['id']==uid),None)
        if not m:raise HTTPException(404,'Affectation inconnue.')
        # Account state is read from the roster after acquiring both account locks.
        old=snapshot(conn,space,m)
        if old['digest']!=body.expected_digest:raise HTTPException(409,'Habilitations, role ou revision modifies. Actualiser.')
        r.validate_target(space,m['role'],rp)
        # Require explicit restricted write configuration, even in legacy mode.
        # Existing workflows retain all role, operation and maker-checker guards.
        store_policies(conn, wid, uid, user['id'], rp, wp)
        result=snapshot(conn,space,m)
        # Single transaction: neither half can commit alone. No financial revision change.
        c.admin_event(conn,user['id'],'access_matrix_set',wid+':'+uid+':'+result['digest'])
        return result


def store_policies(conn, wid, uid, actor, read, write):
    """Write both canonical policies and their evidence in the caller's transaction."""
    for table, value, action in ((c.read_policies, read, 'read_policy_set'),
                                 (c.write_policies, write, 'write_policy_set')):
        conn.execute(delete(table).where(table.c.workspace_id == wid, table.c.user_id == uid))
        raw = c.dumps(value)
        conn.execute(insert(table).values(workspace_id=wid, user_id=uid, policy=raw))
        c.admin_event(conn, actor, action, f'{wid}:{uid}:' + hashlib.sha256(raw.encode()).hexdigest())
