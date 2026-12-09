"""RC02.8: atomic per-party advance reclassification batch, SQLite recipe only.
One immutable batch per company/party/direction; no repeated historical cycle,
HTTP/PG writer, or real posting. RC02.7 remains unchanged and fail-closed.
"""
import json
from sqlalchemy import text
from . import normalized_auxiliary_reconciliation as r, normalized_commercial_proposals as p, normalized_commercial_drafts as d, normalized_commercial_workflow as w, normalized_commercial_allocations as a

BATCH='cloud4.advance_reclass_batch'
ITEM='cloud4.advance_reclass_item'
EVENT='cloud4.advance_reclass_event'


def _json(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'))
def _one(c,t,co,bid):
    row=c.execute(text(f'SELECT * FROM {t} WHERE company_id=:co AND id=:bid'),dict(co=co,bid=bid)).mappings().one_or_none()
    if row is None:p.fail('Lot absent ou hors societe')
    return dict(row)


def _children(c,t,co,bid,order):
    return r._rows(c,f'SELECT * FROM {t} WHERE company_id=:co AND batch_id=:bid ORDER BY {order}',dict(co=co,bid=bid))


def _snapshot(c,co,plan,jid,actor):
    journal=a._valid(a._one(c,'accounting.journal',co,jid))
    if journal['journal_type']!='general':p.fail('Journal OD requis')
    day=p.day(plan['accounting_date']).isoformat();a._period(c,co,day)
    period=c.execute(text("SELECT id FROM core.period WHERE company_id=:co AND period_type='month' AND :day BETWEEN start_date AND end_date"),dict(co=co,day=day)).scalar_one()
    aid=p.ident(plan['allocation_id']);ref=f'V5R-A-{aid}'
    h=dict(company_id=co,journal_id=jid,period_id=period,entry_number=ref,accounting_date=day,piece_date=day,piece_reference=ref,label='Reclassement avance affectation '+str(aid),posting_state='draft',source_type='calculated',source_document_id=None,validation_status='draft',created_by=actor,updated_by=actor,row_version=1,deleted_at=None)
    ls=[dict(company_id=co,line_number=i,account_id=z['account_id'],auxiliary_code=z['auxiliary_code'],label=h['label'],debit=z['debit'],credit=z['credit'],value_date=None,project_id=None,cost_center_id=None,payment_reference=None,cheque_number=None,source_type='calculated',source_document_id=None,validation_status='draft',created_by=actor,updated_by=actor,row_version=1,deleted_at=None) for i,z in enumerate(plan['lines'],1)]
    if len(ls)!=2 or sum(p.money(z['debit']) for z in ls)!=p.money(plan['amount']) or sum(p.money(z['credit']) for z in ls)!=p.money(plan['amount']):p.fail('Reclassement non equilibre')
    return h,ls


def _report(c,co,login,pid,direction,reconcile=r.reconcile):
    report=reconcile(c,co,login,pid,direction)
    if report['state']!='matched_in_recipe' or not report['proposals']:p.fail('Rapprochement non concordant ou sans proposition')
    return report


def _load(c,co,bid,sha):
    b=_one(c,BATCH,co,bid)
    if b['report_sha256']!=sha:p.fail('Empreinte de rapport divergente')
    report=json.loads(b['payload']);expected={k:v for k,v in report.items() if k!='sha256'}
    if report['sha256']!=sha or p.digest(expected)!=sha or (report['company_id'],report['party_id'],report['direction'])!=(co,b['party_id'],b['direction']):p.fail('Rapport altere')
    items=_children(c,ITEM,co,bid,'allocation_id');plans=sorted(report['proposals'],key=lambda x:x['allocation_id'])
    if len(items)!=len(plans) or not items:p.fail('Composition du lot divergente')
    data=[]
    for i,plan in zip(items,plans):
        if i['allocation_id']!=plan['allocation_id'] or i['plan_sha256']!=plan['sha256'] or p.digest({k:v for k,v in plan.items() if k!='sha256'})!=plan['sha256']:p.fail('Liaison affectation divergente')
        h,ls=_snapshot(c,co,plan,b['journal_id'],b['author_id']);eid=p.ident(i['entry_id']);ids=w._ids(c,co,eid)
        if len(ids)!=2 or json.loads(i['line_ids'])!=ids:p.fail('Identites de lignes divergentes')
        data.append((i,h,ls,ids))
    ev=_children(c,EVENT,co,bid,'version')
    return b,report,data,ev


def _receipt(b,data,status,version,replayed=False):
    return dict(schema='diavifin.v5.rc028.advance-batch-receipt.v1',company_id=b['company_id'],batch_id=b['id'],report_sha256=b['report_sha256'],entry_ids=[i['entry_id'] for i,*_ in data],allocation_ids=[i['allocation_id'] for i,*_ in data],amount=str(sum((p.money(ls[0]['debit']) for _,_,ls,_ in data),p.ZERO)),state=status,version=version,replayed=replayed,recipe_only=True,production_authorized=False,postgresql_runtime_verified=False)


def create_batch(c,company,login,party_id,direction,journal_id,expected_report_sha256):
    return _create_batch(c,company,login,party_id,direction,journal_id,expected_report_sha256)


def _create_batch(c,company,login,party_id,direction,journal_id,expected_report_sha256,*,reconcile=r.reconcile,multiple=False):
    d._guard(c);co=p.ident(company);pid=p.ident(party_id);jid=p.ident(journal_id)
    with c.begin_nested():
        actor=d._actor(c,co,login);report=_report(c,co,login,pid,direction,reconcile)
        if report['sha256']!=expected_report_sha256:p.fail('Rapport obsolete')
        if multiple:
            # Refused allocations are not released in this candidate. Only a
            # fully approved predecessor permits a new batch for this party.
            prior=r._rows(c,f'SELECT id,report_sha256 FROM {BATCH} WHERE company_id=:co AND party_id=:pid AND direction=:direction ORDER BY id',dict(co=co,pid=pid,direction=direction))
            active=[]
            for previous in prior:
                events=_children(c,EVENT,co,previous['id'],'version')
                if len(events)!=2 or events[-1]['action']!='approve':active.append(previous)
            if len(active)>1:p.fail('Lots actifs ou refuses multiples')
            found=active[0]['id'] if active else None
        else:
            found=c.execute(text(f'SELECT id FROM {BATCH} WHERE company_id=:co AND party_id=:pid AND direction=:direction'),dict(co=co,pid=pid,direction=direction)).scalar_one_or_none()
        if found is not None:
            b,_,data,ev=_load(c,co,found,expected_report_sha256)
            if ev or b['author_id']!=actor or b['journal_id']!=jid:p.fail('Lot existant non rejouable')
            for i,h,ls,_ in data:d._readback(c,co,i['entry_id'],h,ls)
            return _receipt(b,data,'draft',1,True)
        bid=d._insert(c,BATCH,dict(company_id=co,party_id=pid,direction=direction,journal_id=jid,author_id=actor,report_sha256=report['sha256'],payload=_json(report)))
        for plan in report['proposals']:
            h,ls=_snapshot(c,co,plan,jid,actor)
            if c.execute(text(f'SELECT count(*) FROM {d.ENTRY} WHERE company_id=:co AND piece_reference=:ref'),dict(co=co,ref=h['piece_reference'])).scalar_one():p.fail('Reference de reclassement deja utilisee')
            eid=d._insert(c,d.ENTRY,h);ids=[d._insert(c,d.LINE,{**z,'entry_id':eid}) for z in ls]
            d._insert(c,ITEM,dict(company_id=co,batch_id=bid,allocation_id=plan['allocation_id'],entry_id=eid,plan_sha256=plan['sha256'],line_ids=_json(ids)))
        b,stored,data,ev=_load(c,co,bid,report['sha256'])
        if stored!=report or ev or b['author_id']!=actor or b['journal_id']!=jid:p.fail('Lot divergent')
        for i,h,ls,_ in data:d._readback(c,co,i['entry_id'],h,ls)
        if _report(c,co,login,pid,direction,reconcile)!=report:p.fail('Source modifiee pendant creation')
        return _receipt(b,data,'draft',1)


def _event(b,version,action,actor,reason,numbers):
    return dict(company_id=b['company_id'],batch_id=b['id'],version=version,action=action,actor_id=actor,reason=reason,report_sha256=b['report_sha256'],numbers=_json(numbers))


def _posted_check(c,b,report,data,login):
    after=r.reconcile(c,b['company_id'],login,b['party_id'],b['direction'])
    expected={(i['entry_id'],lid) for i,_,_,ids in data for lid in ids}
    actual={(x.get('entry_id'),x.get('line_id')) for x in after['issues'] if x['code']=='UNLINKED_POSTED_LINE'}
    if len(after['issues'])!=len(expected) or actual!=expected or any(x['code']!='UNLINKED_POSTED_LINE' for x in after['issues']):p.fail('Ecart auxiliaire apres reclassement')
    if any(after[k]!=report['projected_'+k[7:]] for k in ('ledger_normal','ledger_advance','ledger_net')) or after['commercial_net']!=report['commercial_net'] or after['sources']!=report['sources'] or after['difference']!='0.00':p.fail('Solde apres reclassement divergent')
    return after


def transition(c,company,login,batch_id,expected_version,sha,action,reason):
    return _transition(c,company,login,batch_id,expected_version,sha,action,reason)


def _transition(c,company,login,batch_id,expected_version,sha,action,reason,*,reconcile=r.reconcile,posted_check=_posted_check):
    d._guard(c);co=p.ident(company);bid=p.ident(batch_id);p.string(reason,500)
    if action not in ('submit','approve','reject') or type(expected_version) is not int or expected_version!=(1 if action=='submit' else 2):p.fail('Transition invalide')
    with c.begin_nested():
        actor=(d._actor if action=='submit' else w._reviewer)(c,co,login)
        b,report,data,ev=_load(c,co,bid,sha)
        if _report(c,co,login,b['party_id'],b['direction'],reconcile)!=report:p.fail('Sources modifiees')
        numbers={}
        if action=='submit':
            if actor!=b['author_id'] or ev:p.fail('Auteur ou etat invalide')
        else:
            if actor==b['author_id'] or len(ev)!=1:p.fail('Revue non autorisee')
            prior={k:v for k,v in ev[0].items() if k!='id'};numbers=json.loads(prior['numbers']);p.string(prior['reason'],500)
            if prior!=_event(b,2,'submit',b['author_id'],prior['reason'],numbers) or set(numbers)!={str(i['entry_id']) for i,*_ in data} or any(not w.NUMBER.fullmatch(n) or n.endswith('-000000000000') for n in numbers.values()):p.fail('Soumission divergente')
        status={'submit':'submitted','approve':'validated','reject':'rejected'}[action];version=expected_version+1;expected=[]
        for i,h,ls,ids in data:
            eid=i['entry_id'];key=str(eid)
            if action=='submit':
                d._readback(c,co,eid,h,ls);numbers[key]=w._number(c,h)
            else:
                bh,bl=w._updated(h,ls,2,b['author_id'],numbers[key],'submitted');d._readback(c,co,eid,bh,bl)
            ah,al=w._updated(h,ls,version,actor,numbers[key],status)
            params=dict(co=co,eid=eid,old=expected_version,old_status='draft' if action=='submit' else 'submitted',status=status,actor=actor,version=version,number=numbers[key],posting=ah['posting_state'])
            if c.execute(text(f'UPDATE {d.ENTRY} SET entry_number=:number,posting_state=:posting,validation_status=:status,updated_by=:actor,row_version=:version WHERE company_id=:co AND id=:eid AND row_version=:old AND validation_status=:old_status AND deleted_at IS NULL'),params).rowcount!=1:p.fail('Entete concurrente')
            if c.execute(text(f'UPDATE {d.LINE} SET validation_status=:status,updated_by=:actor,row_version=:version WHERE company_id=:co AND entry_id=:eid AND row_version=:old AND validation_status=:old_status AND deleted_at IS NULL'),params).rowcount!=2:p.fail('Lignes concurrentes')
            expected.append((eid,ah,al,ids))
        event=_event(b,version,action,actor,reason,numbers);d._insert(c,EVENT,event)
        b2,report2,data2,ev2=_load(c,co,bid,sha)
        if b2!=b or report2!=report or data2!=data or len(ev2)!=len(ev)+1 or ev2[:-1]!=ev or {k:v for k,v in ev2[-1].items() if k!='id'}!=event:p.fail('Journal de decisions divergent')
        for eid,h,ls,ids in expected:
            d._readback(c,co,eid,h,ls)
            if w._ids(c,co,eid)!=ids:p.fail('Identites modifiees')
        if action=='approve':posted_check(c,b,report,data,login)
        elif _report(c,co,login,b['party_id'],b['direction'],reconcile)!=report:p.fail('Source modifiee')
        return _receipt(b,data,status,version)
