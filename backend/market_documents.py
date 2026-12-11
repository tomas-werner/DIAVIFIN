"""Document inventory for a selected market; reuse the encrypted pilot vault.

Only explicit record links are considered. No match by filename, free-text
reference, or local numeric document ID in a hypothetical certificate.
Never copy restricted vault metadata into a shared market simulation.
"""
from sqlalchemy import select
from . import document_vault as vault, market_draft_store as drafts
from .write_access import get_policy

def targets(records,src,contract_id):
    ct=next(x for x in src['contracts'] if x['id']==contract_id)
    cid=src['company_id'];project_id=src['project']['id'];result={}
    def add(rid,form,category,label,require_project=False):
        pair=records.get(rid)
        if not pair or pair[0]!=form:return
        r=pair[1];v=r['values']
        if r.get('company')!=cid or r.get('deleted'):return
        if require_project and v.get('project_id')!=project_id:return
        result[rid]=dict(record_id=rid,year_id=r.get('year') or '',
                         form=form,category=category,label=str(label),status=r['status'])
    add(contract_id,'operations.contract','contract','Marche '+ct['reference'],True)
    evidence=ct.get('documentary_evidence') or {}
    for item in evidence.get('invoices',[]):
        pair=records.get(item['id'])
        if pair and pair[1]['values'].get('contract_id')==contract_id and item['eligible']:
            add(item['id'],'operations.invoice','invoice','Facture / avoir '+str(item['id']))
    for item in evidence.get('progress',[]):
        pair=records.get(item['id'])
        if pair and pair[1]['values'].get('contract_id')==contract_id:
            add(item['id'],'sector.project_progress','other','Decompte '+str(item['id']),True)
    for r,v in drafts.chain(records,drafts.scope(src,contract_id)):
        add(r['id'],drafts.FORM,'other','Simulation v'+str(v['version_no'])+' - '+v['snapshot']['reference'])
    return result

def inventory(conn,wid,user,role,records,src,contract_id):
    choices=targets(records,src,contract_id)
    # Vault quota bounds this query (500 documents); do not read ciphertext,
    # key identifiers, private provider URLs, or invisible reviewer metadata.
    cols=('id','record_id','year_id','name','category','scope','reference','size','sha256','created')
    d=vault.documents
    query=select(*(d.c[k] for k in cols)).where(
        d.c.workspace_id==wid,vault.visible(role),d.c.withdrawn==False
    ).order_by(d.c.created.desc(),d.c.id)
    docs=[]
    for row in conn.execute(query).mappings():
        target=choices.get(row['record_id'])
        if not target or (row['year_id'] and row['year_id']!=target['year_id']):continue
        docs.append({**dict(row),'target_label':target['label']})
    policy=get_policy(conn,wid,user['id'])
    can_deposit=role in ('editor','reviewer') and (policy is None or 'vault_deposit' in policy['special'])
    return dict(targets=list(choices.values()),documents=docs,can_deposit=can_deposit,
                scopes=['team','reviewers'] if role=='reviewer' else ['team'],
                max_document_bytes=vault.upload_limit(),
                content_verified=False,cloud_restore_verified=False,production_authorized=False,
                note='Liens explicites aux fiches du registre. Inventaire courant, non certificat historique a l arrete. Le depot ne valide pas le contenu ni son rapprochement comptable.')
