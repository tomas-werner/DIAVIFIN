"""RC21: dry-run and test-only transfer of nineteen normalized financial tables.
No live synchronization, production writes, approval transfer, or silent coercion.
Input is a verified SQLite snapshot. Target must be an empty disposable PG DB.
"""
import argparse,collections,hashlib,json,os,re,sqlite3,tempfile
from datetime import date
from contextlib import closing
from decimal import Decimal,InvalidOperation,ROUND_HALF_UP,localcontext
from pathlib import Path
from sqlalchemy import create_engine,text,inspect
from sqlalchemy.engine import make_url
from .backup import backup
from .restore_copy import verify

TABLES=('core.company','core.fiscal_year','core.period','accounting.statement_snapshot','accounting.statement_line','accounting.account','accounting.balance_snapshot','accounting.balance_line','operations.party','treasury.bank_account','treasury.bank_statement','treasury.bank_transaction','treasury.cash_account','operations.invoice','operations.invoice_line','operations.invoice_due','treasury.payment','operations.payment_allocation','operations.credit_allocation')
CURRENCIES={'MAD','EUR','USD','GBP'}
SECTORS={'REAL_ESTATE','CONSTRUCTION','INDUSTRY','TRADE','SERVICES','HOLDING','OTHER'}

# Explicit identifier contract. Even a hand-built transfer plan cannot add SQL
# identifiers or route an ID to a different table. Values remain bound params.
VALUE_COLUMNS={
 'core.company':set('code legal_name country_code currency_code accounting_standard trade_name legal_form ice tax_identifier trade_register trade_register_city cnss_number sector_code main_activity secondary_activity headquarters_address city creation_date capital paid_up_capital active'.split()),
 'core.fiscal_year':set('label start_date end_date closed'.split()),
 'core.period':set('label period_type start_date end_date closed'.split()),
 'accounting.statement_snapshot':set('label revision status source_type'.split()),
 'accounting.statement_line':set('statement_type line_code line_label amount unit side gross_amount allowance_amount comment source_type validation_status'.split()),
 'accounting.account':set('code name account_class nature expected_side auxiliary_type source_type validation_status active'.split()),
 'accounting.balance_snapshot':set('label revision status source_type'.split()),
 'accounting.balance_line':set('opening_debit opening_credit movement_debit movement_credit comment source_type validation_status'.split()),
 'operations.party':set('code legal_name is_customer is_supplier ice sector_code country_code city category payment_terms_days credit_limit currency_code contact_reference source_type validation_status'.split()),
 'treasury.bank_account':set('code bank_name account_label masked_account_number currency_code active source_type validation_status'.split()),
 'treasury.bank_statement':set('start_date end_date opening_balance closing_balance statement_reference source_type validation_status'.split()),
 'treasury.bank_transaction':set('line_number operation_date value_date original_label bank_reference cheque_number debit credit reported_balance cash_flow_class transfer_reference source_type validation_status'.split()),
 'treasury.cash_account':set('code label currency_code source_type validation_status'.split()),
 'operations.invoice':set('direction invoice_kind invoice_number invoice_date due_date currency_code fx_rate_to_base reference notes source_type validation_status'.split()),
 'operations.invoice_line':set('line_number label quantity unit_price discount_rate tax_rate direct_unit_cost source_type validation_status'.split()),
 'operations.invoice_due':set('due_date amount sequence_no source_type validation_status'.split()),
 'treasury.payment':set('payment_date cleared_on direction method payment_reference cheque_number amount currency_code fx_rate_to_base payment_state notes source_type validation_status'.split()),
 'operations.payment_allocation':set('allocated_on invoice_amount payment_amount comment source_type validation_status'.split()),
 'operations.credit_allocation':set('allocated_on amount source_type validation_status'.split()),
}
REFERENCE_COLUMNS={
 'core.company':{},'core.fiscal_year':{'company_id':'core.company'},
 'core.period':{'company_id':'core.company','fiscal_year_id':'core.fiscal_year'},
 'accounting.statement_snapshot':{'company_id':'core.company','period_id':'core.period'},
 'accounting.statement_line':{'company_id':'core.company','snapshot_id':'accounting.statement_snapshot'},
 'accounting.account':{'company_id':'core.company','parent_id':'accounting.account'},
 'accounting.balance_snapshot':{'company_id':'core.company','period_id':'core.period'},
 'accounting.balance_line':{'company_id':'core.company','snapshot_id':'accounting.balance_snapshot','account_id':'accounting.account'},
 'operations.party':{'company_id':'core.company','account_id':'accounting.account'},
 'treasury.bank_account':{'company_id':'core.company','account_id':'accounting.account'},
 'treasury.bank_statement':{'company_id':'core.company','bank_account_id':'treasury.bank_account','period_id':'core.period'},
 'treasury.bank_transaction':{'company_id':'core.company','statement_id':'treasury.bank_statement','party_id':'operations.party'},
 'treasury.cash_account':{'company_id': 'core.company', 'account_id': 'accounting.account'},
 'operations.invoice':{'company_id': 'core.company', 'party_id': 'operations.party', 'period_id': 'core.period', 'original_invoice_id': 'operations.invoice'},
 'operations.invoice_line':{'company_id': 'core.company', 'invoice_id': 'operations.invoice', 'account_id': 'accounting.account'},
 'operations.invoice_due':{'company_id': 'core.company', 'invoice_id': 'operations.invoice'},
 'treasury.payment':{'company_id': 'core.company', 'party_id': 'operations.party', 'period_id': 'core.period', 'bank_account_id': 'treasury.bank_account', 'cash_account_id': 'treasury.cash_account', 'bank_transaction_id': 'treasury.bank_transaction'},
 'operations.payment_allocation':{'company_id': 'core.company', 'invoice_id': 'operations.invoice', 'payment_id': 'treasury.payment', 'invoice_due_id': 'operations.invoice_due'},
 'operations.credit_allocation':{'company_id': 'core.company', 'invoice_id': 'operations.invoice', 'credit_note_id': 'operations.invoice'},
}

OPTIONAL_REFERENCES={'accounting.account':{'parent_id'},'operations.party':{'account_id'},'treasury.bank_account':{'account_id'},'treasury.bank_statement':{'period_id'},'treasury.bank_transaction':{'party_id'}}

OPTIONAL_REFERENCES.update({'treasury.cash_account': {'account_id'}, 'operations.invoice': {'original_invoice_id'}, 'operations.invoice_line': {'account_id'}, 'treasury.payment': {'bank_account_id', 'cash_account_id', 'bank_transaction_id'}, 'operations.payment_allocation': {'invoice_due_id'}})

def state_digest(state):
    return hashlib.sha256(json.dumps(state,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def verify_plan(plan):
    if not isinstance(plan,dict) or not isinstance(plan.get('rows'),list):raise ValueError('Plan de transfert invalide.')
    if not isinstance(plan.get('workspace_id'),str) or not 1<=len(plan['workspace_id'])<=128 or '\x00' in plan['workspace_id']:raise ValueError('Dossier source invalide.')
    if type(plan.get('source_revision')) is not int or not 0<=plan['source_revision']<=2147483647:raise ValueError('Révision source invalide.')
    if not isinstance(plan.get('source_state_sha256'),str) or not re.fullmatch('[0-9a-f]{64}',plan['source_state_sha256']):raise ValueError('Empreinte état invalide.')
    seen={};n_company=0
    for row in plan['rows']:
        if not isinstance(row,dict) or row.get('table') not in VALUE_COLUMNS:raise ValueError('Table de transfert non autorisée.')
        table=row['table'];v=row.get('values');r=row.get('references');sid=row.get('source_id')
        if not isinstance(v,dict) or set(v)!=VALUE_COLUMNS[table] or not isinstance(r,dict):raise ValueError('Colonnes de transfert non autorisées ou incomplètes.')
        allowed=REFERENCE_COLUMNS[table];required=set(allowed)-OPTIONAL_REFERENCES.get(table,set())
        if not required<=set(r)<=set(allowed):raise ValueError('Colonnes de référence invalides.')
        if not isinstance(sid,str) or not sid or sid in seen:raise ValueError('ID source invalide ou dupliqué.')
        for k,rid in r.items():
            if not isinstance(rid,str) or seen.get(rid)!=allowed[k]:raise ValueError('Référence source absente, hors ordre ou de type incorrect.')
        if 'status' in v and v['status']!='draft' or 'validation_status' in v and v['validation_status']!='draft' or 'closed' in v and v['closed'] is not False:raise ValueError('Transfert de statut officiel interdit.')
        if 'source_type' in v and v['source_type']!='import':raise ValueError('Source de transfert invalide.')
        if not isinstance(row.get('sha256'),str) or not re.fullmatch('[0-9a-f]{64}',row['sha256']):raise ValueError('Empreinte source invalide.')
        seen[sid]=table;n_company+=table=='core.company'
    if n_company!=1:raise ValueError('Un seul dossier société par plan.')
    summary=plan.get('summary')
    if not isinstance(summary,dict) or summary.get('eligible')!=dict(collections.Counter(seen.values())) or summary.get('approvals_transferred') is not False:raise ValueError('Manifeste de transfert incohérent.')
    return len(seen)

def req(v,k):
    s=v.get(k)
    if not isinstance(s,str) or not s.strip() or '\x00' in s:raise ValueError(f'{k}: valeur obligatoire.')
    return s.strip()
def opt(v,k):
    s=v.get(k)
    if s is None or s=='':return None
    return req(v,k)
def dt(v,k,optional=False):
    s=opt(v,k) if optional else req(v,k)
    if s is None:return None
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',s):raise ValueError(f'{k}: date ISO attendue.')
    return date.fromisoformat(s)
def amt(v,k,optional=False,positive=False):
    x=v.get(k)
    if x is None or x=='':
        if optional:return None
        raise ValueError(f'{k}: montant manquant.')
    if isinstance(x,bool) or not re.fullmatch(r'[+-]?\d+(?:\.\d{1,4})?',str(x)):raise ValueError(f'{k}: montant décimal (4 décimales maximum).')
    try:d=Decimal(str(x))
    except InvalidOperation as e:raise ValueError(f'{k}: montant invalide.') from e
    if abs(d)>=Decimal('10000000000000000') or (positive and d<0):raise ValueError(f'{k}: montant hors domaine.')
    return d

def posint(v,k):
    x=v.get(k)
    if isinstance(x,bool) or not re.fullmatch(r'[0-9]+',str(x)) or not 1<=int(x)<=2147483647:raise ValueError(f'{k}: entier positif attendu.')
    return int(x)
def enum(v,k,choices):
    s=req(v,k)
    if s not in choices:raise ValueError(f'{k}: valeur non reconnue.')
    return s

def invoice_totals(d):
    with localcontext() as ctx:
        ctx.prec=60;q=Decimal('0.0001');net=(d['quantity']*d['unit_price']*(1-d['discount_rate'])).quantize(q,rounding=ROUND_HALF_UP);tax=(net*d['tax_rate']).quantize(q,rounding=ROUND_HALF_UP)
    return {'net_amount':net,'tax_amount':tax,'gross_amount':net+tax}

def prepare(state,wid,revision,*,local_sector_override=False):
    active={code:[r for r in state['rows'].get(code,[]) if not r.get('deleted')] for code in TABLES}
    if len(active['core.company'])!=1:raise ValueError('Un seul dossier société actif est requis.')
    co=active['core.company'][0];company_id=co['id'];result=[];omitted=collections.Counter();excluded=collections.Counter()
    for code,rs in state['rows'].items():
        if code not in TABLES:excluded[code]+=sum(not r.get('deleted') for r in rs)
    used=set();refs={};seen=set()
    def add(code,row,values,consumed,refcols=()):
        if row['id'] in used:raise ValueError('ID pilote dupliqué.')
        if code!='core.company' and row.get('company')!=company_id:raise ValueError('Contexte société incohérent.')
        used.add(row['id']);refs[row['id']]=(code,values,row)
        for k,v in row['values'].items():
            if k not in consumed and v not in (None,''):omitted[f'{code}.{k}']+=1
        raw=json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
        result.append({'table':code,'source_id':row['id'],'source_status':row.get('status','unknown'),'sha256':hashlib.sha256(raw).hexdigest(),'values':values,'references':dict(refcols)})
    def unique(key):
        if key in seen:raise ValueError('Clé métier dupliquée : '+key[0])
        seen.add(key)
    def ref(rid,code):
        if rid not in refs or refs[rid][0]!=code:raise ValueError('Référence source absente ou hors société : '+code)
        return refs[rid][1],refs[rid][2]
    v=co['values'];country=req(v,'country_code');currency=enum(v,'currency_code',CURRENCIES)
    if not re.fullmatch('[A-Z]{2}',country):raise ValueError('Code pays ISO attendu.')
    d={'code':req(v,'code'),'legal_name':req(v,'legal_name'),'country_code':country,'currency_code':currency,'accounting_standard':req(v,'accounting_standard')}
    for k in ('trade_name','legal_form','ice','tax_identifier','trade_register','trade_register_city','cnss_number','sector_code','main_activity','secondary_activity','headquarters_address','city'):
        d[k]=opt(v,k)
    if d['ice'] and not re.fullmatch(r'\d{15}',d['ice']):raise ValueError('ICE invalide.')
    if d['sector_code'] and d['sector_code'] not in SECTORS:
        if not local_sector_override or len([r for r in state['rows'].get('local.sector',[]) if not r.get('deleted') and not r.get('company') and not r.get('year') and r.get('values',{}).get('name')==d['sector_code']])!=1:raise ValueError('Secteur non présent dans le référentiel initial.')
        # Only RC31.1 supplies this after an exact local directory match.
        d['sector_code']=None
    d['creation_date']=dt(v,'creation_date',True);d['capital']=amt(v,'capital',True,True);d['paid_up_capital']=amt(v,'paid_up_capital',True,True)
    if d['capital'] is not None and d['paid_up_capital'] is not None and d['paid_up_capital']>d['capital']:raise ValueError('Capital libéré supérieur au capital.')
    if 'active' in v and not isinstance(v['active'],bool):raise ValueError('Statut actif invalide.')
    d['active']=v.get('active',True)
    add('core.company',co,d,set(d))
    for r in active['core.fiscal_year']:
        v=r['values'];d={'label':req(v,'label'),'start_date':dt(v,'start_date'),'end_date':dt(v,'end_date'),'closed':False}
        if d['start_date']>d['end_date']:raise ValueError('Exercice inversé.')
        # An explicit False is reproduced exactly; true or noncanonical flags
        # remain reported as omitted, since no official closure is transferred.
        consumed={'label','start_date','end_date'} | ({'closed'} if v.get('closed') is False else set())
        unique(('year',d['label']));add('core.fiscal_year',r,d,consumed,[('company_id',company_id)])
    for r in active['core.period']:
        v=r['values'];fy=req(v,'fiscal_year_id');y,_=ref(fy,'core.fiscal_year')
        d={'label':req(v,'label'),'period_type':enum(v,'period_type',{'month','quarter','year','custom'}),'start_date':dt(v,'start_date'),'end_date':dt(v,'end_date'),'closed':False}
        if not y['start_date']<=d['start_date']<=d['end_date']<=y['end_date'] or r.get('year')!=fy:raise ValueError('Période hors exercice.')
        consumed={'label','period_type','start_date','end_date','fiscal_year_id'} | ({'closed'} if v.get('closed') is False else set())
        unique(('period',fy,d['period_type'],d['start_date'],d['end_date']));add('core.period',r,d,consumed,[('company_id',company_id),('fiscal_year_id',fy)])
    for r in active['accounting.statement_snapshot']:
        v=r['values'];pid=req(v,'period_id');_,p=ref(pid,'core.period')
        if r.get('year')!=p.get('year'):raise ValueError('Version hors exercice.')
        d={'label':req(v,'label'),'revision':posint(v,'revision'),'status':'draft','source_type':'import'}
        unique(('snapshot',pid,d['revision']));add('accounting.statement_snapshot',r,d,{'label','revision','period_id'},[('company_id',company_id),('period_id',pid)])
    for r in active['accounting.statement_line']:
        v=r['values'];sid=req(v,'snapshot_id');_,snap=ref(sid,'accounting.statement_snapshot')
        if r.get('year')!=snap.get('year'):raise ValueError('Rubrique hors exercice.')
        d={'statement_type':enum(v,'statement_type',{'balance_sheet','income_statement','esg','funding_table','cash_flow','etic','off_balance'}),'line_code':req(v,'line_code'),'line_label':req(v,'line_label'),'amount':amt(v,'amount'),'unit':req(v,'unit'),'side':opt(v,'side'),'gross_amount':amt(v,'gross_amount',True),'allowance_amount':amt(v,'allowance_amount',True,True),'comment':opt(v,'comment'),'source_type':'import','validation_status':'draft'}
        if d['side'] and d['side'] not in {'asset','liability','equity','income','expense','other'}:raise ValueError('Sens de rubrique invalide.')
        if d['unit']!=currency:raise ValueError('Unité différente de la devise : conversion non prévue.')
        unique(('line',sid,d['statement_type'],d['line_code']));add('accounting.statement_line',r,d,set(d)-{'source_type','validation_status'}|{'snapshot_id'},[('company_id',company_id),('snapshot_id',sid)])
    # Account hierarchy is copied in parent-before-child order. No CGNC inference.
    pending={r['id']:r for r in active['accounting.account']}
    if len(pending)!=len(active['accounting.account']):raise ValueError('ID compte dupliqué.')
    while pending:
        progress=False
        for rid,r in list(pending.items()):
            v=r['values'];parent=opt(v,'parent_id')
            if parent and parent in pending:continue
            if r.get('year') not in ('',None):raise ValueError('Compte rattaché à un exercice au lieu de la société.')
            d={'code':req(v,'code'),'name':req(v,'name'),'account_class':req(v,'account_class'),'nature':enum(v,'nature',{'asset','liability','equity','expense','income','other'}),'expected_side':opt(v,'expected_side'),'auxiliary_type':opt(v,'auxiliary_type'),'source_type':'import','validation_status':'draft'}
            if d['expected_side'] not in (None,'debit','credit','mixed') or d['auxiliary_type'] not in (None,'customer','supplier','other'):raise ValueError('Nature auxiliaire ou sens du compte invalide.')
            if 'active' in v and not isinstance(v['active'],bool):raise ValueError('Statut actif du compte invalide.')
            d['active']=v.get('active',True);unique(('account',d['code']))
            rr=[('company_id',company_id)]
            if parent:ref(parent,'accounting.account');rr.append(('parent_id',parent))
            add('accounting.account',r,d,set(d)-{'source_type','validation_status'}|{'parent_id'},rr);del pending[rid];progress=True
        if not progress:raise ValueError('Cycle dans la hiérarchie des comptes.')
    for r in active['accounting.balance_snapshot']:
        v=r['values'];pid=req(v,'period_id');_,p=ref(pid,'core.period')
        if r.get('year')!=p.get('year'):raise ValueError('Balance hors exercice.')
        d={'label':req(v,'label'),'revision':posint(v,'revision'),'status':'draft','source_type':'import'}
        unique(('balance_snapshot',pid,d['revision']));add('accounting.balance_snapshot',r,d,{'label','revision','period_id'},[('company_id',company_id),('period_id',pid)])
    for r in active['accounting.balance_line']:
        v=r['values'];sid=req(v,'snapshot_id');aid=req(v,'account_id');_,snap=ref(sid,'accounting.balance_snapshot');ref(aid,'accounting.account')
        if r.get('year')!=snap.get('year'):raise ValueError('Ligne balance hors exercice.')
        d={k:amt(v,k,positive=True) for k in ('opening_debit','opening_credit','movement_debit','movement_credit')}
        closing=d['opening_debit']-d['opening_credit']+d['movement_debit']-d['movement_credit']
        # PostgreSQL generates the closing columns; verify the stored pilot result first.
        if amt(v,'closing_debit',positive=True)!=max(closing,Decimal(0)) or amt(v,'closing_credit',positive=True)!=max(-closing,Decimal(0)):raise ValueError('Clôture balance incohérente.')
        if d['opening_debit'] and d['opening_credit']:raise ValueError('Solde ouverture sur deux sens : net à contrôler.')
        d.update(comment=opt(v,'comment'),source_type='import',validation_status='draft')
        unique(('balance_line',sid,aid));add('accounting.balance_line',r,d,set(d)-{'source_type','validation_status'}|{'snapshot_id','account_id','closing_debit','closing_credit'},[('company_id',company_id),('snapshot_id',sid),('account_id',aid)])
    def bool_field(v,k,default=False):
        value=v.get(k,default)
        if type(value) is not bool:raise ValueError(k+': booléen attendu.')
        return value
    def optional_ref(v,k,code,rr):
        rid=opt(v,k)
        if rid is not None:ref(rid,code);rr.append((k,rid))
        return rid
    def import_values(d):return dict(d,source_type='import',validation_status='draft')
    def add_extra(code,r,d,rr):
        add(code,r,import_values(d),set(d)|set(REFERENCE_COLUMNS[code])-{'company_id'},rr)
    for r in active['operations.party']:
        v=r['values'];d={k:req(v,k) for k in ('code','legal_name')}
        if r.get('year') not in ('',None):raise ValueError('Tiers rattaché à un exercice.')
        d.update({k:opt(v,k) for k in ('ice','sector_code','country_code','city','category','currency_code','contact_reference')})
        d.update(is_customer=bool_field(v,'is_customer'),is_supplier=bool_field(v,'is_supplier'),credit_limit=amt(v,'credit_limit',True,True))
        if not (d['is_customer'] or d['is_supplier']):raise ValueError('Tiers sans rôle client ou fournisseur.')
        if d['ice'] and not re.fullmatch(r'[0-9]{15}',d['ice']):raise ValueError('ICE tiers invalide.')
        if d['country_code'] and not re.fullmatch('[A-Z]{2}',d['country_code']):raise ValueError('Pays tiers invalide.')
        if d['sector_code'] and d['sector_code'] not in SECTORS:raise ValueError('Secteur tiers non reconnu.')
        if d['currency_code'] and d['currency_code'] not in CURRENCIES:raise ValueError('Devise tiers non reconnue.')
        terms=v.get('payment_terms_days');d['payment_terms_days']=None
        if terms not in ('',None):
            if isinstance(terms,bool) or not re.fullmatch(r'[0-9]+',str(terms)) or int(terms)>2147483647:raise ValueError('Délai de paiement invalide.')
            d['payment_terms_days']=int(terms)
        rr=[('company_id',company_id)];optional_ref(v,'account_id','accounting.account',rr)
        unique(('party',d['code']));add_extra('operations.party',r,d,rr)
    for r in active['treasury.bank_account']:
        v=r['values']
        if r.get('year') not in ('',None):raise ValueError('Compte bancaire rattaché à un exercice.')
        d={k:req(v,k) for k in ('code','bank_name','account_label')}
        d.update(masked_account_number=opt(v,'masked_account_number'),currency_code=enum(v,'currency_code',CURRENCIES),active=bool_field(v,'active',True))
        rr=[('company_id',company_id)];optional_ref(v,'account_id','accounting.account',rr)
        unique(('bank_account',d['code']));add_extra('treasury.bank_account',r,d,rr)
    statements={}
    for r in active['treasury.bank_statement']:
        v=r['values'];aid=req(v,'bank_account_id');ref(aid,'treasury.bank_account')
        year,_=ref(r.get('year'),'core.fiscal_year');start,end=dt(v,'start_date'),dt(v,'end_date')
        if not year['start_date']<=start<=end<=year['end_date']:raise ValueError('Relevé hors exercice.')
        rr=[('company_id',company_id),('bank_account_id',aid)];pid=optional_ref(v,'period_id','core.period',rr)
        if pid:
            p,pr=ref(pid,'core.period')
            if pr.get('year')!=r.get('year') or not p['start_date']<=start<=end<=p['end_date']:raise ValueError('Relevé hors période.')
        d={'start_date':start,'end_date':end,'opening_balance':amt(v,'opening_balance'),'closing_balance':amt(v,'closing_balance'),'statement_reference':opt(v,'statement_reference')}
        unique(('bank_statement',aid,start,end));add_extra('treasury.bank_statement',r,d,rr);statements[r['id']]=[]
    for r in active['treasury.bank_transaction']:
        v=r['values'];sid=req(v,'statement_id');parent,pr=ref(sid,'treasury.bank_statement');op=dt(v,'operation_date')
        if pr.get('year')!=r.get('year') or not parent['start_date']<=op<=parent['end_date']:raise ValueError('Mouvement bancaire hors contexte du relevé.')
        debit=amt(v,'debit',True,True);credit=amt(v,'credit',True,True)
        # Same explicit one-sided movement convention as the bank engine.
        debit=Decimal(0) if debit is None else debit;credit=Decimal(0) if credit is None else credit
        if (debit>0)==(credit>0):raise ValueError('Un seul sens bancaire positif requis.')
        d={'line_number':posint(v,'line_number'),'operation_date':op,'value_date':dt(v,'value_date',True),'original_label':req(v,'original_label'),'debit':debit,'credit':credit,'reported_balance':amt(v,'reported_balance',True)}
        d.update({k:opt(v,k) for k in ('bank_reference','cheque_number','cash_flow_class','transfer_reference')})
        if d['cash_flow_class'] not in (None,'operating','investing','financing','internal_transfer','unclassified'):raise ValueError('Classe de flux bancaire invalide.')
        rr=[('company_id',company_id),('statement_id',sid)];optional_ref(v,'party_id','operations.party',rr)
        unique(('bank_line',sid,d['line_number']));add_extra('treasury.bank_transaction',r,d,rr);statements[sid].append(d)
    # Draft-only copy: inconsistencies remain explicit in the manifest; never certify a partial statement.
    bank_review={'statements':len(statements),'inconsistent_statements':0,'intermediate_discrepancies':0,'chronology_discrepancies':0}
    for sid,lines in statements.items():
        sv,_=ref(sid,'treasury.bank_statement');balance=sv['opening_balance'];last=None;bad=False
        for line in sorted(lines,key=lambda d:d['line_number']):
            if last is not None and line['operation_date']<last:bank_review['chronology_discrepancies']+=1;bad=True
            last=line['operation_date'];balance+=line['credit']-line['debit']
            if line['reported_balance'] is not None and balance!=line['reported_balance']:bank_review['intermediate_discrepancies']+=1;bad=True
        if balance!=sv['closing_balance']:bad=True
        bank_review['inconsistent_statements']+=int(bad)
    # Commercial bridge: validate the existing server business rules BEFORE
    # transfer. No approval is copied; source status survives only as provenance.
    from .business_cycle import analyze
    commercial_tables=TABLES[-7:]
    commercial_review={'records':sum(len(active[t]) for t in commercial_tables),'issues':0,'validation':'not_applicable'}
    if commercial_review['records']:
        records={}
        for code,rs in state['rows'].items():
            for r in rs:
                if r['id'] in records:raise ValueError('ID pilote dupliqué dans les données commerciales.')
                records[r['id']]=(code,r)
        audit,_,_=analyze(records)
        if audit['issues'] or any(not a['valid'] for a in audit['allocations']):
            raise ValueError('Cycle commercial incohérent : contrôler factures, échéances et lettrage avant transfert.')
        commercial_review['validation']='source_business_rules_checked'
    def rr_company():return [('company_id',company_id)]
    def scope_date(r,v,key,period=False):
        when=dt(v,key);year,_=ref(r.get('year'),'core.fiscal_year')
        if not year['start_date']<=when<=year['end_date']:raise ValueError('Date commerciale hors exercice.')
        if period:
            pid=req(v,'period_id');p,pr=ref(pid,'core.period')
            if pr.get('year')!=r.get('year') or not p['start_date']<=when<=p['end_date']:raise ValueError('Date commerciale hors période.')
        return when
    def base_fx(v):
        cur=enum(v,'currency_code',CURRENCIES)
        # Do not infer an exchange rate from a currency label or an unrelated field.
        if cur!=currency:raise ValueError('Transfert commercial multidevise différé : devise de base requise.')
        fx=amt(v,'fx_rate_to_base',True,True)
        if fx is not None and fx!=1:raise ValueError('Taux de change incompatible avec la devise de base.')
        return cur,Decimal(1)
    for r in active['treasury.cash_account']:
        v=r['values']
        if r.get('year') not in ('',None):raise ValueError('Caisse rattachée à un exercice.')
        d={'code':req(v,'code'),'label':req(v,'label'),'currency_code':enum(v,'currency_code',CURRENCIES)}
        rr=rr_company();optional_ref(v,'account_id','accounting.account',rr)
        unique(('cash_account',d['code']));add_extra('treasury.cash_account',r,d,rr)
    # Original invoices precede their credit notes, even if imported in reverse order.
    for r in sorted(active['operations.invoice'],key=lambda r:(r['values'].get('invoice_kind')=='credit_note',r['id'])):
        v=r['values'];pid=req(v,'party_id');ref(pid,'operations.party');when=scope_date(r,v,'invoice_date',True);cur,fx=base_fx(v)
        d={'direction':enum(v,'direction',{'sale','purchase'}),'invoice_kind':v.get('invoice_kind') or 'invoice','invoice_number':req(v,'invoice_number'),'invoice_date':when,'due_date':dt(v,'due_date',True),'currency_code':cur,'fx_rate_to_base':fx,'reference':opt(v,'reference'),'notes':opt(v,'notes')}
        rr=rr_company()+[('party_id',pid),('period_id',req(v,'period_id'))];optional_ref(v,'original_invoice_id','operations.invoice',rr)
        unique(('invoice',d['direction'],pid,d['invoice_number']));add_extra('operations.invoice',r,d,rr)
    for r in active['operations.invoice_line']:
        v=r['values'];iid=req(v,'invoice_id');_,parent=ref(iid,'operations.invoice')
        if r.get('year')!=parent.get('year'):raise ValueError('Ligne facture hors exercice.')
        d={'line_number':posint(v,'line_number'),'label':req(v,'label'),**{k:amt(v,k,positive=True) for k in ('quantity','unit_price','discount_rate','tax_rate')},'direct_unit_cost':amt(v,'direct_unit_cost',True,True)}
        if not d['quantity'] or d['discount_rate']>1 or d['tax_rate']>1:raise ValueError('Quantité ou taux invalide.')
        totals=invoice_totals(d)
        for k,val in totals.items():
            given=amt(v,k,True,True)
            if given is not None and given!=val:raise ValueError('Montant généré facture incohérent.')
        rr=rr_company()+[('invoice_id',iid)];optional_ref(v,'account_id','accounting.account',rr)
        unique(('invoice_line',iid,d['line_number']))
        add('operations.invoice_line',r,import_values(d),set(d)|{'invoice_id','account_id',*totals},rr)
    for r in active['operations.invoice_due']:
        v=r['values'];iid=req(v,'invoice_id');_,parent=ref(iid,'operations.invoice')
        if r.get('year')!=parent.get('year'):raise ValueError('Échéance hors exercice facture.')
        d={'due_date':dt(v,'due_date'),'amount':amt(v,'amount',positive=True),'sequence_no':posint(v,'sequence_no')}
        if not d['amount']:raise ValueError('Échéance nulle.')
        unique(('invoice_due',iid,d['sequence_no']));add_extra('operations.invoice_due',r,d,rr_company()+[('invoice_id',iid)])
    for r in active['treasury.payment']:
        v=r['values'];when=scope_date(r,v,'payment_date',True);cur,fx=base_fx(v);pid=req(v,'party_id');ref(pid,'operations.party')
        d={'payment_date':when,'cleared_on':dt(v,'cleared_on',True),'direction':enum(v,'direction',{'incoming','outgoing'}),'method':enum(v,'method',{'cash','cheque','transfer','card','other'}),'payment_reference':opt(v,'payment_reference'),'cheque_number':opt(v,'cheque_number'),'amount':amt(v,'amount',positive=True),'currency_code':cur,'fx_rate_to_base':fx,'payment_state':v.get('payment_state') or 'pending','notes':opt(v,'notes')}
        if not d['amount'] or d['cleared_on'] is not None and d['cleared_on']<when:raise ValueError('Montant ou date de règlement invalide.')
        rr=rr_company()+[('party_id',pid),('period_id',req(v,'period_id'))]
        for k,t in [('bank_account_id','treasury.bank_account'),('cash_account_id','treasury.cash_account'),('bank_transaction_id','treasury.bank_transaction')]:optional_ref(v,k,t,rr)
        add_extra('treasury.payment',r,d,rr)
    for r in active['operations.payment_allocation']:
        v=r['values'];iid=req(v,'invoice_id');pid=req(v,'payment_id');ref(iid,'operations.invoice');ref(pid,'treasury.payment')
        d={'allocated_on':scope_date(r,v,'allocated_on'),'invoice_amount':amt(v,'invoice_amount',positive=True),'payment_amount':amt(v,'payment_amount',positive=True),'comment':opt(v,'comment')}
        rr=rr_company()+[('invoice_id',iid),('payment_id',pid)];optional_ref(v,'invoice_due_id','operations.invoice_due',rr)
        if not d['invoice_amount'] or d['invoice_amount']!=d['payment_amount']:raise ValueError('Affectation hors montant/devise autorisés.')
        add_extra('operations.payment_allocation',r,d,rr)
    for r in active['operations.credit_allocation']:
        v=r['values'];iid=req(v,'invoice_id');cid=req(v,'credit_note_id');ref(iid,'operations.invoice');ref(cid,'operations.invoice')
        d={'allocated_on':scope_date(r,v,'allocated_on'),'amount':amt(v,'amount',positive=True)}
        if not d['amount']:raise ValueError('Affectation avoir nulle.')
        add_extra('operations.credit_allocation',r,d,rr_company()+[('invoice_id',iid),('credit_note_id',cid)])
    output={'workspace_id':wid,'source_revision':revision,'source_state_sha256':state_digest(state),'rows':result,'summary':{'eligible':dict(collections.Counter(r['table'] for r in result)),'excluded_forms':dict(excluded),'omitted_nonempty_fields':dict(omitted),'deleted_excluded':sum(bool(r.get('deleted')) for rs in state['rows'].values() for r in rs),'sage_import_batches_excluded':len(state.get('imports',[])),'approvals_transferred':False,'bank_review':bank_review,'commercial_review':commercial_review}}
    if local_sector_override:output['summary']['local_sector_pending']=True
    verify_plan(output)
    return output

def read_plan(source,wid):
    with tempfile.TemporaryDirectory(prefix='diavifin-bridge-') as td:
        snapshot=Path(td)/'source.sqlite3';backup(Path(source),snapshot)
        with closing(sqlite3.connect(snapshot)) as c:
            verify(c);r=c.execute('SELECT revision,state FROM pilot_workspaces WHERE id=?',(wid,)).fetchone()
            if not r:raise ValueError('Dossier source introuvable.')
            return prepare(json.loads(r['state']),wid,r['revision'])

def apply_many_test(plans,url,org_code,*,_extension=None):
    if not plans or len(plans)>50:raise ValueError('Un à cinquante dossiers de recette requis.')
    for p in plans:
        verify_plan(p)
        if _extension is None and (p['summary'].get('local_sector_pending') or p['summary'].get('rc311_extension') or p['summary'].get('rc312_unified')):raise ValueError('Extension RC31.1 obligatoire : transfert partiel interdit.')
    if len({p['workspace_id'] for p in plans})!=len(plans):raise ValueError('Dossier source dupliqué.')
    u=make_url(url)
    if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or u.drivername!='postgresql+psycopg' or not (u.database or '').startswith('diavifin_test_'):
        raise ValueError('Base PostgreSQL jetable diavifin_test_* et accord explicite requis.')
    engine=create_engine(u,hide_parameters=True)
    try:
        with engine.begin() as c:
            if c.execute(text('SELECT current_database()')).scalar_one()!=u.database:raise ValueError('Identité de la base cible incorrecte.')
            if any(n.startswith('pilot_') for n in inspect(c).get_table_names(schema='public')):raise ValueError('Cible normalisée mélangée avec le pilote; utiliser une base séparée.')
            c.execute(text('LOCK TABLE core.organization IN ACCESS EXCLUSIVE MODE'))
            if c.execute(text('SELECT count(*) FROM core.organization')).scalar_one()!=0:raise ValueError('Base cible non vide.')
            c.execute(text('CREATE SCHEMA pilot_bridge'))
            c.execute(text('CREATE TABLE pilot_bridge.projection_manifest (workspace_id text PRIMARY KEY, company_id bigint NOT NULL UNIQUE REFERENCES core.company(id), source_revision integer NOT NULL CHECK(source_revision>=0), source_state_sha256 char(64) NOT NULL, summary jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(workspace_id,company_id))'))
            c.execute(text('CREATE TABLE pilot_bridge.source_map (workspace_id text NOT NULL REFERENCES pilot_bridge.projection_manifest(workspace_id) DEFERRABLE INITIALLY DEFERRED, source_revision integer NOT NULL, source_id text NOT NULL, target_table text NOT NULL, target_id bigint NOT NULL, source_status text NOT NULL, row_sha256 char(64) NOT NULL, PRIMARY KEY(workspace_id,source_id), UNIQUE(target_table,target_id))'))
            org=c.execute(text('INSERT INTO core.organization(code,name) VALUES (:code,:name) RETURNING id'),{'code':org_code,'name':'Recette synthétique DIAVIFIN'}).scalar_one()
            results=[]
            for plan in plans:
                ids={};company_target=None
                for row in plan['rows']:
                    table=row['table']
                    values=dict(row['values']);values.update({k:ids[rid] for k,rid in row['references'].items()})
                    if table=='core.company':values['organization_id']=org
                    # Read back the inserted columns in the same SQL transaction.
                    # Any cast/truncation or generated balance mismatch aborts the entire transfer.
                    check_columns=list(values)+(['closing_debit','closing_credit'] if table=='accounting.balance_line' else list(invoice_totals(values)) if table=='operations.invoice_line' else [])
                    sql=f"INSERT INTO {table} ({','.join(values)}) VALUES ({','.join(':'+k for k in values)}) RETURNING id,{','.join(check_columns)}"
                    inserted=c.execute(text(sql),values).mappings().one();target=inserted['id']
                    for k,v in values.items():
                        if inserted[k]!=v:raise ValueError('Valeur cible différente après insertion: '+table+'.'+k)
                    if table=='accounting.balance_line':
                        net=values['opening_debit']-values['opening_credit']+values['movement_debit']-values['movement_credit']
                        if inserted['closing_debit']!=max(net,Decimal(0)) or inserted['closing_credit']!=max(-net,Decimal(0)):raise ValueError('Clôture générée SQL incohérente.')
                    if table=='operations.invoice_line' and any(inserted[k]!=v for k,v in invoice_totals(values).items()):raise ValueError('Montants générés SQL différents du calcul source.')
                    ids[row['source_id']]=target
                    if table=='core.company':company_target=target
                    c.execute(text('INSERT INTO pilot_bridge.source_map VALUES (:wid,:rev,:sid,:tab,:tid,:status,:sha)'),{'wid':plan['workspace_id'],'rev':plan['source_revision'],'sid':row['source_id'],'tab':table,'tid':target,'status':row['source_status'],'sha':row['sha256']})
                if _extension is not None:
                    _extension(c,plan,ids,org,company_target)
                c.execute(text('INSERT INTO pilot_bridge.projection_manifest(workspace_id,company_id,source_revision,source_state_sha256,summary) VALUES (:wid,:co,:rev,:sha,CAST(:summary AS jsonb))'),{'wid':plan['workspace_id'],'co':company_target,'rev':plan['source_revision'],'sha':plan['source_state_sha256'],'summary':json.dumps(plan['summary'],ensure_ascii=False,allow_nan=False)})
                results.append({'status':'synthetic_import_committed','mapped':len(ids),**plan['summary']})
            return results
    finally:engine.dispose()

def apply_test(plan,url,org_code):
    return apply_many_test([plan],url,org_code)[0]

def main():
    p=argparse.ArgumentParser(description='Préparer un transfert de dix-neuf tables normalisées (recette uniquement).');p.add_argument('--source',required=True,type=Path);p.add_argument('--workspace',required=True,action='append');p.add_argument('--apply-synthetic',action='store_true');p.add_argument('--organization-code',default='DIAVIFIN_RECIPE');a=p.parse_args()
    plans=[read_plan(a.source,wid) for wid in a.workspace]
    report=apply_many_test(plans,os.environ['DIAVIFIN_TEST_DATABASE_URL'],a.organization_code) if a.apply_synthetic else [{'status':'dry_run_no_target_write','workspace_id':plan['workspace_id'],**plan['summary']} for plan in plans]
    print(json.dumps(report,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
