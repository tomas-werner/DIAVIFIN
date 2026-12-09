"""RC02.5: in-place commercial journal lifecycle, isolated SQLite recipe only.
Reuse RC02.3 source checks and RC02.4 provenance/readback; follow Cloud4
analyst/reviewer separation and V5A numbering convention. No PostgreSQL writer,
HTTP endpoint, real authentication, fiscal certification or production posting.
"""
import json
import re
from sqlalchemy import text
from . import normalized_commercial_proposals as p, normalized_commercial_drafts as d

EVENT='cloud4.commercial_workflow_event'
NUMBER=re.compile(r'V5A-[0-9]{12}')


def _reviewer(conn,company,login):
    p.ident(company);p.string(login,80)
    rows=conn.execute(text('''SELECT DISTINCT u.id FROM cloud4.login_scope s
        JOIN core.app_user u ON u.id=s.user_id AND u.active=1
        JOIN core.company c ON c.id=:co AND c.active=1
        JOIN core.company_access a ON a.organization_id=c.organization_id AND a.company_id=c.id AND a.user_id=u.id
        JOIN core.organization_member m ON m.organization_id=a.organization_id AND m.user_id=a.user_id AND m.role_code=a.role_code
        WHERE s.login_name=:login AND m.active=1 AND a.role_code IN ('reviewer','director')'''),{'co':company,'login':login}).scalars().all()
    if len(rows)!=1:p.fail('Droit de revue refuse')
    return p.ident(rows[0])


def _load(conn,co,eid,sha):
    if not isinstance(sha,str) or not re.fullmatch(r'[0-9a-f]{64}',sha):p.fail('Empreinte requise')
    link=conn.execute(text(f'SELECT * FROM {d.LINK} WHERE company_id=:co AND entry_id=:id'),{'co':co,'id':eid}).mappings().one_or_none()
    if link is None or link['preview_sha256']!=sha:p.fail('Liaison introuvable ou empreinte divergente')
    try:payload=json.loads(link['payload']);request=payload['configuration']
    except (ValueError,TypeError,KeyError):p.fail('Provenance invalide')
    preview=p._preview(conn,co,request,own_draft_id=eid)
    if preview!=payload or preview['sha256']!=sha or preview['source_digest']!=link['source_sha256'] or preview['source_revision']!=link['source_revision']:p.fail('Source modifiee depuis le brouillon')
    sid=preview['source_id'];kind=preview['source_kind']
    if (link['invoice_id'],link['payment_id'])!=((sid,None) if kind=='invoice' else (None,sid)):p.fail('Origine divergente')
    header,lines=d._snapshot(conn,co,preview,p.ident(link['author_id']))
    # Align with historical numbered workflow: exactly one monthly period.
    periods=conn.execute(text("SELECT id,closed FROM core.period WHERE company_id=:co AND period_type='month' AND :day BETWEEN start_date AND end_date"),{'co':co,'day':header['accounting_date']}).mappings().all()
    if len(periods)!=1 or periods[0]['id']!=header['period_id'] or p.flag(periods[0]['closed']):p.fail('Periode mensuelle unique ouverte requise')
    events=[dict(x) for x in conn.execute(text(f'SELECT company_id,entry_id,version,action,actor_id,reason,entry_number,preview_sha256,line_ids FROM {EVENT} WHERE company_id=:co AND entry_id=:id ORDER BY version'),{'co':co,'id':eid}).mappings()]
    ids=_ids(conn,co,eid)
    if len(ids)!=len(lines):p.fail('Identites de lignes divergentes')
    return link,header,lines,events,ids


def _ids(conn,co,eid):
    return [p.ident(i) for i in conn.execute(text(f'SELECT id FROM {d.LINE} WHERE company_id=:co AND entry_id=:id ORDER BY line_number'),{'co':co,'id':eid}).scalars()]


def _number(conn,header):
    # SQLite memory rehearsal only. PostgreSQL must lock company and use the
    # shared unique key; rejected/deleted numbers are never recycled here.
    nums=conn.execute(text(f'SELECT entry_number FROM {d.ENTRY} WHERE company_id=:company_id AND journal_id=:journal_id AND period_id=:period_id'),{k:header[k] for k in ('company_id','journal_id','period_id')}).scalars()
    maximum=max((int(n[4:]) for n in nums if isinstance(n,str) and NUMBER.fullmatch(n)),default=0)
    if maximum>=999999999999:p.fail('Numerotation epuisee')
    return f'V5A-{maximum+1:012d}'


def _updated(header,lines,version,actor,number,status):
    posting='posted' if status=='validated' else 'draft'
    h={**header,'entry_number':number,'validation_status':status,'posting_state':posting,'updated_by':actor,'row_version':version}
    ls=[{**r,'validation_status':status,'updated_by':actor,'row_version':version} for r in lines]
    return h,ls


def _event(co,eid,version,action,actor,reason,number,sha,ids):
    return dict(company_id=co,entry_id=eid,version=version,action=action,actor_id=actor,reason=reason,entry_number=number,preview_sha256=sha,line_ids=json.dumps(ids,separators=(',',':')))


def transition(conn,authorized_company_id,authenticated_login,entry_id,expected_version,expected_sha256,action,reason):
    """Submit by original author; approve/reject by distinct reviewer/director.
    Same entry and line ids, exact source and ledger readback, atomic event.
    Stale/terminal requests are rejected (no replay, edit, or resubmission).
    The trusted test caller owns the physical outer transaction.
    """
    d._guard(conn);co=p.ident(authorized_company_id);eid=p.ident(entry_id)
    if action not in ('submit','approve','reject') or type(expected_version) is not int or expected_version!=(1 if action=='submit' else 2):p.fail('Transition ou version invalide')
    p.string(reason,500)
    with conn.begin_nested():
        actor=(d._actor if action=='submit' else _reviewer)(conn,co,authenticated_login)
        link,h,ls,events,ids=_load(conn,co,eid,expected_sha256)
        if action=='submit':
            if actor!=link['author_id'] or events:p.fail('Auteur ou etat de soumission incompatible')
            before_h,before_ls=h,ls
            number=_number(conn,h);status='submitted'
        else:
            if actor==link['author_id'] or len(events)!=1:p.fail('Auto-approbation ou etat de revue incompatible')
            e=events[0];number=e['entry_number']
            if not isinstance(number,str) or not NUMBER.fullmatch(number) or number.endswith('-000000000000'):p.fail('Numero soumis invalide')
            p.string(e['reason'],500)
            if e!=_event(co,eid,2,'submit',link['author_id'],e['reason'],number,expected_sha256,ids):p.fail('Evenement de soumission divergent')
            before_h,before_ls=_updated(h,ls,2,link['author_id'],number,'submitted')
            status='validated' if action=='approve' else 'rejected'
        d._readback(conn,co,eid,before_h,before_ls)
        version=expected_version+1
        after_h,after_ls=_updated(h,ls,version,actor,number,status)
        params=dict(co=co,eid=eid,old=expected_version,old_status=before_h['validation_status'],status=status,actor=actor,version=version,number=number,posting=after_h['posting_state'])
        result=conn.execute(text(f'UPDATE {d.ENTRY} SET entry_number=:number,posting_state=:posting,validation_status=:status,updated_by=:actor,row_version=:version WHERE company_id=:co AND id=:eid AND row_version=:old AND validation_status=:old_status AND deleted_at IS NULL'),params)
        if result.rowcount!=1:p.fail('Entete concurrente')
        result=conn.execute(text(f'UPDATE {d.LINE} SET validation_status=:status,updated_by=:actor,row_version=:version WHERE company_id=:co AND entry_id=:eid AND row_version=:old AND validation_status=:old_status AND deleted_at IS NULL'),params)
        if result.rowcount!=len(ls):p.fail('Lignes concurrentes')
        event=_event(co,eid,version,action,actor,reason,number,expected_sha256,ids)
        d._insert(conn,EVENT,event)
        # Re-read source, link, all lines, event and identities after all writes.
        link2,h2,ls2,ev2,ids2=_load(conn,co,eid,expected_sha256)
        if dict(link2)!=dict(link) or h2!=h or ls2!=ls or ev2!=events+[event] or ids2!=ids:p.fail('Provenance ou journal de revue divergent')
        d._readback(conn,co,eid,after_h,after_ls)
        return {'schema':'diavifin.v5.rc025.commercial-workflow-receipt.v1','company_id':co,'entry_id':eid,'line_ids':ids,'entry_number':number,'version':version,'state':status,'posting_state':after_h['posting_state'],'actor_id':actor,'preview_sha256':expected_sha256,'recipe_only':True,'production_authorized':False,'postgresql_runtime_verified':False}
