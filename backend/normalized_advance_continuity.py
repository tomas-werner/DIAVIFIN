"""RC02.9: reconcile verified historical advance batches and allow new lots.
In-memory SQLite recipe only. No closed-year certification, reversal or
refused-batch release. Public RC02.7/8 behaviour remains unchanged.
"""
import json
from sqlalchemy import text
from . import normalized_auxiliary_reconciliation as r, normalized_advance_workflow as m, normalized_commercial_proposals as p, normalized_commercial_drafts as d, normalized_commercial_workflow as w


def _history(c,co,pid,direction,issues,plans):
    current={x['allocation_id']:x for x in plans}
    if len(current)!=len(plans):p.fail('Affectations dupliquees dans le rapprochement')
    batches=r._rows(c,f'SELECT id,report_sha256 FROM {m.BATCH} WHERE company_id=:co AND party_id=:pid AND direction=:direction ORDER BY id',dict(co=co,pid=pid,direction=direction))
    covered=set();used=set();all_entries=set();all_lines=set();history=[];nonapproved=0
    try:
        for rec in batches:
            b,report,data,events=m._load(c,co,rec['id'],rec['report_sha256'])
            if report['state']!='matched_in_recipe' or report['issues'] or report['production_authorized'] is not False or report['schema']!='diavifin.v5.rc027.auxiliary-reconciliation.v1':p.fail('Rapport historique non concordant')
            author=p.ident(b['author_id']);numbers={};status='draft';version=1;actor=author
            if len(events)>2:p.fail('Historique de decisions divergent')
            keys={str(i['entry_id']) for i,*_ in data}
            if events:
                first=events[0];numbers=json.loads(first['numbers'])
                if not isinstance(numbers,dict) or set(numbers)!=keys or len(set(numbers.values()))!=len(keys) or any(not isinstance(n,str) or not w.NUMBER.fullmatch(n) or n.endswith('-000000000000') for n in numbers.values()):p.fail('Numerotation historique divergente')
                p.string(first['reason'],500)
                if {k:v for k,v in first.items() if k!='id'}!=m._event(b,2,'submit',author,first['reason'],numbers):p.fail('Soumission historique divergente')
                status='submitted';version=2
            if len(events)==2:
                last=events[1];actor=p.ident(last['actor_id']);p.string(last['reason'],500)
                if actor==author or last['action'] not in ('approve','reject') or {k:v for k,v in last.items() if k!='id'}!=m._event(b,3,last['action'],actor,last['reason'],numbers):p.fail('Decision historique divergente')
                status='validated' if last['action']=='approve' else 'rejected';version=3
            if nonapproved:p.fail('Lot historique non approuve suivi d un autre lot')
            if status!='validated':nonapproved+=1
            for i,h,ls,ids in data:
                aid=p.ident(i['allocation_id']);eid=p.ident(i['entry_id']);plan=current.get(aid)
                if aid in used or eid in all_entries or len(set(ids))!=2 or all_lines.intersection(ids):p.fail('Liaison historique dupliquee')
                if plan is None or plan['sha256']!=i['plan_sha256']:p.fail('Provenance historique non concordante')
                used.add(aid);all_entries.add(eid);all_lines.update(ids)
                if version>1:h,ls=w._updated(h,ls,version,actor,numbers[str(eid)],status)
                d._readback(c,co,eid,h,ls)
                if status=='validated':
                    # Only the exact previously unexplained posted lines are
                    # covered. Never hide status, net, or unrelated issues.
                    for lid in ids:
                        if sum(x==dict(code='UNLINKED_POSTED_LINE',line_id=lid,entry_id=eid) for x in issues)!=1:p.fail('Ligne historique absente du rapprochement')
                        covered.add((eid,lid))
                    history.append(dict(batch_id=b['id'],allocation_id=aid,entry_id=eid,line_ids=ids,amount=plan['amount'],plan_sha256=plan['sha256'],report_sha256=b['report_sha256'],approved_by=actor))
        if nonapproved>1:p.fail('Lots actifs multiples')
    except (ValueError,TypeError,KeyError) as exc:
        return issues+[dict(code='RECLASS_HISTORY_NOT_VERIFIED',detail=str(exc))],plans,[]
    remaining=[x for x in issues if not (x['code']=='UNLINKED_POSTED_LINE' and (x.get('entry_id'),x.get('line_id')) in covered)]
    completed={x['allocation_id'] for x in history}
    return remaining,[x for x in plans if x['allocation_id'] not in completed],history


def reconcile(c,company,login,party_id,direction):
    return r._reconcile(c,company,login,party_id,direction,history=_history)


def create_batch(c,company,login,party_id,direction,journal_id,expected_report_sha256):
    return m._create_batch(c,company,login,party_id,direction,journal_id,expected_report_sha256,reconcile=reconcile,multiple=True)


def _posted_check(c,b,report,data,login):
    after=reconcile(c,b['company_id'],login,b['party_id'],b['direction'])
    expected={(i['allocation_id'],i['entry_id'],tuple(ids)) for i,_,_,ids in data}
    prior=report.get('verified_reclassifications',[]);actual=after.get('verified_reclassifications',[])
    added={(x['allocation_id'],x['entry_id'],tuple(x['line_ids'])) for x in actual if x['batch_id']==b['id']}
    if after['issues'] or after['proposals'] or after['state']!='matched_in_recipe' or added!=expected or [x for x in actual if x['batch_id']!=b['id']]!=prior:p.fail('Historique apres reclassement divergent')
    if any(after[k]!=report['projected_'+k[7:]] for k in ('ledger_normal','ledger_advance','ledger_net')) or after['commercial_net']!=report['commercial_net'] or after['sources']!=report['sources'] or after['difference']!='0.00':p.fail('Solde apres reclassement divergent')
    return after


def transition(c,company,login,batch_id,expected_version,sha,action,reason):
    return m._transition(c,company,login,batch_id,expected_version,sha,action,reason,reconcile=reconcile,posted_check=_posted_check)
