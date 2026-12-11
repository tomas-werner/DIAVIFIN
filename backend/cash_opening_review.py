"""Read-only opening liquidity diagnostic on the canonical pilot.

Controlled CGNC bank/cash accounts (5141, 5541, 5161) only. No assumption
of complete imported books, physical cash, statement continuity or
bank-side / book-side reconciliation certification.
"""
from collections import Counter, defaultdict
from decimal import Decimal
from fastapi import HTTPException
from . import accounting_ledger as l, bank_controls as bank, statement_builder as sb, planning_controls as pc

BANK='treasury.bank_account'
CASH='treasury.cash_account'
STATEMENT='treasury.bank_statement'
TRANSACTION='treasury.bank_transaction'
RECON='treasury.reconciliation'
ZERO=Decimal(0)
PREFIXES=('5141','5541','5161')


def kind(account):
    code=l.val(account,'code')
    if not isinstance(code,str):return None
    if code.startswith(('5141','5541')):return 'bank'
    if code.startswith('5161'):return 'cash'
    return None


def review(records,cid,year_id,cutoff):
    cutoff=pc.when(cutoff)
    def rows(form):
        return [r for code,r in records.values() if code==form and l.active(r) and r.get('company')==cid]
    accounts={r['id']:r for r in rows(l.ACCOUNT) if kind(r)}
    entries,grouped=l.group(records)
    books=defaultdict(list);by_line={};global_issues=Counter();opening_entries=0
    for e in sorted(entries.values(),key=lambda x:x['id']):
        if e.get('company')!=cid or e.get('year')!=year_id:continue
        dt=l.iso(l.val(e,'accounting_date'))
        if dt is None:l.fail('Date comptable invalide.')
        if dt>cutoff:continue
        relevant=[r for r in grouped[e['id']] if l.val(r,'account_id') in accounts]
        if e['status']!='approved':
            if relevant:global_issues['unapproved_liquidity_entries']+=1
            continue
        _,opening,_=l.validate_entry(records,e,grouped[e['id']])
        opening_entries+=int(opening)
        for r in relevant:
            aid=l.val(r,'account_id')
            net=l.amount(l.val(r,'debit'))-l.amount(l.val(r,'credit'))
            item=dict(line_id=r['id'],account_id=aid,net=net,opening=opening,
                      foreign=l.val(r,'foreign_currency_code') not in (None,'','MAD'))
            books[aid].append(item);by_line[r['id']]=item
            if len(by_line)>10000:l.fail('Trop de lignes de tresorerie pour ce diagnostic.',413)
    for r in rows(l.ENTRY):
        if r.get('year')==year_id and not l.managed(r):
            dt=l.iso(l.val(r,'accounting_date'))
            if dt is None or dt<=cutoff:global_issues['legacy_entries']+=1
    if not opening_entries:global_issues['opening_entries_not_observed']+=1
    registry=[]
    for form,typ in ((BANK,'bank'),(CASH,'cash')):
        for r in rows(form):
            if form==BANK and l.val(r,'active') in (False,'false','0',0):continue
            registry.append((typ,r))
    if len(registry)>500:l.fail('Trop de comptes de tresorerie.',413)
    links=Counter(l.val(r,'account_id') for _,r in registry if isinstance(l.val(r,'account_id'),str))
    statements=defaultdict(list)
    for r in rows(STATEMENT):
        if r.get('year')==year_id and r['status']=='approved' and l.val(r,'end_date')==cutoff.isoformat():
            aid=l.val(r,'bank_account_id')
            if isinstance(aid,str):statements[aid].append(r)
    transactions=defaultdict(list)
    for r in rows(TRANSACTION):
        sid=l.val(r,'statement_id')
        if isinstance(sid,str):transactions[sid].append(r)
    allocations=defaultdict(list)
    for r in rows(RECON):
        tid=l.val(r,'bank_transaction_id')
        if r.get('year')==year_id and r['status']=='approved' and isinstance(tid,str):
            allocations[tid].append(r)

    def book_values(aid):
        items=books.get(aid,[])
        value=sum((x['net'] for x in items),ZERO) if items else None
        return dict(book_balance=sb.fmt(value),book_line_count=len(items),
                    opening_line_count=sum(x['opening'] for x in items),
                    book_line_ids=[x['line_id'] for x in items])

    def statement_values(reg,aid,issues):
        matches=statements[reg['id']]
        if len(matches)!=1:
            issues.append('statement_missing_at_cutoff' if not matches else 'multiple_statements_at_cutoff')
            return {}
        st=matches[0];value=l.val(st,'closing_balance')
        try:
            start=bank.day(l.val(st,'start_date'))
            fy=l.row(l.FY,records,year_id,cid)
            if not pc.when(l.val(fy,'start_date'))<=start<=cutoff:bank.fail('Periode du releve invalide.')
            opening=bank.amt(l.val(st,'opening_balance'));closing=bank.amt(value)
            tx=transactions[st['id']]
            if len(tx)>10000:l.fail('Trop de mouvements pour ce diagnostic.',413)
            ordered=sorted(tx,key=lambda r:int(l.val(r,'line_number')))
            ids=[int(l.val(r,'line_number')) for r in ordered]
            if any(n<1 for n in ids) or len(set(ids))!=len(ids):bank.fail('Numerotation ambigue.')
            balance=opening;last=start;unmatched=ZERO;matched=ZERO;gross=ZERO;book_alloc=defaultdict(lambda:ZERO)
            for tr in ordered:
                dt=bank.day(l.val(tr,'operation_date'))
                if tr.get('year')!=year_id or not last<=dt<=cutoff:bank.fail('Date du mouvement invalide.')
                last=dt;movement=bank.movement(tr['values'],True);balance+=movement;gross+=abs(movement)
                rb=l.val(tr,'reported_balance')
                if rb not in (None,'') and bank.amt(rb)!=balance:bank.fail('Solde intermediaire incoherent.')
                allocated=ZERO
                for a in allocations[tr['id']]:
                    when=bank.day(l.val(a,'matched_on'))
                    if when>cutoff:continue
                    item=by_line.get(l.val(a,'journal_line_id'))
                    n=bank.amt(l.val(a,'matched_amount_base'))
                    if not item or item['opening'] or item['foreign'] or item['account_id']!=aid or item['net']*movement<=ZERO or n<=ZERO:
                        bank.fail('Rapprochement approuve incompatible.')
                    allocated+=n;book_alloc[item['line_id']]+=n
                    if book_alloc[item['line_id']]>abs(item['net']):bank.fail('Surallocation comptable.')
                if allocated>abs(movement):bank.fail('Surallocation bancaire.')
                matched+=allocated;unmatched+=abs(movement)-allocated
            if balance!=closing or gross!=matched+unmatched:bank.fail('Solde final incoherent.')
        except HTTPException as e:
            if e.status_code==413:raise
            issues.append('statement_or_matching_inconsistent');return dict(statement_id=st['id'])
        except (ValueError,TypeError,KeyError):
            issues.append('statement_or_matching_inconsistent');return dict(statement_id=st['id'])
        if unmatched>ZERO:issues.append('statement_transactions_not_fully_linked')
        return dict(statement_id=st['id'],statement_start=start.isoformat(),statement_closing=sb.fmt(closing),
                    statement_line_count=len(ordered),statement_gross_movement=sb.fmt(gross),
                    approved_matched_amount=sb.fmt(matched),bank_unmatched_absolute=sb.fmt(unmatched))

    result_rows=[];mapped=set()
    for typ,reg in sorted(registry,key=lambda x:(x[0],x[1]['id'])):
        issues=[];aid=l.val(reg,'account_id');acct=accounts.get(aid) if isinstance(aid,str) else None
        if not acct or kind(acct)!=typ:issues.append('missing_or_incompatible_account')
        if l.val(reg,'currency_code')!='MAD':issues.append('currency_not_mad')
        if isinstance(aid,str) and links[aid]>1:issues.append('duplicate_account_link')
        if acct and kind(acct)==typ:mapped.add(aid)
        row=dict(register_id=reg['id'],kind=typ,register_code=l.val(reg,'code'),account_id=aid if isinstance(aid,str) else None,
                 account_code=l.val(acct,'code') if acct else None)
        valid=not issues
        if valid:
            row.update(book_values(aid))
            if row['book_balance'] is None:issues.append('no_controlled_book_movement')
            if any(x['foreign'] for x in books.get(aid,[])):issues.append('foreign_currency_book_movement')
            if typ=='bank':
                row.update(statement_values(reg,aid,issues))
                if row.get('book_balance') is not None and row.get('statement_closing') is not None:
                    delta=Decimal(row['book_balance'])-Decimal(row['statement_closing'])
                    row['book_minus_statement']=sb.fmt(delta)
                    if delta:issues.append('book_statement_difference')
        row['physical_cash_verified']=False
        row['issues']=issues;result_rows.append(row)
    for aid,items in sorted(books.items()):
        if aid in mapped:continue
        acct=accounts[aid]
        result_rows.append(dict(register_id=None,register_code=None,kind=kind(acct),account_id=aid,
            account_code=l.val(acct,'code'),**book_values(aid),physical_cash_verified=False,
            issues=['unmapped_liquidity_account']))
    if not registry:global_issues['no_cash_or_bank_register']+=1
    if not books:global_issues['no_controlled_liquidity_movement']+=1
    partial=sum((x['net'] for x in by_line.values()),ZERO) if by_line else None
    eligible=partial is not None and abs(partial)<=Decimal('900719925474.0991') and not global_issues and all(not r['issues'] for r in result_rows)
    result=dict(engine='diavifin.cash-opening-review.v1',company_id=cid,year_id=year_id,cutoff=cutoff.isoformat(),currency='MAD',
        rows=result_rows,issues=dict(global_issues),controlled_book_total=sb.fmt(partial),
        opening_entry_count=opening_entries,controlled_line_count=len(by_line),book_assumption_available=eligible,
        book_coverage_certified=False,bank_reconciliation_certified=False,physical_cash_verified=False,production_authorized=False,
        note='Comparatif documentaire sur comptes 5141/5541/5161. Comptabilite nette debit moins credit, relevés au cutoff uniquement. Montants rapproches approuves cote releve, sans certification de continuite, rapprochement integral cote comptable ni caisse physique. Reprise eventuelle uniquement comme hypothese explicite.')
    result['digest']=sb.digest(result)
    return result
