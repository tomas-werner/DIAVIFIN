"""Controlled cumulative Sage preview and draft-only incremental intake.
Analytical allocation proposals remain read-only in this module.
"""
from collections import Counter, defaultdict, deque
from decimal import Decimal
from hashlib import sha256
import json
import re
from fastapi import APIRouter, Depends, File, Form, UploadFile, Request
from fastapi.responses import Response
from pydantic import Field
from . import collaboration as c, accounting_ledger as l, sage_intake as s
from . import sage_distribution as dist, analytic_budget as budget
from .write_access import get_policy

router = APIRouter(prefix='/api/collab', tags=['actual-intake-preview'])
DELTA_ENGINE = 'diavifin.sage-incremental-preview.v1'
ALLOC_ENGINE = 'diavifin.analytic-allocation-preview.v1'


def digest(value):
    return sha256(c.dumps(value).encode()).hexdigest()


def group_key(row):
    return (row['date'], row['journal'], row['piece'])


def signature(rows, *, with_matching=True):
    # Running balance and source row numbers can change on re-export. Preserve
    # all economic source fields and multiplicity, independent of file order.
    fields = (('account_code', 'label', 'matching_code', 'debit', 'credit') if with_matching
              else ('account_code', 'label', 'debit', 'credit'))
    return sorted(tuple(x[k] for k in fields) for x in rows)


def groups(rows):
    out = defaultdict(list)
    for row in rows:
        out[group_key(row)].append(row)
    return dict(out)


def valid_source_groups(rows):
    for key, ls in groups(rows).items():
        if (not key[2] or not 2 <= len(ls) <= dist.MAX_GROUP_LINES or
            len({x['account_code'] for x in ls}) < 2 or
            any(x['debit'] % 100 or x['credit'] % 100 or
                (x['debit'] > 0) == (x['credit'] > 0) for x in ls) or
            sum(x['debit'] - x['credit'] for x in ls)):
            l.fail('Groupes Sage non admissibles : export detaille et identifiants a confirmer.')


def compare_exports(state, revision, company, parent_id, old_raw, new_raw,
                    period_id, encoding, opening_code, confirmed_groups=False, *, internal=False):
    rec = c.record_map(state)
    batch = l.row('imports.batch', rec, parent_id, company)
    m = s.receipt(batch)
    if not m or not m.get('journal_manifest'):
        l.fail('Recu initial de reprise detaillee obligatoire.')
    if sha256(old_raw).hexdigest() != m['sha256']:
        l.fail('Le fichier precedent ne correspond pas au recu Sage.', 409)
    if encoding != m['encoding'] or opening_code.upper() != m['opening_code']:
        l.fail('Encodage ou journal d ouverture different du recu initial.')
    s.verify_journal_receipts(rec)
    old_rows = []
    old_summary, _ = s.parse(old_raw, encoding, s.iso(m['period_start']),
                             s.iso(m['period_end']), opening_code, old_rows)
    if not old_summary['eligible'] or old_summary['lines'] != m['lines']:
        l.fail('Source precedente invalide ou couverture differente du recu.')
    valid_source_groups(old_rows)
    new_rows = []
    new_summary, balances = s.plan(state, revision, new_raw, encoding, period_id,
                                    opening_code, new_rows)
    if (new_summary['year_id'] != batch['year'] or
        new_summary['period_start'] != m['period_start'] or
        new_summary['period_end'] < m['period_end'] or
        new_summary['currency'] != m['currency']):
        l.fail('Le nouveau cumul doit conserver le meme exercice et elargir la couverture.')
    if new_summary['blocking_counts']:
        l.fail('Source cumulative invalide : corriger les controles de balance.')
    valid_source_groups(new_rows)
    old, new = groups(old_rows), groups(new_rows)
    # Match the sealed receipt to the exact original grouping and verify that
    # none of its entries has been retired or lost. No inference from amounts.
    combined = s.cumulative_manifest(m)
    manifest = {(x['date'], x['journal'], x['piece']): x for x in combined}
    if len(manifest) != len(combined) or set(manifest) != set(old):
        l.fail('Couverture des groupes du recu initial divergente.')
    for k, item in manifest.items():
        e = l.row(l.ENTRY, rec, item['entry_id'], company, batch['year'])
        if sorted(item['source_lines']) != sorted(x['source_line'] for x in old[k]):
            l.fail('Numerotation source du recu initial divergente.')
        if e['status'] != 'approved':
            l.fail('Le journal initial doit etre comptabilise avant reprise incrementale.')
    common = set(old) & set(new)
    same = {k for k in common if signature(old[k]) == signature(new[k])}
    changed = common - same
    # Report the reason for an old group changing without relaxing the veto
    # or joining individual lines by amount, account or display order.
    matching_only = {k for k in changed
                     if signature(old[k], with_matching=False) == signature(new[k], with_matching=False)}
    removed = set(old) - set(new)
    added = set(new) - set(old)
    late = {k for k in added if k[0] <= m['period_end']}
    forward = added - late
    blockers = []
    if any(code=='imports.batch' and not r.get('deleted') and (receipt:=s.receipt(r)) and receipt.get('incremental_parent_id')==parent_id for code,r in rec.values()):
        blockers.append('PARENT_ALREADY_EXTENDED')
    if changed: blockers.append('CHANGED_GROUPS')
    if removed: blockers.append('REMOVED_GROUPS')
    if late: blockers.append('LATE_GROUPS')
    if new_summary['duplicate_import']: blockers.append('EXISTING_FILE')
    if not confirmed_groups: blockers.append('GROUP_IDENTITY_NOT_ATTESTED')
    if new_summary['missing_accounts'] or new_summary['invalid_accounts']:
        blockers.append('ACCOUNT_REFERENCES')
    distribution, _ = dist.plan(state, new_summary, balances, new_rows, with_diagnostic=internal)
    if internal:
        new_summary['review_at_import'] = distribution['reconciliation']['counts']
    # Only the existing overlap is expected at preview stage. All other
    # native distribution restrictions remain in force.
    for code in sorted(set(distribution['issue_counts']) - {'OVERLAPPING_JOURNAL'}):
        blockers.append('NATIVE_'+code)
    if distribution['missing_journals'] or distribution['provisional_classes']:
        blockers.append('JOURNAL_OR_CLASS_REFERENCES')
    owned = {x['entry_id'] for x in manifest.values()}
    overlapping = []
    for code, e in rec.values():
        if code != l.ENTRY or e.get('deleted') or e.get('company') != company or e.get('year') != batch['year'] or e['id'] in owned:
            continue
        dt = l.val(e, 'accounting_date')
        if not isinstance(dt, str) or m['period_start'] <= dt <= new_summary['period_end']:
            overlapping.append(e['id'])
    if overlapping: blockers.append('UNRECONCILED_EXISTING_ENTRIES')
    closed = []; period_by_group={}
    from calendar import monthrange
    for k in sorted(forward):
        day = s.iso(k[0]); periods = [p for code, p in rec.values() if code == l.PERIOD and l.active(p) and p.get('company') == company and p.get('year') == batch['year'] and l.val(p,'period_type') == 'month' and s.iso(l.val(p,'start_date')) <= day <= s.iso(l.val(p,'end_date'))]
        if len(periods) != 1 or any(l.truth(l.val(p,'closed')) for code,p in rec.values() if code == l.PERIOD and l.active(p) and p.get('company') == company and p.get('year') == batch['year'] and s.iso(l.val(p,'start_date')) <= day <= s.iso(l.val(p,'end_date'))):
            closed.append(k)
        else:
            p=periods[0];start=s.iso(l.val(p,'start_date'));end=s.iso(l.val(p,'end_date'))
            if start.day!=1 or end.year!=start.year or end.month!=start.month or end.day!=monthrange(start.year,start.month)[1]:
                closed.append(k)
            else:period_by_group[k]=p['id']
    if closed: blockers.append('PERIOD_UNAVAILABLE')
    if not forward: blockers.append('NO_NEW_GROUPS')
    def items(keys, source):
        return [dict(date=k[0], journal=k[1], piece=k[2], lines=len(source[k]),
                     debit=s.dec(sum(x['debit'] for x in source[k])),
                     credit=s.dec(sum(x['credit'] for x in source[k])),
                     group_sha256=digest(signature(source[k]))) for k in sorted(keys)]
    out = dict(engine=DELTA_ENGINE, workspace_revision=revision, company_id=company,
               parent_batch_id=parent_id, previous_sha256=m['sha256'],
               current_sha256=new_summary['sha256'], period_id=period_id,
               previous_end=m['period_end'], current_end=new_summary['period_end'],
               counts=dict(unchanged=len(same), changed=len(changed), removed=len(removed), late=len(late), new=len(forward)),
               unchanged=items(same,new), changed=items(changed,new), removed=items(removed,old), late=items(late,new), new=items(forward,new),
               new_debit=s.dec(sum(x['debit'] for k in forward for x in new[k])),
               new_credit=s.dec(sum(x['credit'] for k in forward for x in new[k])),
               overlapping_entry_ids=sorted(overlapping), blockers=blockers,
               additive_candidate=not blockers, group_identity_certified=False,
               can_commit=not blockers, production_authorized=False)
    for group in out['changed']:
        if group_key(group) in matching_only:
            group['matching_only'] = True
    out['digest'] = digest(out)
    if internal:
        return out, new_summary, balances, distribution, old, new, manifest, forward, period_by_group
    return out


@router.post('/workspaces/{wid}/sage-intake/incremental-preview', dependencies=[Depends(c.write_guard)])
def incremental_preview(wid:str, request:Request, response:Response, previous:UploadFile=File(...), current:UploadFile=File(...),
                        parent_batch_id:str=Form(...,max_length=128), period_id:str=Form(...,max_length=128),
                        revision:int=Form(...,ge=0), encoding:str=Form('cp850'), opening_code:str=Form('RAN'),
                        confirm_groups:bool=Form(False), user=Depends(c.require_user)):
    old = previous.file.read(s.MAX_BYTES+1); new = current.file.read(s.MAX_BYTES+1)
    if len(old)>s.MAX_BYTES or len(new)>s.MAX_BYTES: l.fail('Fichier trop volumineux.',413)
    with c.engine().begin() as conn:
        space,role=s.checked_workspace(conn,wid,request,user,for_import=True)
        if revision != space['revision']:l.fail('Revision modifiee.',409)
        out=compare_exports(json.loads(space['state']),revision,space['company_id'],parent_batch_id,old,new,period_id,encoding,opening_code,confirm_groups)
        response.headers['Cache-Control']='no-store'
        return out



def remap_inherited(old,new,manifest):
    """Match exact economic tuples including multiplicity; never by amount alone."""
    def key(r):
        return tuple(r[k] for k in ('account_code','label','matching_code','debit','credit'))
    out=[]
    for group,item in sorted(manifest.items()):
        prior={r['source_line']:r for r in old[group]}
        queues=defaultdict(deque)
        for r in new[group]:queues[key(r)].append(r['source_line'])
        positions=[]
        for n in item['source_lines']:
            q=queues[key(prior[n])]
            if not q:l.fail('Correspondance des lignes héritées impossible.',409)
            positions.append(q.popleft())
        if any(queues.values()):l.fail('Correspondance des lignes héritées incomplète.',409)
        out.append({**item,'source_lines':positions})
    return out


@router.post('/workspaces/{wid}/sage-intake/incremental-commit', dependencies=[Depends(c.write_guard)])
def incremental_commit(wid:str, request:Request, response:Response,
                       previous:UploadFile=File(...), current:UploadFile=File(...),
                       parent_batch_id:str=Form(...,max_length=128), period_id:str=Form(...,max_length=128),
                       revision:int=Form(...,ge=0), preview_digest:str=Form(...,min_length=64,max_length=64),
                       encoding:str=Form('cp850'), opening_code:str=Form('RAN'),
                       confirm_groups:bool=Form(False), confirm_coverage:bool=Form(False),
                       confirm_opening:bool=Form(False), user=Depends(c.require_user)):
    if not (confirm_groups and confirm_coverage and confirm_opening):
        l.fail('Confirmer les groupes, la couverture et les reports à nouveau.')
    old_raw=previous.file.read(s.MAX_BYTES+1);new_raw=current.file.read(s.MAX_BYTES+1)
    if len(old_raw)>s.MAX_BYTES or len(new_raw)>s.MAX_BYTES:l.fail('Fichier trop volumineux.',413)
    with c.engine().begin() as conn:
        space,role=s.checked_workspace(conn,wid,request,user,for_import=True)
        if revision!=space['revision']:l.fail('Révision modifiée : refaire la comparaison.',409)
        state=json.loads(space['state'])
        report,summary,balances,distribution,old,new,manifest,forward,periods=compare_exports(
            state,revision,space['company_id'],parent_batch_id,old_raw,new_raw,
            period_id,encoding,opening_code,confirm_groups,internal=True)
        if report['digest']!=preview_digest:l.fail('Comparaison modifiée : refaire la prévisualisation.',409)
        if not report['can_commit']:l.fail('Import incrémental bloqué : '+', '.join(report['blockers']),409)
        inherited=remap_inherited(old,new,manifest)
        sid,bid=s.make_rows(state,summary,balances,False,True)
        entries=dist.materialize(state,summary,distribution,{k:new[k] for k in forward},bid,period_by_group=periods)
        batch=c.record_map(state)[bid][1];m=s.receipt(batch)
        m.update(incremental_parent_id=parent_batch_id,inherited_manifest=inherited,journal_manifest=entries)
        batch['values']['mapping']=c.dumps(m)
        result=c.commit_workspace(conn,space,role,user,state,server_sage_batch_id=bid,
            ledger_operation=(frozenset(x['entry_id'] for x in entries),'sage_import'))
        response.headers['Cache-Control']='no-store'
        return dict(batch_id=bid,snapshot_id=sid,revision=result['revision'],parent_batch_id=parent_batch_id,
            inherited_entries=len(inherited),journal_entries=len(entries),journal_lines=sum(len(x['line_ids']) for x in entries),
            status='draft',official_posting=False,production_authorized=False)


class Split(l.StrictModel):
    project_id:str=Field(min_length=1,max_length=128)
    cost_center_id:str=Field(min_length=1,max_length=128)
    debit:str=Field(max_length=32)
    credit:str=Field(max_length=32)
    justification:str=Field(min_length=1,max_length=250)


class Assignment(l.StrictModel):
    line_id:str=Field(min_length=1,max_length=128)
    splits:list[Split]=Field(min_length=1,max_length=100)


class Allocation(budget.Request):
    assignments:list[Assignment]=Field(min_length=1,max_length=500)


def exact(value):
    if not re.fullmatch(r'[0-9]{1,12}(?:\.[0-9]{1,2})?',value):l.fail('Montant explicite au centime requis.')
    return l.amount(value)


def allocation_report(state, cid, body):
    if body.budget_scope!='approved':l.fail('Budget approuve requis pour cette simulation.')
    rec=c.record_map(state); s.verify_journal_receipts(rec)
    baseline=budget.report(state,cid,body)
    es,ls=l.group(rec)
    # Work on separate derived aggregates, never on a journal record.
    def grain(row):return (row['account_id'],row['project_id'] or '',row['cost_center_id'] or '')
    by={grain(r):r for r in baseline['rows']}
    actual={k:dict(debit=Decimal(r['actual_debit']),credit=Decimal(r['actual_credit']),ids=set(r['actual_line_ids'])) for k,r in by.items() if r['actual'] is not None}
    before=sum((v['debit'] for v in actual.values()),Decimal(0)),sum((v['credit'] for v in actual.values()),Decimal(0))
    proposals=[];seen=set();targets=defaultdict(list)
    for assignment in body.assignments:
        lid=assignment.line_id
        if lid in seen:l.fail('Ligne source affectee plusieurs fois.')
        seen.add(lid)
        source=l.row(l.LINE,rec,lid,cid);v=source['values'];eid=v.get('entry_id');e=es.get(eid)
        if not e or e['status']!='approved' or not e.get('sage_source') or e.get('ledger_reversal_of'):
            l.fail('Seule une ligne Sage comptabilisee, non contrepassee, est admissible.')
        if any(z.get('ledger_reversal_of')==eid for z in es.values()):l.fail('Ecriture source contrepassee : traitement a revoir.')
        l.validate_entry(rec,e,ls[eid]);k,code=budget.key(rec,source,cid)
        if code[0] not in '67' or k not in actual or lid not in actual[k]['ids']:
            l.fail('Ligne hors du realise controle de la periode.')
        if k[1] and k[2]:l.fail('Ligne deja affectee : correction hors de cette simulation.')
        sd,sc=l.amount(v['debit']),l.amount(v['credit']);pairs=set();parts=[]
        for split in assignment.splits:
            if not l.text(split.justification):l.fail('Justificatif obligatoire.')
            axes=l.line_axes(rec,split.model_dump(),cid,new_assignment=True)
            if (k[1] and axes['project_id']!=k[1]) or (k[2] and axes['cost_center_id']!=k[2]):l.fail('Un axe d origine ne peut pas etre remplace.')
            target=(k[0],axes['project_id'],axes['cost_center_id'])
            if target in pairs:l.fail('Doublon d axe dans la ventilation.')
            pairs.add(target);de,cr=exact(split.debit),exact(split.credit)
            if (de>0)==(cr>0) or (sd>0)!=(de>0):l.fail('Sens debit/credit source a conserver.')
            parts.append((target,de,cr,split.justification))
        if sum(x[1] for x in parts)!=sd or sum(x[2] for x in parts)!=sc:l.fail('Ventilation non exhaustive ou excedentaire.')
        actual[k]['debit']-=sd;actual[k]['credit']-=sc;actual[k]['ids'].remove(lid)
        if not actual[k]['ids']:
            if actual[k]['debit'] or actual[k]['credit']:l.fail('Conservation interne divergente.')
            del actual[k]
        for target,de,cr,just in parts:
            bucket=actual.setdefault(target,dict(debit=Decimal(0),credit=Decimal(0),ids=set()))
            bucket['debit']+=de;bucket['credit']+=cr;bucket['ids'].add(lid)
            targets[target].append(lid)
            proposals.append(dict(source_line_id=lid,entry_id=eid,source_batch_id=e['sage_source']['batch_id'],account_id=k[0],project_id=target[1],cost_center_id=target[2],debit=str(de),credit=str(cr),justification=just,source_sha256=digest(source)))
    after=sum((v['debit'] for v in actual.values()),Decimal(0)),sum((v['credit'] for v in actual.values()),Decimal(0))
    if before!=after:l.fail('Ventilation non conservative.')
    def fmt(x):return None if x is None else format(x,'.2f')
    rows=[]
    for k in sorted(set(by)|set(actual)):
        old=by.get(k);a=actual.get(k);b=Decimal(old['budget']) if old and old['budget'] is not None else None
        if a is None and b is None:continue
        av=a['debit']-a['credit'] if a else None
        delta=av-b if av is not None and b is not None else None
        rows.append(dict(account_id=k[0],project_id=k[1],cost_center_id=k[2],budget=fmt(b),original_actual=fmt(Decimal(old['actual'])) if old and old['actual'] is not None else None,proposed_actual=fmt(av),proposed_delta=fmt(delta),source_line_ids=sorted(a['ids']) if a else [],allocated_source_line_ids=sorted(targets[k])))
    out=dict(engine=ALLOC_ENGINE,company_id=cid,workspace_revision=body.revision,scenario_id=body.scenario_id,period_id=body.period_id,plan_type=body.plan_type,source_report_sha256=digest(baseline),assigned_source_lines=len(seen),splits=proposals,rows=rows,before_debit=fmt(before[0]),before_credit=fmt(before[1]),after_debit=fmt(after[0]),after_credit=fmt(after[1]),amounts_conserved=True,official_actual_modified=False,persisted=False,production_authorized=False)
    out['digest']=digest(out);return out


@router.post('/workspaces/{wid}/analytic-budget/allocation-preview',dependencies=[Depends(c.write_guard)])
def preview_allocation(wid:str,body:Allocation,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role=c.indexed_read(conn,wid,user)
        if role not in ('editor','reviewer'):l.fail('Lecture seule.',403)
        policy=get_policy(conn,wid,user['id'])
        # Preview requires explicit import authority if a restrictive policy
        # is configured; it never grants an allocation write permission.
        if policy is not None and 'imports' not in policy['special']:l.fail('Affectation hors habilitation.',403)
        if sp['revision']!=body.revision:l.fail('Revision modifiee.',409)
        response.headers['Cache-Control']='no-store'
        return allocation_report(json.loads(sp['state']),sp['company_id'],body)
