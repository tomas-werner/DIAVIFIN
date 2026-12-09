"""RC02.7: current-scope auxiliary reconciliation and advance preview only.
Isolated SQLite recipe, no posting or production certification. Reuse existing
commercial sources, approved journal lifecycle, and allocation provenance.
"""
from decimal import Decimal
from sqlalchemy import text
from . import normalized_commercial_proposals as p, normalized_commercial_drafts as d, normalized_commercial_workflow as w, normalized_commercial_allocations as a


def _rows(c, sql, params):
    rows=c.execute(text(sql+' LIMIT '+str(a.MAX_ROWS+1)),params).mappings().all()
    if len(rows)>a.MAX_ROWS:p.fail('Perimetre trop volumineux')
    return [dict(r) for r in rows]


def _account(c,co,i,prefix):
    r=a._valid(a._one(c,'accounting.account',co,i))
    if not p.flag(r['active']) or not p.string(r['code'],80).startswith(prefix):p.fail('Compte auxiliaire incompatible')
    return r


def _approved(c,co,link):
    """Verify complete existing recipe provenance; closed periods are excluded.
    This deliberately is not a historical/closed-year ledger certification.
    """
    eid=p.ident(link['entry_id']);sha=link['preview_sha256']
    l,h,ls,events,ids=w._load(c,co,eid,sha)
    if dict(l)!=link or len(events)!=2:p.fail('Approbation absente')
    author=p.ident(l['author_id']);sub,app=events;actor=p.ident(app['actor_id']);number=sub['entry_number']
    if actor==author or not isinstance(number,str) or not w.NUMBER.fullmatch(number) or number.endswith('-000000000000'):p.fail('Circuit divergent')
    for ev,version,action,user in ((sub,2,'submit',author),(app,3,'approve',actor)):
        p.string(ev['reason'],500)
        if ev!=w._event(co,eid,version,action,user,ev['reason'],number,sha,ids):p.fail('Evenement divergent')
    expected_h,expected_ls=w._updated(h,ls,3,actor,number,'validated')
    d._readback(c,co,eid,expected_h,expected_ls)
    import json
    return json.loads(l['payload'])


def reconcile(conn,authorized_company_id,authenticated_login,party_id,direction):
    return _reconcile(conn,authorized_company_id,authenticated_login,party_id,direction)


def _reconcile(conn,authorized_company_id,authenticated_login,party_id,direction,*,history=None):
    """Read-only evidence: signed balance is positive for normal amount due.
    Return preview lines ONLY when all scoped pieces and approved allocations
    match existing provenance and no unexplained auxiliary lines are visible.
    Any unlinked adjustment (including an earlier reclassification) blocks all
    proposals; do not infer applied amounts from aggregate balances.
    """
    d._guard(conn);co=p.ident(authorized_company_id);pid=p.ident(party_id)
    commercial=a.party_balance(conn,co,authenticated_login,pid,direction)
    inv,credits,pays,allocs,excluded,party=a._scope(conn,co,pid,direction)
    sale=direction=='sale';sign=1 if sale else -1;normal_prefix='3421' if sale else '4411';advance_prefix='4421' if sale else '3411'
    normal=_account(conn,co,party['account_id'],normal_prefix);aux=p.string(party['code'],120)
    if conn.execute(text('SELECT count(*) FROM operations.party WHERE company_id=:co AND code=:aux AND deleted_at IS NULL'),{'co':co,'aux':aux}).scalar_one()!=1:p.fail('Code auxiliaire ambigu')
    issues=[];sources=[];verified={};matched=set();plans=[]
    def issue(code,**kw):issues.append(dict(code=code,**kw))
    for r in excluded:issue('CURRENCY_EXCLUDED',source_kind=r['kind'],source_id=r['id'])
    for kind,group in [('invoice',inv),('invoice',credits),('payment',pays)]:
        for sid,x in group.items():
            column='invoice_id' if kind=='invoice' else 'payment_id'
            links=_rows(conn,f'SELECT * FROM {d.LINK} WHERE company_id=:co AND {column}=:sid ORDER BY id',{'co':co,'sid':sid})
            row=dict(source_kind=kind,source_id=sid,total=str(x['total']),state='unverified')
            sources.append(row)
            if len(links)!=1:
                issue('MISSING_OR_AMBIGUOUS_LINK',source_kind=kind,source_id=sid);continue
            l=links[0];row['entry_id']=l['entry_id']
            try:
                v=_approved(conn,co,l)
                if v['source_kind']!=kind or v['source_id']!=sid or p.money(v['total'])!=x['total']:p.fail('Source non concordante')
                ls=[z for z in v['lines'] if z['auxiliary_code']==aux]
                if len(ls)!=1:p.fail('Ligne auxiliaire non unique')
                z=ls[0];advance=kind=='payment' and v['configuration']['payment_purpose']=='advance'
                account=_account(conn,co,z['account_id'],advance_prefix if advance else normal_prefix)
                if (not advance and account['id']!=normal['id']) or z['account_code']!=account['code']:p.fail('Compte divergent')
                expected=x['total'] if kind=='invoice' and sid in inv else -x['total']
                if sign*(p.money(z['debit'])-p.money(z['credit']))!=expected:p.fail('Montant auxiliaire divergent')
                if l['entry_id'] in matched:p.fail('Ecriture partagee')
            except (ValueError,KeyError,TypeError) as e:
                issue('LINK_NOT_VERIFIED',source_kind=kind,source_id=sid,detail=str(e));continue
            matched.add(l['entry_id']);verified[kind,sid]=(l,v,account,advance);row.update(state='verified',account_code=account['code'],advance=advance)
    # Inspect all relevant posted auxiliary lines, not merely the linked entries.
    # LEFT joins retain missing accounts/headers for diagnostics. Rows with an
    # absent auxiliary on control accounts are conservatively flagged company-wide.
    params={'co':co,'aux':aux,'normal':normal_prefix+'%','advance':advance_prefix+'%'}
    ledger=_rows(conn,'''SELECT l.id,l.entry_id,l.account_id,l.auxiliary_code,l.debit,l.credit,l.validation_status AS line_status,l.deleted_at AS line_deleted,e.id AS header_id,e.posting_state,e.validation_status AS entry_status,e.deleted_at AS entry_deleted,ac.code AS account_code
        FROM accounting.journal_line l LEFT JOIN accounting.journal_entry e ON e.company_id=l.company_id AND e.id=l.entry_id
        LEFT JOIN accounting.account ac ON ac.company_id=l.company_id AND ac.id=l.account_id
        WHERE l.company_id=:co AND (l.auxiliary_code=:aux OR ((l.auxiliary_code IS NULL OR trim(l.auxiliary_code)='') AND (ac.code LIKE :normal OR ac.code LIKE :advance)))
        AND (e.posting_state='posted' OR e.validation_status='validated' OR l.validation_status='validated') ORDER BY l.id''',params)
    normal_net=p.ZERO;advance_net=p.ZERO
    for r in ledger:
        if r['line_deleted'] is not None or r['entry_deleted'] is not None or r['header_id'] is None or r['posting_state']!='posted' or r['entry_status']!='validated' or r['line_status']!='validated':
            issue('LEDGER_STATUS_CONFLICT',line_id=r['id']);continue
        if r['auxiliary_code']!=aux:
            issue('UNASSIGNED_CONTROL_ACCOUNT',line_id=r['id']);continue
        code=r['account_code'] or ''
        if not code.startswith((normal_prefix,advance_prefix)):
            issue('UNEXPECTED_AUXILIARY_ACCOUNT',line_id=r['id']);continue
        debit=p.money(r['debit']);credit=p.money(r['credit'])
        if (debit>p.ZERO)==(credit>p.ZERO):p.fail('Ligne auxiliaire non unilaterale')
        amount=sign*(debit-credit)
        if code.startswith(normal_prefix):normal_net+=amount
        else:advance_net+=amount
        if r['entry_id'] not in matched:issue('UNLINKED_POSTED_LINE',line_id=r['id'],entry_id=r['entry_id'])
    net=normal_net+advance_net;gap=net-Decimal(commercial['commercial_net'])
    # p.money accepts only nonnegative amounts, so signed totals use Decimal.
    if gap!=p.ZERO:issue('NET_DIFFERENCE',amount=str(gap))
    # Only approved RC02.6 requests with unchanged provenance can feed proposals.
    for (kind,aid),r in allocs.items():
        if r['validation_status']!='validated':continue
        pay=verified.get(('payment',r['payment_id'])) if kind=='payment' else verified.get(('invoice',r['credit_note_id']))
        invoice=verified.get(('invoice',r['invoice_id']))
        if not pay or not invoice:
            issue('ALLOCATION_SOURCE_NOT_VERIFIED',allocation_id=aid,kind=kind);continue
        try:
            recs=_rows(conn,f"SELECT * FROM {a.REQ} WHERE company_id=:co AND kind=:kind AND allocation_id=:id ORDER BY id",{'co':co,'id':aid,'kind':kind})
            if len(recs)!=1 or recs[0]['decision']!='approve':p.fail('Affectation sans preuve RC02.6')
            rec=recs[0];rq,_=a._readback(conn,co,rec)
            i,s,_=a._context(inv,credits,pays,kind,rq['invoice_id'],rq['source_id'],rq['invoice_due_id'],rq['allocated_on'])
            if a._provenance(co,party,rq,i,s)!=rec['source_sha256']:p.fail('Source affectation modifiee')
            a._period(conn,co,rq['allocated_on'])
            if kind!='payment' or not pay[3]:continue
            amount=a._positive(rq['amount']);adv=pay[2]
            debit,credit=(adv,normal) if sale else (normal,adv)
            lines=[dict(account_id=debit['id'],account_code=debit['code'],auxiliary_code=aux,debit=str(amount),credit='0.00'),dict(account_id=credit['id'],account_code=credit['code'],auxiliary_code=aux,debit='0.00',credit=str(amount))]
            plan=dict(allocation_id=aid,invoice_id=rq['invoice_id'],payment_id=rq['source_id'],invoice_entry_id=invoice[0]['entry_id'],payment_entry_id=pay[0]['entry_id'],accounting_date=rq['allocated_on'],amount=str(amount),lines=lines,allocation_sha256=rec['request_sha256'],payment_preview_sha256=pay[0]['preview_sha256'],invoice_preview_sha256=invoice[0]['preview_sha256'])
            plan['sha256']=p.digest(plan);plans.append(plan)
        except (ValueError,KeyError,TypeError) as e:issue('ALLOCATION_NOT_VERIFIED',allocation_id=aid,detail=str(e))
    historical=[]
    if history is not None:
        issues,plans,historical=history(conn,co,pid,direction,issues,plans)
    if issues:plans=[]
    moved=sum((p.money(z['amount']) for z in plans),p.ZERO)
    report=dict(schema='diavifin.v5.rc027.auxiliary-reconciliation.v1',company_id=co,party_id=pid,direction=direction,currency='MAD',auxiliary_code=aux,commercial_net=commercial['commercial_net'],ledger_normal=str(normal_net),ledger_advance=str(advance_net),ledger_net=str(net),difference=str(gap),sources=sources,issues=issues,proposals=plans,projected_normal=str(normal_net-moved),projected_advance=str(advance_net+moved),projected_net=str(net),scope='current open-period recipe sources only; no opening balance certification',state='review_required' if issues else 'matched_in_recipe',posting_authorized=False,production_authorized=False,postgresql_runtime_verified=False,bank_evidence_certified=False)
    if historical:report['verified_reclassifications']=historical
    report['sha256']=p.digest(report);return report
