"""RC02.3: read-only commercial-to-ledger preview for normalized V5 recipe.
No API, no insert, no posting, no account/rate inference. Authorized recipe only.
"""
from datetime import date
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from sqlalchemy import text

CENT=Decimal('0.01')
ZERO=Decimal('0.00')
SCHEMA='diavifin.v5.rc023.commercial-preview.v1'
# Fixed projections; never concatenate user-supplied SQL identifiers.
META='id,company_id,row_version,validation_status,deleted_at,source_document_id'
COLS={
 'core.company':'id,active,currency_code,accounting_standard',
 'core.period':'id,company_id,fiscal_year_id,start_date,end_date,closed',
 'core.fiscal_year':'id,company_id,start_date,end_date,closed',
 'operations.party':META+',code,is_customer,is_supplier,account_id',
 'operations.invoice':META+',party_id,period_id,direction,invoice_kind,invoice_number,original_invoice_id,invoice_date,currency_code,fx_rate_to_base,project_id,cost_center_id',
 'operations.invoice_line':META+',invoice_id,line_number,account_id,label,net_amount,tax_amount,gross_amount,project_id,cost_center_id',
 'treasury.payment':META+',party_id,period_id,bank_account_id,cash_account_id,bank_transaction_id,payment_date,cleared_on,direction,method,payment_reference,cheque_number,amount,currency_code,fx_rate_to_base,payment_state',
 'treasury.bank_account':META+',currency_code,account_id,active',
 'treasury.cash_account':META+',currency_code,account_id',
 'accounting.account':META+',code,active',
 'accounting.journal':META+',journal_type',
 'core.project':META,
 'core.cost_center':META+',active',
}

def fail(message):raise ValueError(message)
def ident(x):
    if type(x) is not int or not 1<=x<10**18:fail('Identifiant invalide')
    return x

def string(x,n=240):
    if not isinstance(x,str) or not x.strip() or len(x)>n or any(ord(c)<32 for c in x):fail('Texte requis ou invalide')
    return x

def day(x):
    if type(x) is date:return x
    if not isinstance(x,str) or len(x)!=10:fail('Date ISO requise')
    try:r=date.fromisoformat(x)
    except ValueError:fail('Date invalide')
    if r.isoformat()!=x:fail('Date ISO requise')
    return r

def dec(x):
    if type(x) not in (str,int,Decimal):fail('Montant decimal exact requis')
    try:d=Decimal(x)
    except (InvalidOperation,ValueError):fail('Montant invalide')
    if not d.is_finite() or not ZERO<=d<10**16:fail('Montant hors limites')
    return d

def money(x):
    d=dec(x)
    if d!=d.quantize(CENT):fail('Arrondi manuel requis: montant non representable au centime')
    return d.quantize(CENT)

def flag(x):
    if type(x) is bool:return x
    if type(x) is int and x in (0,1):return bool(x) # SQLite fixture
    fail('Booleen invalide')

def digest(x):return sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'),default=str).encode()).hexdigest()

def guard(conn):
    if not conn.in_transaction():fail('Transaction de recette requise')
    if conn.dialect.name=='sqlite':
        if conn.engine.url.database not in (None,'',':memory:') or any(r[2] for r in conn.exec_driver_sql('PRAGMA database_list')):fail('SQLite en memoire uniquement')
    elif conn.dialect.name=='postgresql':
        # Same local disposable target as the historical normalized replay.
        import os
        u=conn.engine.url
        if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or u.host!='127.0.0.1' or u.database!='diavifin_test_rc301_v4_migration' or u.query:fail('Base PostgreSQL locale jetable uniquement')
        row=conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,current_setting('transaction_isolation'),current_setting('transaction_read_only'),to_regclass('public.pilot_records') IS NOT NULL")).one()
        if row[0]!=u.database or row[1]<150000 or row[2] not in ('repeatable read','serializable') or row[3]!='on' or row[4]:fail('Transaction PostgreSQL de recette en lecture seule requise')
    else:fail('Moteur non autorise')


def preview(conn,authorized_company_id,request):
    """Use a trusted company scope supplied by caller, never an HTTP request scope.
    Result is evidence for review, NOT a valid submit/approve payload.
    """
    return _preview(conn,authorized_company_id,request)


def _preview(conn,authorized_company_id,request,*,own_draft_id=None):
    # Private recipe helper: ignore only the exact linked draft during readback.
    # The public preview always checks every journal entry.
    guard(conn);company=ident(authorized_company_id)
    if own_draft_id is not None:ident(own_draft_id)
    required={'kind','source_id','journal_id','party_account_id','tax_account_id','payment_purpose','confirm_no_duplicate'}
    if not isinstance(request,dict) or set(request)!=required or request['kind'] not in ('invoice','payment') or request['confirm_no_duplicate'] is not True:fail('Contrat ou verification humaine des doublons manquante')
    for key in ('source_id','journal_id','party_account_id'):ident(request[key])
    if request['tax_account_id'] is not None:ident(request['tax_account_id'])
    if request['payment_purpose'] not in ('settlement','advance'):fail('Nature du reglement invalide')
    evidence={};lines=[];kind=request['kind'];sid=request['source_id']
    def one(table,i,validated=True):
        i=ident(i);k=(table,i)
        if k not in evidence:
            q=f'SELECT {COLS[table]} FROM {table} WHERE id=:i'+('' if table=='core.company' else ' AND company_id=:company')
            row=conn.execute(text(q),{'i':i,'company':company}).mappings().one_or_none()
            if row is None:fail('Reference absente ou hors societe: '+table)
            evidence[k]=dict(row)
        r=evidence[k]
        if validated and (r.get('validation_status')!='validated' or r.get('deleted_at') is not None or not 1<=ident(r.get('row_version'))<2**31):fail('Reference non validee: '+table)
        return r
    def account(i,prefixes):
        a=one('accounting.account',i)
        if not flag(a['active']) or not string(a['code'],80).startswith(prefixes):fail('Compte CGNC incompatible ou inactif')
        return a
    def add(a,amount,debit,label,aux=None,origin=None,project=None,cost=None):
        if amount<=ZERO:fail('Ligne de montant nul')
        for table,i in [('core.project',project),('core.cost_center',cost)]:
            if i is not None:
                axis=one(table,i)
                if table=='core.cost_center' and not flag(axis['active']):fail('Centre de cout inactif')
        lines.append({'account_id':a['id'],'account_code':a['code'],'label':string(label),'debit':str(amount if debit else ZERO),'credit':str(ZERO if debit else amount),'auxiliary_code':aux,'source_line_id':origin,'project_id':project,'cost_center_id':cost})
    co=one('core.company',company,False)
    if not flag(co['active']) or co['currency_code']!='MAD' or co['accounting_standard']!='CGNC':fail('Recette limitee au CGNC en MAD')
    source=one('operations.invoice' if kind=='invoice' else 'treasury.payment',sid)
    if source['currency_code']!='MAD' or dec(source['fx_rate_to_base'])!=1:fail('Devise ou conversion non prise en charge')
    party=one('operations.party',source['party_id']);aux=string(party['code'],120)
    journal=one('accounting.journal',request['journal_id']);period=one('core.period',source['period_id'],False);year=one('core.fiscal_year',period['fiscal_year_id'],False)
    if flag(period['closed']) or flag(year['closed']):fail('Periode ou exercice clos')
    if kind=='invoice':
        if request['payment_purpose']!='settlement':fail('Avance reservee au reglement')
        if source['direction'] not in ('sale','purchase') or source['invoice_kind'] not in ('invoice','credit_note'):fail('Type de facture invalide')
        sale=source['direction']=='sale';credit=source['invoice_kind']=='credit_note';when=day(source['invoice_date']);ref=string(source['invoice_number'],120)
        if journal['journal_type']!=('sale' if sale else 'purchase'):fail('Journal incompatible')
        if credit:
            orig=one('operations.invoice',source['original_invoice_id'])
            if orig['id']==sid or orig['invoice_kind']!='invoice' or any(orig[k]!=source[k] for k in ('party_id','currency_code','direction','fx_rate_to_base')) or day(orig['invoice_date'])>when:fail('Avoir sans facture originale compatible')
        elif source['original_invoice_id'] is not None:fail('Facture ordinaire liee a une origine inattendue')
        if not flag(party['is_customer' if sale else 'is_supplier']):fail('Role du tiers incompatible')
        pa=account(request['party_account_id'],('3421',) if sale else ('4411',))
        if party['account_id']!=pa['id']:fail('Compte auxiliaire non parametre ou divergent')
        children=conn.execute(text(f"SELECT {COLS['operations.invoice_line']} FROM operations.invoice_line WHERE company_id=:company AND invoice_id=:sid AND deleted_at IS NULL ORDER BY line_number,id LIMIT 499"),{'company':company,'sid':sid}).mappings().all()
        if not 1<=len(children)<=498:fail('Nombre de lignes hors contrat')
        net=tax=gross=ZERO;seen=set();tax_axes={}
        for row in children:
            r=dict(row);i=ident(r['id']);n=ident(r['line_number'])
            if n in seen or r['validation_status']!='validated' or not 1<=ident(r['row_version'])<2**31:fail('Ligne non validee ou doublon')
            seen.add(n);evidence['operations.invoice_line',i]=r
            ht,t,ttc=(money(r[k]) for k in ('net_amount','tax_amount','gross_amount'))
            if ht<=ZERO or ht+t!=ttc:fail('Montants de facture incoherents')
            ba=account(r['account_id'],('7',) if sale else ('2','3','6'))
            project=r['project_id'] if r['project_id'] is not None else source['project_id'];cost=r['cost_center_id'] if r['cost_center_id'] is not None else source['cost_center_id']
            add(ba,ht,sale==credit,r['label'],origin=i,project=project,cost=cost)
            net+=ht;tax+=t;gross+=ttc
            if t:tax_axes.setdefault((project,cost),ZERO);tax_axes[(project,cost)]+=t
        money(net);money(tax);money(gross)
        if tax:
            ta=account(request['tax_account_id'],('4455',) if sale else ('3455',))
            for (project,cost),amount in tax_axes.items():add(ta,amount,sale==credit,'TVA '+ref,project=project,cost=cost)
        elif request['tax_account_id'] is not None:fail('Compte TVA fourni pour TVA nulle')
        add(pa,gross,sale!=credit,('Avoir ' if credit else 'Facture ')+ref,aux)
        lines.insert(0,lines.pop())
    else:
        if request['tax_account_id'] is not None:fail('Pas de TVA inferree sur un paiement')
        if source['payment_state']!='cleared' or source['direction'] not in ('incoming','outgoing') or source['method'] not in ('cash','cheque','transfer','card','other'):fail('Reglement non effectif ou invalide')
        when=day(source['cleared_on']);ref=string(source['payment_reference'],120)
        if when<day(source['payment_date']):fail('Date de valeur invalide')
        incoming=source['direction']=='incoming';advance=request['payment_purpose']=='advance';cash=source['method']=='cash'
        if not flag(party['is_customer' if incoming else 'is_supplier']):fail('Role du tiers incompatible')
        pa=account(request['party_account_id'],('4421',) if incoming and advance else ('3421',) if incoming else ('3411',) if advance else ('4411',))
        if not advance and party['account_id']!=pa['id']:fail('Compte auxiliaire non parametre ou divergent')
        if journal['journal_type']!=('cash' if cash else 'bank') or (source['bank_account_id'] is not None)==cash or (source['cash_account_id'] is not None)!=cash:fail('Journal ou compte de tresorerie incompatible')
        if source['method']=='cheque':string(source['cheque_number'],120)
        tr=one('treasury.cash_account' if cash else 'treasury.bank_account',source['cash_account_id'] if cash else source['bank_account_id'])
        if tr['currency_code']!='MAD' or (not cash and not flag(tr['active'])):fail('Tresorerie non eligible')
        ta=account(tr['account_id'],('5161',) if cash else ('5141','5541'))
        gross=net=money(source['amount']);tax=ZERO
        add(ta,gross,incoming,'Reglement '+ref);add(pa,gross,not incoming,'Avance '+ref if advance else 'Reglement '+ref,aux)
    if not day(year['start_date'])<=day(period['start_date'])<=when<=day(period['end_date'])<=day(year['end_date']):fail('Date hors periode ou exercice')
    if not 2<=len(lines)<=500 or len({r['account_id'] for r in lines})<2 or sum(Decimal(r['debit']) for r in lines)!=gross or sum(Decimal(r['credit']) for r in lines)!=gross:fail('Ecriture non equilibree ou trop volumineuse')
    # Conservative collision screen; no exact FK to source invoice/payment exists.
    duplicate=conn.execute(text("SELECT count(*) FROM accounting.journal_entry WHERE company_id=:company AND deleted_at IS NULL AND (CAST(:own AS BIGINT) IS NULL OR id<>CAST(:own AS BIGINT)) AND (piece_reference=:ref OR (CAST(:doc AS BIGINT) IS NOT NULL AND source_document_id=CAST(:doc AS BIGINT)))"),{'company':company,'ref':ref,'doc':source['source_document_id'],'own':own_draft_id}).scalar_one()
    if duplicate:fail('Piece ou document deja present au journal: revue manuelle')
    result={'schema':SCHEMA,'company_id':company,'source_kind':kind,'source_id':sid,'source_reference':ref,'source_document_id':source['source_document_id'],'source_revision':source['row_version'],'journal_id':journal['id'],'period_id':period['id'],'accounting_date':when.isoformat(),'net':str(net),'tax':str(tax),'total':str(gross),'lines':lines,'source_digest':digest([{'table':t,'row':evidence[t,i]} for t,i in sorted(evidence)]),'configuration':dict(request),'state':'preview_only','duplicate_screen':'no_local_reference_collision_not_proof','production_authorized':False,'posting_authorized':False,'bank_evidence_certified':False,'allocation_certified':False,'postgresql_runtime_verified':False}
    result['sha256']=digest(result)
    return result
