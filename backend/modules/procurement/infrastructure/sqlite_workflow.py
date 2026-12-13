"""RC07.3 certificate review rehearsal over normalized relational fixture rows.

Only the existing guarded SQLite memory transaction is permitted. No HTTP,
Neon writer, role provisioning, accounting posting, or production authorization.
The trusted fixture creates drafts and their author binding; this module only
previews, submits and decides. A later migration must implement equivalent
database constraints, immutable events, locks and scoped server-side identity.
"""
from sqlalchemy import text
from ..domain import certificate as calc
from backend import normalized_commercial_drafts as guard
from backend import normalized_commercial_workflow as roles
from backend import normalized_commercial_proposals as p

CONTROL='market_rc073.certificate_review'
EVENT='market_rc073.certificate_event'
CERT='market_rc073.certificate'


def _rows(conn,sql,params):
    return [dict(r) for r in conn.execute(text(sql),params).mappings()]


def _one(conn,sql,params):
    result=_rows(conn,sql,params)
    calc.require(len(result)==1,'Reference absente ou non unique')
    return result[0]


def _live(row):
    calc.require(row['validation_status']=='validated' and row['deleted_at'] is None,'Reference non validee')
    return row


def _source(conn,co,contract,no):
    args=dict(co=p.ident(co),ct=p.ident(contract),no=p.ident(no))
    market=_live(_one(conn,'SELECT * FROM operations.contract WHERE company_id=:co AND id=:ct',args))
    calc.require(market['contract_type']=='purchase' and market['currency_code']=='MAD' and market['project_id'] is not None,'Marche achat MAD et projet requis')
    project=_live(_one(conn,'SELECT * FROM core.project WHERE company_id=:co AND id=:id',dict(co=co,id=market['project_id'])))
    supplier=_live(_one(conn,'SELECT * FROM operations.party WHERE company_id=:co AND id=:id',dict(co=co,id=market['party_id'])))
    calc.require(p.flag(supplier['is_supplier']),'Tiers non fournisseur')
    control=_one(conn,f'SELECT * FROM {CONTROL} WHERE company_id=:co AND contract_id=:ct AND certificate_no=:no',args)
    headers=_rows(conn,f'SELECT * FROM {CERT} WHERE company_id=:co AND contract_id=:ct ORDER BY certificate_no',args)
    calc.require(len(headers)==no and [h['certificate_no'] for h in headers]==list(range(1,no+1)),'Historique incomplet ou autre decompte en cours')
    candidate=headers[-1]
    calc.require(candidate['state'] in ('draft','submitted'),'Decompte non modifiable')
    cutoff=calc.day(candidate['measured_on'])
    calc.require(calc.day(market['start_date'])<=cutoff,'Date anterieure au marche')
    evidence=[market,project,supplier]; documents={}
    def doc(did):
        did=p.ident(did)
        if did not in documents:
            d=_one(conn,'SELECT * FROM documents.document WHERE company_id=:co AND id=:id',dict(co=co,id=did))
            import re
            calc.require(d['deleted_at'] is None and isinstance(d['sha256'],str) and re.fullmatch('[0-9a-fA-F]{64}',d['sha256']) is not None,'Piece absente ou empreinte invalide')
            documents[did]=d
        return did
    revisions=[]
    for row in _rows(conn,'SELECT * FROM market_rc073.revision WHERE company_id=:co AND contract_id=:ct AND effective_on<=:cut ORDER BY revision_no',dict(args,cut=str(cutoff))):
        doc(row['document_id']);n=row['revision_no']
        calc.require(row['previous_revision_no']==(n-1 if n>1 else None),'Chaine des avenants incoherente')
        items=_rows(conn,'SELECT r.* FROM market_rc073.revision_item r JOIN market_rc073.item i ON (i.company_id,i.contract_id,i.item_code)=(r.company_id,r.contract_id,r.item_code) WHERE r.company_id=:co AND r.contract_id=:ct AND r.revision_no=:rev ORDER BY r.item_code',dict(args,rev=n))
        count=conn.execute(text('SELECT count(*) FROM market_rc073.revision_item WHERE company_id=:co AND contract_id=:ct AND revision_no=:rev'),dict(args,rev=n)).scalar_one()
        calc.require(count==len(items),'Article du bordereau absent')
        evidence.extend([row,items])
        revisions.append({**{k:row[k] for k in ('revision_no','effective_on','reference','document_id','state')},
                          'items':[{k:i[k] for k in ('item_code','contracted_quantity','unit_price_ht','tax_fraction')} for i in items]})
    advances=[]
    for row in _rows(conn,'SELECT * FROM market_rc073.advance WHERE company_id=:co AND contract_id=:ct ORDER BY advance_no',args):
        pay=_live(_one(conn,'SELECT * FROM treasury.payment WHERE company_id=:co AND id=:id',dict(co=co,id=row['payment_id'])))
        calc.require(pay['party_id']==market['party_id'] and pay['direction']=='outgoing' and pay['payment_state']=='cleared'
                     and pay['currency_code']=='MAD' and p.dec(pay['fx_rate_to_base'])==1
                     and p.money(pay['amount'])==p.money(row['amount_ttc']),'Avance non reglee ou perimetre divergent')
        paid=calc.day(pay['cleared_on'])
        calc.require(paid>=calc.day(pay['payment_date']),'Date de reglement incoherente')
        if paid>cutoff:continue
        doc(row['document_id']);evidence.extend([row,pay])
        advances.append(dict(advance_no=row['advance_no'],payment_id=row['payment_id'],paid_on=str(paid),document_id=row['document_id'],amount_ttc=row['amount_ttc']))
    certificates=[]
    for h in headers:
        n=h['certificate_no'];dt=calc.day(h['measured_on']);doc(h['document_id'])
        calc.require(calc.day(market['start_date'])<=dt and (n==no or h['state']=='validated'),'Decompte anterieur non valide')
        per=_one(conn,'SELECT * FROM core.period WHERE company_id=:co AND id=:id',dict(co=co,id=h['period_id']))
        fy=_one(conn,'SELECT * FROM core.fiscal_year WHERE company_id=:co AND id=:id',dict(co=co,id=per['fiscal_year_id']))
        calc.require(per['period_type']=='month' and calc.day(fy['start_date'])<=calc.day(per['start_date'])<=dt<=calc.day(per['end_date'])<=calc.day(fy['end_date']),'Periode ou exercice divergent')
        if n==no:
            calc.require(not p.flag(per['closed']) and not p.flag(fy['closed']),'Periode de recette fermee')
        if h['legacy_progress_id'] is not None:
            old=_live(_one(conn,'SELECT * FROM sector.project_progress WHERE company_id=:co AND id=:id',dict(co=co,id=h['legacy_progress_id'])))
            calc.require((old['contract_id'],old['project_id'],old['period_id'],old['measured_on'])==(contract,market['project_id'],h['period_id'],h['measured_on']),'Liaison historique divergente')
            evidence.append(old)
        ls=_rows(conn,'SELECT * FROM market_rc073.certificate_line WHERE company_id=:co AND contract_id=:ct AND certificate_no=:n ORDER BY item_code',dict(args,n=n))
        adj=_rows(conn,'SELECT * FROM market_rc073.adjustment WHERE company_id=:co AND contract_id=:ct AND certificate_no=:n ORDER BY line_no',dict(args,n=n))
        calc.require(all(l['revision_no']==h['revision_no'] for l in ls),'Ligne hors avenant')
        for a in adj:doc(a['document_id'])
        # Candidate state/version legitimately change at submit. Every other
        # source field, prior certificate, document and financial input is bound.
        evidence.extend([{k:v for k,v in h.items() if n!=no or k not in ('state','row_version')},per,fy,ls,adj])
        certificates.append(dict(certificate_no=n,revision_no=h['revision_no'],measured_on=h['measured_on'],
            period_start=per['start_date'],period_end=per['end_date'],reference=h['reference'],document_id=h['document_id'],
            state='validated',lines=[{k:l[k] for k in ('item_code','period_quantity')} for l in ls],
            adjustments=[{k:a[k] for k in ('line_no','kind','advance_no','amount_ht','amount_tax','settlement_ttc','reason','document_id')} for a in adj]))
    report=calc.calculate(revisions=revisions,certificates=certificates,advances=advances,cutoff=str(cutoff))
    sha=p.digest([co,contract,no,control['author_id'],evidence,sorted(documents.items()),report])
    return candidate,control,report,sha


def preview(conn,company,login,contract,certificate_no):
    guard._guard(conn)
    actor=guard._actor(conn,company,login)
    h,control,report,sha=_source(conn,company,contract,certificate_no)
    calc.require(h['state']=='draft' and h['row_version']==1 and actor==control['author_id'] and control['submitted_sha256'] is None,'Brouillon ou auteur divergent')
    return dict(source_sha256=sha,report=report,production_authorized=False)


def transition(conn,company,login,contract,certificate_no,expected_version,expected_sha256,action,reason):
    guard._guard(conn)
    p.string(reason,500)
    calc.require(action in ('submit','approve','reject') and type(expected_version) is int and expected_version==(1 if action=='submit' else 2),'Transition ou version invalide')
    import re
    calc.require(isinstance(expected_sha256,str) and re.fullmatch('[0-9a-f]{64}',expected_sha256) is not None,'Empreinte obligatoire')
    args=dict(co=p.ident(company),ct=p.ident(contract),no=p.ident(certificate_no))
    with conn.begin_nested():
        actor=(guard._actor if action=='submit' else roles._reviewer)(conn,company,login)
        h,control,report,sha=_source(conn,company,contract,certificate_no)
        calc.require(sha==expected_sha256 and h['row_version']==expected_version,'Source ou version obsolete')
        events=_rows(conn,f'SELECT version,action,actor_id,source_sha256 FROM {EVENT} WHERE company_id=:co AND contract_id=:ct AND certificate_no=:no ORDER BY version',args)
        if action=='submit':
            calc.require(h['state']=='draft' and actor==control['author_id'] and not events and control['submitted_sha256'] is None,'Soumission interdite')
            updated=conn.execute(text(f'UPDATE {CONTROL} SET submitted_sha256=:sha WHERE company_id=:co AND contract_id=:ct AND certificate_no=:no AND submitted_sha256 IS NULL'),dict(args,sha=sha))
            calc.require(updated.rowcount==1,'Concurrence soumission')
            state='submitted'
        else:
            calc.require(h['state']=='submitted' and actor!=control['author_id'] and control['submitted_sha256']==sha
                         and events==[dict(version=2,action='submit',actor_id=control['author_id'],source_sha256=sha)],'Revue interdite, auto-approbation ou preuve divergente')
            state='validated' if action=='approve' else 'rejected'
        version=expected_version+1
        params=dict(args,state=state,old=h['state'],ver=version,expected=expected_version,actor=actor,action=action,reason=reason,sha=sha)
        changed=conn.execute(text(f'UPDATE {CERT} SET state=:state,row_version=:ver WHERE company_id=:co AND contract_id=:ct AND certificate_no=:no AND state=:old AND row_version=:expected'),params)
        calc.require(changed.rowcount==1,'Version concurrente')
        conn.execute(text(f'INSERT INTO {EVENT}(company_id,contract_id,certificate_no,version,action,actor_id,reason,source_sha256) VALUES(:co,:ct,:no,:ver,:action,:actor,:reason,:sha)'),params)
        after=_one(conn,f'SELECT state,row_version FROM {CERT} WHERE company_id=:co AND contract_id=:ct AND certificate_no=:no',args)
        calc.require(after==dict(state=state,row_version=version),'Relecture de validation divergente')
        return dict(company_id=company,contract_id=contract,certificate_no=certificate_no,state=state,version=version,
                    source_sha256=sha,report=report,production_authorized=False)
