"""V0.7 validation at workspace commit. No accounting posting or currency conversion."""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from datetime import date

BANK_CODES={'treasury.bank_account','treasury.bank_statement','treasury.bank_transaction','treasury.reconciliation','accounting.journal_line','accounting.journal_entry','accounting.account','core.company','core.fiscal_year','core.period'}

class BankValidationError(ValueError):
    """Invalid banking record or reconciliation."""

def fail(msg): raise BankValidationError(msg)
def key(v):
    if v is None or isinstance(v,str):return v
    fail('Identifiant bancaire invalide.')
def amt(v,blank=None):
    if v is None or v=='':
        if blank is None:fail('Montant bancaire obligatoire.')
        return blank
    try:
        if isinstance(v,bool):raise ValueError()
        a=Decimal(str(v))
        if not a.is_finite() or a.as_tuple().exponent < -4 or abs(a)>Decimal('900719925474.0991'):raise ValueError()
        return a
    except (InvalidOperation,ValueError,TypeError):fail('Montant bancaire invalide ou hors précision.')

def day(v):
    try:
        if not isinstance(v,str) or len(v)!=10:raise ValueError()
        d=date.fromisoformat(v)
        if d.isoformat()!=v:raise ValueError()
        return d
    except (ValueError,TypeError):fail('Date bancaire invalide.')

def ref(records,rid,code,row,same_year=True):
    p=records.get(rid) if isinstance(rid,str) else None
    if not p or p[0]!=code or p[1].get('deleted') or p[1].get('company')!=row.get('company') or (same_year and p[1].get('year')!=row.get('year')):fail('Référence bancaire absente ou hors contexte : '+code)
    return p[1]

def movement(v,bank):
    d=amt(v.get('debit'),Decimal(0));c=amt(v.get('credit'),Decimal(0))
    if d<0 or c<0 or ((d>0)==(c>0)):fail('Un seul débit ou crédit positif est requis.')
    return c-d if bank else d-c

def year_open(records,r):
    y=ref(records,r.get('year'),'core.fiscal_year',r,False)
    if y['values'].get('closed') in (True,'true','1'):fail('Exercice clôturé.')
    return y

def validate_bank_controls(previous,records):
    changed={rid for rid in set(previous)|set(records) if previous.get(rid)!=records.get(rid) and ((records.get(rid) or previous[rid])[0] in BANK_CODES)}
    if not changed:return
    # Check newly changed banking values; changes to linked rows are validated below.
    for rid in changed:
        if rid not in records:continue
        code,r=records[rid];v=r['values'];old=previous.get(rid)
        if code not in ('treasury.bank_statement','treasury.bank_transaction','treasury.reconciliation'):continue
        # Approval of a complete statement is checked even if values did not change.
        if code!='treasury.bank_statement' and old and old[1]['values']==v and old[1].get('deleted')==r.get('deleted'):continue
        if r.get('deleted'):continue
        y=year_open(records,r);yv=y['values']
        if code=='treasury.bank_statement':
            ref(records,v.get('bank_account_id'),'treasury.bank_account',r,False)
            start,end=day(v.get('start_date')),day(v.get('end_date'))
            if end<start or start<day(yv.get('start_date')) or end>day(yv.get('end_date')):fail('Dates du relevé hors exercice.')
            amt(v.get('opening_balance'));amt(v.get('closing_balance'))
            if v.get('period_id'):
                p=ref(records,v['period_id'],'core.period',r)
                if p['values'].get('closed') in (True,'true','1'):fail('Période bancaire clôturée.')
                if start<day(p['values'].get('start_date')) or end>day(p['values'].get('end_date')):fail('Relevé hors période sélectionnée.')
        elif code=='treasury.bank_transaction':
            parent=ref(records,v.get('statement_id'),'treasury.bank_statement',r);pv=parent['values']
            prev=previous.get(parent['id'])
            if pv.get('period_id'):
                p=ref(records,pv['period_id'],'core.period',r)
                if p['values'].get('closed') in (True,'true','1'):fail('Période bancaire clôturée.')
            if parent['status']!='draft' or prev and prev[1]['status']!='draft':fail('Relevé parent verrouillé.')
            if old:
                prior=previous.get(key(old[1]['values'].get('statement_id')))
                if prior and prior[1]['status']!='draft':fail('Relevé d’origine verrouillé.')
            d=day(v.get('operation_date'))
            if not day(pv.get('start_date'))<=d<=day(pv.get('end_date')):fail('Opération hors relevé.')
            if v.get('value_date'):day(v['value_date'])
            if not isinstance(v.get('original_label'),str) or not v['original_label'].strip():fail('Libellé bancaire obligatoire.')
            try:
                if int(str(v.get('line_number')))<=0 or str(int(str(v.get('line_number'))))!=str(v.get('line_number')):raise ValueError()
            except (ValueError,TypeError):fail('Numéro de ligne bancaire invalide.')
            movement(v,True)
            if v.get('reported_balance') not in (None,''):amt(v['reported_balance'])
    # Block archive of linked/non-draft parent, and edits of a locked statement's children.
    for rid in changed:
        old=previous.get(rid);new=records.get(rid)
        if not old or old[0]!='treasury.bank_transaction':continue
        oldparent=previous.get(key(old[1]['values'].get('statement_id')))
        if oldparent and oldparent[1]['status']!='draft' and (not new or new[1].get('deleted')!=old[1].get('deleted') or new[1]['values']!=old[1]['values']):fail('Relevé d’origine verrouillé.')
    # Evaluate all affected statements, including when an account/period was archived.
    by_statement=defaultdict(list)
    for rid,(code,r) in records.items():
        if code=='treasury.bank_transaction' and not r.get('deleted'):by_statement[key(r['values'].get('statement_id'))].append(r)
    for sid,lines in by_statement.items():
        parent=records.get(sid);prev=previous.get(sid)
        relevant=sid in changed or any(r['id'] in changed for r in lines)
        if parent and parent[0]=='treasury.bank_statement':
            relevant=relevant or key(parent[1]['values'].get('bank_account_id')) in changed or key(parent[1]['values'].get('period_id')) in changed
        if not relevant:continue
        s=ref(records,sid,'treasury.bank_statement',lines[0]);sv=s['values']
        ref(records,sv.get('bank_account_id'),'treasury.bank_account',s,False)
        if sv.get('period_id'):ref(records,sv['period_id'],'core.period',s)
        for r in lines:
            if r.get('company')!=s.get('company') or r.get('year')!=s.get('year'):fail('Opération hors contexte du relevé.')
            if not day(sv.get('start_date'))<=day(r['values'].get('operation_date'))<=day(sv.get('end_date')):fail('Opération hors dates du relevé.')
        if s['status']!='draft':
            bal=amt(sv.get('opening_balance'));last=None
            for r in sorted(lines,key=lambda r:int(r['values']['line_number'])):
                v=r['values'];d=day(v['operation_date'])
                if last and d<last:fail('Ordre chronologique du relevé invalide.')
                last=d;bal+=movement(v,True)
                if v.get('reported_balance') not in (None,'') and bal!=amt(v['reported_balance']):fail('Solde intermédiaire différent.')
            if bal!=amt(sv.get('closing_balance')):fail('Solde final du relevé incohérent.')
    # Also check an empty statement when submitted; allow zero-movement statement with equal balances.
    for rid in changed:
        pair=records.get(rid)
        if pair and pair[0]=='treasury.bank_statement' and not pair[1].get('deleted') and pair[1]['status']!='draft' and rid not in by_statement:
            v=pair[1]['values']
            if amt(v.get('opening_balance'))!=amt(v.get('closing_balance')):fail('Relevé sans mouvements avec solde final différent.')
    # Reconciliation allocations: validate all allocations touching affected transactions/books/accounts.
    allocations=[r for code,r in records.values() if code=='treasury.reconciliation' and not r.get('deleted')]
    by_bank=defaultdict(list);by_book=defaultdict(list)
    for r in allocations:
        v=r['values'];by_bank[key(v.get('bank_transaction_id'))].append(r);by_book[key(v.get('journal_line_id'))].append(r)
    affected_banks=set();affected_books=set()
    for r in allocations:
        v=r['values'];bid=key(v.get('bank_transaction_id'));jid=key(v.get('journal_line_id'));bp=records.get(bid);jp=records.get(jid)
        sid=key(bp[1]['values'].get('statement_id')) if bp else None;sp=records.get(sid);aid=key(sp[1]['values'].get('bank_account_id')) if sp else None
        ap=records.get(aid);account_id=key(ap[1]['values'].get('account_id')) if ap else None
        entry_id=key(jp[1]['values'].get('entry_id')) if jp else None
        if changed.intersection({r['id'],bid,jid,sid,aid,account_id,entry_id,r.get('company')}):affected_banks.add(bid);affected_books.add(jid)
    for rid in changed:
        if rid in previous and previous[rid][0]=='treasury.reconciliation':
            v=previous[rid][1]['values'];affected_banks.add(key(v.get('bank_transaction_id')));affected_books.add(key(v.get('journal_line_id')))
    def check(r):
        v=r['values'];b=ref(records,v.get('bank_transaction_id'),'treasury.bank_transaction',r);j=ref(records,v.get('journal_line_id'),'accounting.journal_line',r)
        s=ref(records,b['values'].get('statement_id'),'treasury.bank_statement',r);a=ref(records,s['values'].get('bank_account_id'),'treasury.bank_account',r,False)
        ref(records,j['values'].get('entry_id'),'accounting.journal_entry',r)
        ref(records,a['values'].get('account_id'),'accounting.account',r,False)
        co=records.get(r.get('company'));currency=co[1]['values'].get('currency_code') if co and co[0]=='core.company' else None
        if not currency or a['values'].get('currency_code')!=currency or j['values'].get('foreign_currency_code') not in (None,'',currency):fail('Rapprochement multidevise non pris en charge.')
        if j['values'].get('account_id')!=a['values'].get('account_id'):fail('Compte comptable différent du compte bancaire associé.')
        bval=movement(b['values'],True);jval=movement(j['values'],False)
        if bval*jval<=0:fail('Sens des mouvements banque et comptabilité incompatibles.')
        n=amt(v.get('matched_amount_base'))
        if n<=0:fail('Montant de rapprochement strictement positif requis.')
        day(v.get('matched_on'))
        return abs(bval),abs(jval),n
    for bid in affected_banks:
        li=by_bank.get(bid,[])
        if li:
            vals=[check(r) for r in li]
            if sum(v[2] for v in vals)>vals[0][0]:fail('Surallocation du mouvement bancaire.')
    for jid in affected_books:
        li=by_book.get(jid,[])
        if li:
            vals=[check(r) for r in li]
            if sum(v[2] for v in vals)>vals[0][1]:fail('Surallocation de l’écriture comptable.')
    for r in allocations:
        if r['id'] in changed:
            old=previous.get(r['id'])
            if not old or old[1]['values']!=r['values'] or old[1].get('deleted')!=r.get('deleted'):year_open(records,r)
