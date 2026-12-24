"""RC31.1: exact legacy projection, one workspace, disposable PostgreSQL only.
Default CLI is a read-only dry-run of an independently verified SQLite copy.
No role, account, approval or official group perimeter is inferred.
"""
import argparse,collections,hashlib,json,os,sqlite3,tempfile
from contextlib import closing
from pathlib import Path
from decimal import Decimal
from sqlalchemy import text
from . import normalized_bridge as b
from . import review_controls as rv
from .backup import backup
from .restore_copy import verify
from .task_assignment import operational_status

ALIASES={
 'local.group':'core.company_group',
 'local.sector':'core.sector_directory',
 'local.collaborator':'core.collaborator_directory',
 'local.group_package':'reporting.group_package',
 'local.group_elimination':'reporting.group_elimination',
 'workflow.mission':'workflow.mission',
 'workflow.task':'workflow.task',
}
# Explicit allowlist; optional metadata is preserved in the source only.
FIELDS={
 'local.group':{'name','code'},
 'local.sector':{'name','description'},
 'local.collaborator':{'code','name','email','function','active'},
 'local.group_package':{'period_id','group_code','entity_code','entity_label','currency_code','source_reference',*rv.KEYS},
 'local.group_elimination':{'period_id','group_code','reference','entity_a','entity_b','kind','amount'},
 'workflow.mission':{'code','label','coordinator_id','start_on','due_on','status','description'},
 'workflow.task':{'period_id','module_code','mission_id','collaborator_id','start_on','label','description','assigned_to','due_on','priority','status','source_type','source_document_id','validation_status','row_version','created_at','updated_at'},
}
BLOCKED_TASK={'assigned_to','source_document_id'}
BLOCKED_MISSION={'coordinator_id'}

def sha(row):return hashlib.sha256(json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def blank(x):return x is None or x==''
def exact(v,k,limit=200,optional=False):
    s=v.get(k)
    if optional and blank(s):return None
    if not isinstance(s,str) or not s.strip() or len(s)>limit or '\x00' in s or s!=s.strip():raise ValueError(k+': texte non vide, sans espaces externes et de longueur admissible requis.')
    return s

def coverage(state,base,extra):
    mapped={r['source_id']:r['table'] for r in base['rows']}
    mapped.update({r['source_id']:r['table'] for r in extra})
    counts={};unmapped=0;deleted=0;active=0
    for form,rows in sorted(state['rows'].items()):
        d={'active':0,'projected':0,'unmapped':0,'archived':0}
        for r in rows:
            if r.get('deleted'):d['archived']+=1;deleted+=1;continue
            d['active']+=1;active+=1
            if r['id'] in mapped:d['projected']+=1
            else:d['unmapped']+=1;unmapped+=1
        counts[form]=d
    if sum(d['projected'] for d in counts.values())!=len(mapped):raise ValueError('Réconciliation des identifiants source impossible.')
    return {'active':active,'projected':len(mapped),'unmapped':unmapped,'archived':deleted,'by_form':counts,'excluded_import_batches':len(state.get('imports',[])),
            'import_receipt_rows_outside_projection':counts.get('imports.batch',{}).get('unmapped',0),'approvals_transferred':False,'full_migration':False}

def prepare(state,wid,revision):
    rows=state['rows'];index={}
    for form,items in rows.items():
        for r in items:
            rid=r.get('id')
            if not isinstance(rid,str) or not rid or rid in index:raise ValueError('Identifiant source absent ou dupliqué, y compris archives.')
            index[rid]=(form,r)
    def active(form):return [r for r in rows.get(form,[]) if not r.get('deleted')]
    companies=active('core.company')
    if len(companies)!=1:raise ValueError('Un seul dossier société actif est requis.')
    co=companies[0];cid=co['id'];cv=co['values'];sector=cv.get('sector_code');group=cv.get('group_id')
    def ref(rid,form):
        if not isinstance(rid,str) or rid not in index or index[rid][0]!=form or index[rid][1].get('deleted'):raise ValueError('Référence absente, archivée ou de type incorrect : '+form)
        r=index[rid][1]
        if form.startswith('local.') and form not in (rv.PACK,rv.ELIM):
            if r.get('company') or r.get('year'):raise ValueError('Répertoire local hors contexte.')
        elif form!='core.company' and r.get('company')!=cid:raise ValueError('Référence hors société : '+form)
        return r
    if not blank(group):ref(group,'local.group')
    sectors=active('local.sector');by_sector={}
    for r in sectors:
        name=exact(r['values'],'name');key=name.casefold()
        if key in by_sector:raise ValueError('Secteur local ambigu ou dupliqué.')
        by_sector[key]=r
    local_sector=None
    if not blank(sector):
        if not isinstance(sector,str):raise ValueError('Secteur source invalide.')
        match=by_sector.get(sector.casefold())
        if match and (match['values']['name']!=sector or sector in b.SECTORS):raise ValueError('Secteur ambigu entre référentiels ou casse différente.')
        if sector not in b.SECTORS:
            if not match:raise ValueError('Secteur non normalisé : créer une correspondance locale explicite.')
            local_sector=match['id']
    base=b.prepare(state,wid,revision,local_sector_override=local_sector is not None)
    extra=[];seen=set();scopes=collections.defaultdict(lambda:[[],[]])
    def add(form,r,v,refs=None):
        if not isinstance(r['values'],dict) or any(k not in FIELDS[form] and not blank(x) for k,x in r['values'].items()):raise ValueError('Champ non mappé non vide : '+form)
        extra.append({'form':form,'table':ALIASES[form],'source_id':r['id'],'source_status':r.get('status','unknown'),'sha256':sha(r),'values':v,'references':refs or {}})
    def unique(key):
        if key in seen:raise ValueError('Clé métier dupliquée : '+key[0])
        seen.add(key)
    for form in ('local.group','local.sector','local.collaborator'):
        for r in active(form):
            ref(r['id'],form);v=r['values'];d={'name':exact(v,'name')}
            if form=='local.group':d['code']=exact(v,'code',100);unique((form,d['code'].casefold()))
            elif form=='local.sector':d['description']=exact(v,'description',4000,True)
            else:
                d['code']=exact(v,'code',100);unique((form,d['code'].casefold()))
                d.update(email=exact(v,'email',320,True),job_function=exact(v,'function',200,True))
                if type(v.get('active')) is not bool:raise ValueError('Statut actif du collaborateur explicite requis.')
                d['active']=v['active']
            add(form,r,d)
    for form in (rv.PACK,rv.ELIM):
        for r in active(form):
            ref(r['id'],form);v=r['values'];pid=exact(v,'period_id',128);period=ref(pid,'core.period')
            if r.get('year')!=period.get('year') or period['values'].get('fiscal_year_id')!=r.get('year'):raise ValueError('Liasse hors exercice.')
            g=exact(v,'group_code',40)
            if not rv.code(g):raise ValueError('Code de périmètre invalide.')
            scopes[(pid,g)][form==rv.ELIM].append(r)
            if form==rv.PACK:
                d={k:exact(v,k,40 if k=='entity_code' else 200) for k in ('entity_code','entity_label','currency_code','source_reference')}
                d.update({k:b.amt(v,k,positive=k!='equity') for k in rv.KEYS})
            else:
                d={k:exact(v,k,200) for k in ('reference','entity_a','entity_b','kind')};d['amount']=b.amt(v,'amount',positive=True)
            d['group_code']=g;add(form,r,d,{'period_id':pid})
    for ps,es in scopes.values():rv.group(ps,es,cv['currency_code'])
    # A local coordinator is a directory reference, not a server identity.
    # Never infer an app_user, even when the displayed names happen to match.
    mission_ids=set(); mission_preserved=collections.Counter(); task_preserved=0
    for r in active('workflow.mission'):
        ref(r['id'],'workflow.mission');v=r['values'];fy=r.get('year')
        ref(fy,'core.fiscal_year')
        if not isinstance(v,dict) or any(k not in FIELDS['workflow.mission'] and not blank(x) for k,x in v.items()):
            raise ValueError('Champ non mappe dans une mission.')
        code=exact(v,'code',200);unique(('workflow.mission',fy,code))
        status=exact(v,'status',32)
        if status not in {'open','in_progress','done','cancelled'}:raise ValueError('Etat de mission invalide.')
        d={'code':code,'label':exact(v,'label',500),'description':exact(v,'description',10000,True),
           'start_on':b.dt(v,'start_on',True),'due_on':b.dt(v,'due_on',True),
           'status':status,'validation_status':'draft'}
        if d['start_on'] and d['due_on'] and d['start_on']>d['due_on']:
            raise ValueError('Dates de mission incompatibles.')
        if not blank(v.get('coordinator_id')):
            mission_preserved['coordinator_identity_unmapped']+=1
            continue
        add('workflow.mission',r,d,{'fiscal_year_id':fy});mission_ids.add(r['id'])
    for r in active('workflow.task'):
        ref(r['id'],'workflow.task');v=r['values']
        if any(not blank(v.get(k)) for k in BLOCKED_TASK):raise ValueError('Tâche avec utilisateur serveur ou justificatif : projection dédiée encore requise.')
        fy=r.get('year');ref(fy,'core.fiscal_year');refs={'fiscal_year_id':fy}
        if not blank(v.get('mission_id')):
            mid=v['mission_id'];m=ref(mid,'workflow.mission')
            if m.get('year')!=fy:raise ValueError('Mission de la tache hors exercice.')
            refs['mission_id']=mid
        if not blank(v.get('period_id')):
            pid=v['period_id'];p=ref(pid,'core.period')
            if p.get('year')!=fy:raise ValueError('Tâche hors exercice.')
            refs['period_id']=pid
        if not blank(v.get('collaborator_id')):
            rid=v['collaborator_id'];ref(rid,'local.collaborator');refs['collaborator_id']=rid
        d={'module_code':exact(v,'module_code',100),'label':exact(v,'label',500),'description':exact(v,'description',10000,True),'status':operational_status(v),'priority':None if blank(v.get('priority')) else b.posint(v,'priority'),'start_on':b.dt(v,'start_on',True),'due_on':b.dt(v,'due_on',True),'source_type':'import','validation_status':'draft'}
        if d['priority'] is not None and d['priority']>5 or d['start_on'] and d['due_on'] and d['start_on']>d['due_on']:raise ValueError('Priorité ou dates de tâche invalides.')
        if not isinstance(v,dict) or any(k not in FIELDS['workflow.task'] and not blank(x) for k,x in v.items()):raise ValueError('Champ non mappe dans une tache.')
        if 'mission_id' in refs and refs['mission_id'] not in mission_ids:
            task_preserved+=1;continue
        add('workflow.task',r,d,refs)
    links={'company_source_id':cid,'group_source_id':None if blank(group) else group,'local_sector_source_id':local_sector}
    result=coverage(state,base,extra)
    result['legacy_projected']=len(extra);result['legacy_source_counts']=dict(collections.Counter(r['form'] for r in extra));result['task_validation_reset_to_draft']=True
    omitted=dict(base['summary']['omitted_nonempty_fields']);omitted.pop('core.company.group_id',None)
    result['base_nonempty_fields_not_projected']=omitted
    result['source_metadata_retained_only_in_pilot']=['source_type','validation_status','row_version','created_at','updated_at','authorizations','documents','audit_history']
    result['pending_task_relations']=sorted(BLOCKED_TASK)
    result['mission_projection']={'projected':len(mission_ids),'preserved':dict(mission_preserved),
                                  'dependent_tasks_preserved':task_preserved,
                                  'user_identity_transferred':False,'approvals_transferred':False}
    result['directory_linked_to_login']=False
    result['source_revision']=revision;result['source_state_sha256']=base['source_state_sha256'];result['scope']='dry_run_legacy_normalization';result['production_authorized']=False
    # The historic bridge summary is kept unchanged except for an explicit extension receipt.
    base['summary']['rc311_extension']=result
    return {'base':base,'extra':extra,'company_links':links,'report':result}

def from_snapshot(source,wid):
    if not source.is_file():raise ValueError('Source SQLite inexistante.')
    with tempfile.TemporaryDirectory(prefix='diavifin-rc311-') as td:
        snap=Path(td)/'source.sqlite3';backup(source,snap)
        with closing(sqlite3.connect(snap)) as conn:
            verify(conn);r=conn.execute('SELECT revision,state FROM pilot_workspaces WHERE id=?',(wid,)).fetchone()
            if not r:raise ValueError('Dossier source introuvable.')
            return prepare(json.loads(r[1]),wid,r[0])

def insert_extension(c,p,ids,org,company):
    wid=p["base"]["workspace_id"];revision=p["base"]["source_revision"]
    for r in p['extra']:
        table=ALIASES[r['form']];v=dict(r['values']);v.update({k:ids[rid] for k,rid in r['references'].items()});v['organization_id' if r['form']=='local.group' else 'company_id']=org if r['form']=='local.group' else company
        q=f"INSERT INTO {table} ({','.join(v)}) VALUES ({','.join(':'+k for k in v)}) RETURNING id,{','.join(v)}"
        row=c.execute(text(q),v).mappings().one()
        from .migration_readback import equal
        if any(not equal(row[k],x) for k,x in v.items()):raise ValueError('Écart après insertion : '+table)
        ids[r['source_id']]=row['id']
        c.execute(text('INSERT INTO pilot_bridge.source_map VALUES (:wid,:rev,:sid,:tab,:tid,:status,:sha)'),{'wid':wid,'rev':revision,'sid':r['source_id'],'tab':table,'tid':row['id'],'status':r['source_status'],'sha':r['sha256']})
    l=p['company_links'];params={'id':company,'g':ids.get(l['group_source_id']),'s':ids.get(l['local_sector_source_id'])}
    r=c.execute(text('UPDATE core.company SET group_id=:g,local_sector_id=:s WHERE id=:id RETURNING group_id,local_sector_id'),params).one()
    if tuple(r)!=(params['g'],params['s']):raise ValueError('Relations société non réconciliées.')
    if c.execute(text('SELECT count(*) FROM pilot_bridge.source_map WHERE workspace_id=:w'),{'w':wid}).scalar_one()!=p['report']['projected']:raise ValueError('Nombre de liens source/cible incohérent.')
    if c.execute(text('SELECT count(*) FROM reporting.v_group_elimination_control WHERE company_id=:c AND NOT within_limit'),{'c':company}).scalar_one():raise ValueError('Surallocation après transfert.')

def apply_synthetic(state,wid,revision,url,org_code='RC311_RECIPE'):
    # Rebuild from source rather than trusting a user-authored SQL plan.
    p=prepare(state,wid,revision)
    def extension(c,base,ids,org,company):
        insert_extension(c,p,ids,org,company)
    result=b.apply_many_test([p['base']],url,org_code,_extension=extension)[0]
    return {'status':result['status'],'mapped':result['mapped'],'report':p['report'],'production_authorized':False}

# Reviewer-only dry-run over a consistent indexed pilot revision; no PG call.
from fastapi import APIRouter,Depends,HTTPException,Response
from . import collaboration as c
router=APIRouter(prefix='/api/collab',tags=['migration-readiness'])
@router.get('/workspaces/{wid}/migration-readiness')
def migration_readiness(wid:str,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.indexed_read(conn,wid,user)
        if role!='reviewer':raise HTTPException(403,'Diagnostic réservé au contrôleur du dossier.')
        revision=space['revision'];state=json.loads(space['state'])
    try:
        result=prepare(state,wid,revision)['report'];result['status']='dry_run_completed'
    except (ValueError,TypeError,KeyError,OverflowError) as exc:
        result={'status':'blocked_source','scope':'dry_run_legacy_normalization','source_revision':revision,'source_state_sha256':b.state_digest(state),'reason':str(exc)[:240] if isinstance(exc,ValueError) else 'Données sources incomplètes ou format invalide.','production_authorized':False}
    with c.engine().connect() as conn:
        current,role=c.access(conn,wid,user)
        if role!='reviewer':raise HTTPException(403,'Diagnostic réservé au contrôleur du dossier.')
        if current['revision']!=revision or b.state_digest(json.loads(current['state']))!=result['source_state_sha256']:raise HTTPException(409,'Dossier modifié pendant le diagnostic. Actualiser.')
    response.headers['Cache-Control']='no-store'
    return result

def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--source',type=Path,required=True);a.add_argument('--workspace',required=True);a.add_argument('--output',type=Path);args=a.parse_args()
    r=from_snapshot(args.source,args.workspace)['report'];s=json.dumps(r,ensure_ascii=False,indent=2)+'\n'
    if args.output:
        with args.output.open('x',encoding='utf-8') as f:f.write(s)
    else:print(s,end='')
if __name__=='__main__':main()
