"""RC02.6: commercial allocation rehearsal; no ledger writes or production API.
Use existing payment/credit allocation tables. Only memory SQLite with explicit
outer transaction, authenticated fixture scope. Amounts are exact MAD cents.
"""
from decimal import Decimal
import json
import re
from sqlalchemy import text
from . import normalized_commercial_proposals as p, normalized_commercial_drafts as d, normalized_commercial_workflow as w

REQ='cloud4.commercial_allocation_request'
TABLES={'payment':'operations.payment_allocation','credit':'operations.credit_allocation'}
ACTIVE=('draft','submitted','validated')
ZERO=p.ZERO
MAX_ROWS=20000
META='id,company_id,row_version,validation_status,deleted_at,source_document_id'
COLS={**p.COLS,'operations.invoice_due':META+',invoice_id,due_date,amount,sequence_no',
      'operations.payment_allocation':META+',invoice_id,payment_id,invoice_due_id,allocated_on,invoice_amount,payment_amount,created_by,updated_by,source_type',
      'operations.credit_allocation':META+',invoice_id,credit_note_id,allocated_on,amount,created_by,updated_by,source_type'}


def _rows(conn,table,where,params):
    rows=conn.execute(text(f'SELECT {COLS[table]} FROM {table} WHERE {where} ORDER BY id LIMIT {MAX_ROWS+1}'),params).mappings().all()
    if len(rows)>MAX_ROWS:p.fail('Perimetre de recette trop volumineux')
    return [dict(r) for r in rows]


def _one(conn,table,co,i):
    rows=_rows(conn,table,'id=:id'+('' if table=='core.company' else ' AND company_id=:co'),{'co':co,'id':p.ident(i)})
    if len(rows)!=1:p.fail('Reference absente ou hors societe: '+table)
    return rows[0]


def _valid(r):
    if r['validation_status']!='validated' or r['deleted_at'] is not None:p.fail('Source non validee')
    p.ident(r['row_version'])
    return r


def _mad(r):
    if r['currency_code']!='MAD' or p.dec(r['fx_rate_to_base'])!=1:p.fail('Recette MAD sans change uniquement')


def _positive(x):
    x=p.money(x)
    if x<=ZERO:p.fail('Montant strictement positif requis')
    return x


def _sum(items):
    return sum(items,ZERO)


def _period(conn,co,when):
    rows=conn.execute(text("SELECT id,fiscal_year_id,closed,start_date,end_date FROM core.period WHERE company_id=:co AND period_type='month' AND :day BETWEEN start_date AND end_date"),{'co':co,'day':when}).mappings().all()
    if len(rows)!=1 or p.flag(rows[0]['closed']):p.fail('Periode mensuelle unique ouverte requise')
    r=rows[0];y=_one(conn,'core.fiscal_year',co,r['fiscal_year_id'])
    if p.flag(y['closed']) or not p.day(y['start_date'])<=p.day(r['start_date'])<=p.day(when)<=p.day(r['end_date'])<=p.day(y['end_date']):p.fail('Exercice clos ou incoherent')


def _scope(conn,co,party_id,direction):
    if direction not in ('sale','purchase'):p.fail('Direction invalide')
    co=p.ident(co);party_id=p.ident(party_id)
    c=_one(conn,'core.company',co,co)
    if not p.flag(c['active']) or c['currency_code']!='MAD' or c['accounting_standard']!='CGNC':p.fail('Societe CGNC en MAD requise')
    party=_valid(_one(conn,'operations.party',co,party_id))
    if not p.flag(party['is_customer' if direction=='sale' else 'is_supplier']):p.fail('Role tiers incompatible')
    params={'co':co,'party':party_id,'direction':direction,'paydir':'incoming' if direction=='sale' else 'outgoing'}
    inv_raw=_rows(conn,'operations.invoice','company_id=:co AND party_id=:party AND direction=:direction',params)
    pay_raw=_rows(conn,'treasury.payment','company_id=:co AND party_id=:party AND direction=:paydir',params)
    # Scope includes all candidate parents, even if they were voided/soft-deleted:
    # a surviving allocation referencing an ineligible parent is an anomaly.
    invoices={};credits={};payments={};excluded=[]
    for r in inv_raw:
        if r['deleted_at'] is not None or r['validation_status']!='validated':continue
        if r['currency_code']!='MAD' or p.dec(r['fx_rate_to_base'])!=1:
            excluded.append({'kind':'invoice','id':r['id'],'reason':'currency'});continue
        _valid(r);iid=p.ident(r['id']);when=p.day(r['invoice_date'])
        if r['invoice_kind'] not in ('invoice','credit_note'):p.fail('Nature facture invalide')
        if r['invoice_kind']=='invoice' and r['original_invoice_id'] is not None:p.fail('Origine facture inattendue')
        lines=_rows(conn,'operations.invoice_line','company_id=:co AND invoice_id=:id AND deleted_at IS NULL',{'co':co,'id':iid})
        if not lines:p.fail('Facture sans lignes')
        seen=set();total=ZERO
        for l in lines:
            _valid(l);n=p.ident(l['line_number'])
            if n in seen:p.fail('Ligne facture dupliquee')
            seen.add(n);net=_positive(l['net_amount']);tax=p.money(l['tax_amount']);gross=_positive(l['gross_amount'])
            if net+tax!=gross:p.fail('Montant TTC incoherent')
            total+=gross
        total=_positive(total)
        dues=_rows(conn,'operations.invoice_due','company_id=:co AND invoice_id=:id AND deleted_at IS NULL',{'co':co,'id':iid})
        dm={};seq=set()
        for due in dues:
            if due['validation_status'] in ('rejected','void'):continue
            _valid(due);n=p.ident(due['sequence_no']);did=p.ident(due['id'])
            if n in seq or p.day(due['due_date'])<when:p.fail('Echeancier incoherent')
            seq.add(n);dm[did]={'row':due,'total':_positive(due['amount']),'confirmed':ZERO,'reserved':ZERO}
        if dm and (_sum(x['total'] for x in dm.values())!=total or r['invoice_kind']!='invoice'):p.fail('Echeancier non concordant ou avoir echeance')
        target=invoices if r['invoice_kind']=='invoice' else credits
        target[iid]={'row':r,'total':total,'confirmed':ZERO,'reserved':ZERO,'dues':dm,'evidence':p.digest([r,lines,dues])}
    for iid,x in credits.items():
        orig=x['row']['original_invoice_id']
        if orig not in invoices or p.day(x['row']['invoice_date'])<p.day(invoices[orig]['row']['invoice_date']):p.fail('Avoir sans origine valide')
    for r in pay_raw:
        if r['deleted_at'] is not None or r['validation_status']!='validated' or r['payment_state']!='cleared':continue
        if r['currency_code']!='MAD' or p.dec(r['fx_rate_to_base'])!=1:
            excluded.append({'kind':'payment','id':r['id'],'reason':'currency'});continue
        _valid(r);pid=p.ident(r['id']);when=p.day(r['cleared_on'])
        if when<p.day(r['payment_date']):p.fail('Date de valeur invalide')
        if r['method'] not in ('cash','cheque','transfer','card','other'):p.fail('Mode paiement invalide')
        cash=r['method']=='cash'
        if (r['cash_account_id'] is not None)!=cash or (r['bank_account_id'] is not None)==cash or (cash and r['bank_transaction_id'] is not None):p.fail('Compte de tresorerie incompatible')
        tr=_valid(_one(conn,'treasury.cash_account' if cash else 'treasury.bank_account',co,r['cash_account_id'] if cash else r['bank_account_id']))
        if tr['currency_code']!='MAD' or (not cash and not p.flag(tr['active'])):p.fail('Tresorerie non eligible')
        if r['method']=='cheque':p.string(r['cheque_number'],120)
        payments[pid]={'row':r,'total':_positive(r['amount']),'confirmed':ZERO,'reserved':ZERO,'evidence':p.digest([r,tr])}
    # Query both endpoints so malformed cross-party allocations cannot disappear.
    allocs={}
    for kind,table in TABLES.items():
        srccol='payment_id' if kind=='payment' else 'credit_note_id'
        src_query=('SELECT id FROM treasury.payment WHERE company_id=:co AND party_id=:party AND direction=:paydir' if kind=='payment' else 'SELECT id FROM operations.invoice WHERE company_id=:co AND party_id=:party AND direction=:direction')
        where=f'company_id=:co AND deleted_at IS NULL AND (invoice_id IN (SELECT id FROM operations.invoice WHERE company_id=:co AND party_id=:party AND direction=:direction) OR {srccol} IN ({src_query}))'
        for a in _rows(conn,table,where,params):
            if a['validation_status'] in ('rejected','void'):continue
            if a['validation_status'] not in ACTIVE:p.fail('Statut affectation inconnu')
            p.ident(a['row_version']);amount=_positive(a['invoice_amount'] if kind=='payment' else a['amount'])
            if kind=='payment' and amount!=_positive(a['payment_amount']):p.fail('Montants de change divergents')
            inv,src,due=_context(invoices,credits,payments,kind,a['invoice_id'],a[srccol],a.get('invoice_due_id'),a['allocated_on'])
            bucket='confirmed' if a['validation_status']=='validated' else 'reserved'
            for x in [inv,src]+([due] if due is not None else []):x[bucket]+=amount
            allocs[kind,a['id']]=a
    for x in [*invoices.values(),*credits.values(),*payments.values(),*(du for i in invoices.values() for du in i['dues'].values())]:
        if x['confirmed']+x['reserved']>x['total']:p.fail('Capacite depassee dans les affectations existantes')
    return invoices,credits,payments,allocs,excluded,party


def _context(invoices,credits,payments,kind,iid,sid,due_id,when):
    inv=invoices.get(p.ident(iid));src=(payments if kind=='payment' else credits).get(p.ident(sid))
    if inv is None or src is None:p.fail('Facture ou source incompatible / hors tiers ou societe')
    when=p.day(when);i=inv['row'];s=src['row']
    if when<p.day(i['invoice_date']) or when<p.day(s['cleared_on'] if kind=='payment' else s['invoice_date']):p.fail('Date affectation anterieure aux sources')
    due=None
    if kind=='credit':
        if s['original_invoice_id']!=iid or inv['dues'] or due_id is not None:p.fail('Avoir uniquement sur origine sans echeancier (RC262)')
    elif inv['dues']:
        due=inv['dues'].get(p.ident(due_id))
        if due is None:p.fail('Echeance requise et rattachee a la facture')
    elif due_id is not None:p.fail('Echeance inattendue')
    return inv,src,due


def _scope_for_invoice(conn,co,iid):
    row=_valid(_one(conn,'operations.invoice',co,iid));_mad(row)
    return _scope(conn,co,row['party_id'],row['direction'])


def _free(x):return x['total']-x['confirmed']-x['reserved']


def _display(x):
    return {'id':x['row']['id'],'total':str(x['total']),'confirmed':str(x['confirmed']),'reserved':str(x['reserved']), 'open_confirmed':str(x['total']-x['confirmed']),'available':str(_free(x))}


def party_balance(conn,authorized_company_id,authenticated_login,party_id,direction):
    d._guard(conn);co=p.ident(authorized_company_id)
    # Explicit read role limited to the already-existing recipe roles.
    try:d._actor(conn,co,authenticated_login)
    except ValueError:w._reviewer(conn,co,authenticated_login)
    inv,credit,pay,_,excluded,_=_scope(conn,co,party_id,direction)
    return {'schema':'diavifin.v5.rc026.party-commercial-balance.v1','company_id':co,'party_id':party_id,'direction':direction,'currency':'MAD',
      'invoices':[{**_display(x),'dues':[_display(v) for v in x['dues'].values()]} for x in inv.values()],
      'payments':[_display(x) for x in pay.values()],'credit_notes':[_display(x) for x in credit.values()],
      'outstanding_invoices':str(_sum(x['total']-x['confirmed'] for x in inv.values())),
      'unallocated_payments':str(_sum(x['total']-x['confirmed'] for x in pay.values())),
      'unallocated_credit_notes':str(_sum(x['total']-x['confirmed'] for x in credit.values())),
      'commercial_net':str(_sum(x['total'] for x in inv.values())-_sum(x['total'] for x in pay.values())-_sum(x['total'] for x in credit.values())),
      'excluded_foreign_currency':excluded,'scope':'current commercial documents, not historical statement or GL',
      'advance_reclassification_verified':False,'bank_evidence_certified':False,'production_authorized':False}


def _normalize(r):
    if not isinstance(r,dict) or set(r)!={'kind','invoice_id','source_id','invoice_due_id','allocated_on','amount'} or r['kind'] not in TABLES:p.fail('Contrat affectation invalide')
    return {**r,'invoice_id':p.ident(r['invoice_id']),'source_id':p.ident(r['source_id']), 'invoice_due_id':None if r['invoice_due_id'] is None else p.ident(r['invoice_due_id']), 'allocated_on':p.day(r['allocated_on']).isoformat(),'amount':str(_positive(r['amount']))}


def _provenance(co,party,r,inv,src):return p.digest([co,party,r,inv['evidence'],src['evidence']])


def _record(conn,co,key):
    return conn.execute(text(f'SELECT * FROM {REQ} WHERE company_id=:co AND request_key=:key'),{'co':co,'key':key}).mappings().one_or_none()


def _expected(co,r,author):
    base={'company_id':co,'invoice_id':r['invoice_id'],'allocated_on':r['allocated_on'],'validation_status':'draft','created_by':author,'updated_by':author,'row_version':1,'deleted_at':None,'source_document_id':None,'source_type':'manual'}
    return {**base,**({'payment_id':r['source_id'],'invoice_due_id':r['invoice_due_id'],'invoice_amount':r['amount'],'payment_amount':r['amount']} if r['kind']=='payment' else {'credit_note_id':r['source_id'],'amount':r['amount']})}


def _readback(conn,co,rec):
    try:r=_normalize(json.loads(rec['payload']))
    except (ValueError,TypeError,KeyError):p.fail('Requete conservee invalide')
    author=p.ident(rec['author_id']);a_id=p.ident(rec['allocation_id'])
    if rec['kind']!=r['kind'] or rec['request_sha256']!=p.digest(r):p.fail('Empreinte requete divergente')
    expected=_expected(co,r,author)
    if rec['decision'] is not None:
        if rec['decision'] not in ('approve','reject') or rec['reviewer_id']==author:p.fail('Decision incoherente')
        p.string(rec['reason'],500);expected.update(validation_status='validated' if rec['decision']=='approve' else 'rejected',updated_by=p.ident(rec['reviewer_id']),row_version=2)
    elif rec['reviewer_id'] is not None or rec['reason'] is not None:p.fail('Decision partielle')
    stored=_one(conn,TABLES[r['kind']],co,a_id);stored.pop('id')
    for k in ('invoice_amount','payment_amount','amount'):
        if k in stored:stored[k]=str(p.money(stored[k]))
    if stored!=expected:p.fail('Affectation enregistree divergente')
    return r,expected


def _receipt(rec,expected,replayed=False):
    return {'schema':'diavifin.v5.rc026.allocation-receipt.v1','company_id':rec['company_id'],'request_key':rec['request_key'],'kind':rec['kind'],'allocation_id':rec['allocation_id'],'request_sha256':rec['request_sha256'],'source_sha256':rec['source_sha256'],'state':expected['validation_status'],'version':expected['row_version'],'replayed':replayed,'commercial_only':True,'ledger_posted':False,'advance_reclassification_verified':False,'production_authorized':False}


def create_allocation(conn,authorized_company_id,authenticated_login,request_key,request):
    d._guard(conn);co=p.ident(authorized_company_id);r=_normalize(request)
    if not isinstance(request_key,str) or not re.fullmatch(r'[A-Za-z0-9_-]{16,80}',request_key):p.fail('Cle idempotence invalide')
    with conn.begin_nested():
        actor=d._actor(conn,co,authenticated_login);existing=_record(conn,co,request_key)
        if existing:
            old,expected=_readback(conn,co,existing)
            if existing['author_id']!=actor or old!=r:p.fail('Cle deja utilisee pour une autre demande')
            return _receipt(existing,expected,True)
        invs,credits,pays,active,_,party=_scope_for_invoice(conn,co,r['invoice_id'])
        inv,src,due=_context(invs,credits,pays,r['kind'],r['invoice_id'],r['source_id'],r['invoice_due_id'],r['allocated_on'])
        _period(conn,co,r['allocated_on']);amount=p.money(r['amount'])
        if any(amount>_free(x) for x in [inv,src]+([due] if due is not None else [])):p.fail('Montant superieur au disponible (reservations incluses)')
        # Distinct keys must not silently duplicate an identical active allocation.
        for (kind,_),row in active.items():
            if kind!=r['kind']:continue
            source_col='payment_id' if kind=='payment' else 'credit_note_id'
            amount_col='invoice_amount' if kind=='payment' else 'amount'
            if (row['invoice_id'],row[source_col],row.get('invoice_due_id'),p.day(row['allocated_on']).isoformat(),p.money(row[amount_col]))==(r['invoice_id'],r['source_id'],r['invoice_due_id'],r['allocated_on'],amount):p.fail('Affectation identique active: revue manuelle')
        expected=_expected(co,r,actor);aid=d._insert(conn,TABLES[r['kind']],expected)
        record={'company_id':co,'request_key':request_key,'kind':r['kind'],'allocation_id':aid,'author_id':actor,'request_sha256':p.digest(r),'source_sha256':_provenance(co,party,r,inv,src),'payload':json.dumps(r,sort_keys=True,separators=(',',':')),'decision':None,'reviewer_id':None,'reason':None}
        d._insert(conn,REQ,record);stored=_record(conn,co,request_key)
        if stored is None or any(stored[k]!=v for k,v in record.items()):p.fail('Requete conservee divergente')
        _,actual=_readback(conn,co,stored);_scope_for_invoice(conn,co,r['invoice_id'])
        return _receipt(stored,actual)


def decide_allocation(conn,authorized_company_id,authenticated_login,request_key,expected_sha256,action,reason):
    d._guard(conn);co=p.ident(authorized_company_id);p.string(request_key,80);p.string(reason,500)
    if action not in ('approve','reject'):p.fail('Decision invalide')
    with conn.begin_nested():
        actor=w._reviewer(conn,co,authenticated_login);rec=_record(conn,co,request_key)
        if rec is None or rec['author_id']==actor or rec['decision'] is not None or rec['request_sha256']!=expected_sha256:p.fail('Decision refusee: auteur, etat ou empreinte')
        r,_=_readback(conn,co,rec)
        if action=='approve':
            invs,credits,pays,_,_,party=_scope_for_invoice(conn,co,r['invoice_id'])
            inv,src,_=_context(invs,credits,pays,r['kind'],r['invoice_id'],r['source_id'],r['invoice_due_id'],r['allocated_on'])
            if _provenance(co,party,r,inv,src)!=rec['source_sha256']:p.fail('Source modifiee depuis la reservation')
            _period(conn,co,r['allocated_on'])
        # Reject can release a reservation even after source changes/period closure.
        status='validated' if action=='approve' else 'rejected'
        n=conn.execute(text(f"UPDATE {TABLES[r['kind']]} SET validation_status=:status,updated_by=:actor,row_version=2 WHERE company_id=:co AND id=:id AND validation_status='draft' AND row_version=1 AND deleted_at IS NULL"),{'status':status,'actor':actor,'co':co,'id':rec['allocation_id']}).rowcount
        if n!=1:p.fail('Conflit de version affectation')
        n=conn.execute(text(f'UPDATE {REQ} SET decision=:action,reviewer_id=:actor,reason=:reason WHERE id=:id AND company_id=:co AND decision IS NULL'),{'action':action,'actor':actor,'reason':reason,'id':rec['id'],'co':co}).rowcount
        if n!=1:p.fail('Conflit de version decision')
        stored=_record(conn,co,request_key)
        if dict(stored)!={**dict(rec),'decision':action,'reviewer_id':actor,'reason':reason}:p.fail('Decision conservee divergente')
        _,actual=_readback(conn,co,stored)
        if action=='approve':_scope_for_invoice(conn,co,r['invoice_id'])
        return _receipt(stored,actual)
