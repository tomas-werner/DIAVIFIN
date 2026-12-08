"""V4 RC8: a revision-bound operational BI extraction, not a consolidation."""
import csv
import io
import json
import zipfile
from hashlib import sha256
from collections import Counter
from decimal import Decimal
from fastapi import APIRouter, Depends, Response
from pydantic import Field, StrictInt
from . import (collaboration as c, accounting_ledger as ledger, business_cycle as cycle,
               vat_register as vat, asset_register as assets, bank_controls as bank,
               import_center as imports, sage_intake as sage, financial_analysis as fa,
               direction_cockpit as cockpit, accounting_reference as ref, bi_portfolio as bi)

router = APIRouter(prefix='/api/collab/operational-bi', tags=['operational-bi'])
VERSION = 'diavifin.operational-bi.v1'
NOTE = ('Extraction du registre pilote actuel, par dossier et exercice. Les statuts sont actuels, '
        'non reconstitues a la date de cloture. Journal controle partiel; balance approuvee seulement. '
        'Encours des factures de cet exercice a sa fin (affectations interexercices prises en compte). '
        'TVA documentaire, jamais exigible/deductible certifiee. Banque documentaire, non solde de tresorerie certifie. '
        'Immobilisations: registre permanent actuel, non VNC historique. RC15 optionnel: periode et preuve distinctes. '
        'Aucun total multisociete, aucune conversion, aucun cumul des extractions ni somme de ratios.')
MAX_ROWS = 30000
SCHEMA = {k: v.split() for k, v in {
    'Sources':'source_id workspace_id workspace_label company_id company year_id start end currency revision receipt_id analytical_start analytical_end analytical_approved analytical_digest',
    'Journal':'source_id line_key entry_key entry_id line_number date journal entry_number piece status account_id account_code account_name label debit credit sage_batch_id',
    'Balance':'source_id account_id code name opening_debit opening_credit movement_debit movement_credit closing_debit closing_credit',
    'Factures':'source_id invoice_key invoice_id number party_id direction kind date currency status eligible net tax gross settled open overdue',
    'Reglements':'source_id payment_id reference party_id direction currency date cleared_on status state amount eligible allocated unallocated',
    'TVA':'source_id invoice_key line_id date direction control rate net vat gross',
    'Releves':'source_id statement_key statement_id bank_account_id start_date end_date status opening_balance closing_balance calculated_closing balance_control',
    'Banque':'source_id transaction_id statement_key line_number operation_date value_date status original_label bank_reference cheque_number debit credit reported_balance',
    'Immobilisations':'source_id asset_id code name category status acquisition_date commissioning_date cost residual opening_depreciation opening_impairment months proposal_eligible movement_count',
    'Imports':'source_id batch_id kind source_reference source_sha256 created_count matched_count',
    'Indicateurs':'source_id code label unit value reason formula',
    'Etats':'source_id line_code statement_type side line_label unit amount',
    'Alertes':'source_id domain code record_id message',
}.items()}
KEYS = {'Sources':['source_id'], 'Journal':['line_key'], 'Balance':['source_id','account_id'],
        'Factures':['invoice_key'], 'Reglements':['source_id','payment_id'], 'TVA':['source_id','line_id'],
        'Releves':['statement_key'], 'Banque':['source_id','transaction_id'],
        'Immobilisations':['source_id','asset_id'], 'Imports':['source_id','batch_id'],
        'Indicateurs':['source_id','code'], 'Etats':['source_id','line_code']}
RELATIONS = [[name,['source_id'],'Sources',['source_id']] for name in SCHEMA if name != 'Sources'] + [
    ['TVA',['source_id','invoice_key'],'Factures',['source_id','invoice_key']],
    ['Banque',['source_id','statement_key'],'Releves',['source_id','statement_key']]]
# Exact decimal text, intentionally no binary-float conversion in this export.
AMOUNTS = {'Journal':['debit','credit'], 'Balance':SCHEMA['Balance'][4:],
           'Factures':['net','tax','gross','settled','open','overdue'],
           'Reglements':['amount','allocated','unallocated'], 'TVA':['rate','net','vat','gross'],
           'Releves':['opening_balance','closing_balance','calculated_closing'], 'Banque':['debit','credit','reported_balance'],
           'Immobilisations':['cost','residual','opening_depreciation','opening_impairment'], 'Indicateurs':['value'], 'Etats':['amount']}

class Selection(ref.Strict):
    workspace_id: bi.Ident
    revision: StrictInt = Field(ge=0, le=2147483646)
    year_id: bi.Ident
    receipt_id: bi.Ident | None = None

class Request(ref.Strict):
    selections: list[Selection] = Field(min_length=1, max_length=6)

class Export(Request):
    expected_digest: str = Field(pattern=r'^[a-f0-9]{64}$')


def scoped(space):
    cid = space['company_id']
    state = json.loads(space['state'])
    rec = c.record_map(state)
    if len(rec) > MAX_ROWS:
        ref.fail('Dossier trop volumineux pour cette extraction de recette.', 413)
    return state, {rid:(form,row) for rid,(form,row) in rec.items()
                   if (rid == cid if form == ledger.COMPANY else row.get('company') == cid)}


def options_for(space):
    _, rec = scoped(space)
    years = [{'id':rid, 'label':ledger.val(row,'label'), 'start':ledger.val(row,'start_date'), 'end':ledger.val(row,'end_date')}
             for rid,(form,row) in rec.items() if form == ledger.FY and ledger.active(row)]
    return {**cockpit.source_options(space), 'years':sorted(years,key=lambda x:(x['start'] or '',x['id']),reverse=True)}


@router.get('/workspaces')
def workspaces(response:Response, user=Depends(c.require_user)):
    response.headers['Cache-Control'] = 'no-store'
    return bi.workspaces(user)


@router.get('/workspaces/{wid}')
def options(wid:str, response:Response, user=Depends(c.require_user)):
    response.headers['Cache-Control'] = 'no-store'
    with c.engine().begin() as conn:
        space,_ = c.indexed_read(conn,wid,user)
        return options_for(space)


def extract(space, s, tables):
    if space['revision'] != s.revision:
        ref.fail('Dossier modifie : recharger les sources avant extraction.',409)
    state, rec = scoped(space)
    cid = space['company_id']
    company = ledger.row(ledger.COMPANY,rec,cid,cid)
    fy = ledger.row(ledger.FY,rec,s.year_id,cid)
    start,end = [cycle.iso(ledger.val(fy,k)) for k in ('start_date','end_date')]
    currency = ledger.val(company,'currency_code')
    if not start or not end or start>end or currency!='MAD':
        ref.fail('Exercice valide et devise de base MAD requis pour la recette RC8.')
    sid = ref.digest([space['id'],s.year_id])
    def emit(name, /, **row):
        tables[name].append({k: (sid if k=='source_id' else row.get(k)) for k in SCHEMA[name]})
    def alert(domain,code,record_id,message):
        emit('Alertes',domain=domain,code=code,record_id=record_id,message=message)
    src=dict(workspace_id=space['id'],workspace_label=space['label'],company_id=cid,
             company=ledger.val(company,'legal_name'),year_id=s.year_id,start=str(start),end=str(end),
             currency=currency,revision=s.revision,receipt_id=s.receipt_id)
    if s.receipt_id:
        meta,statements,_ = fa.read_source(state,rec,s.receipt_id)
        if meta['company_id']!=cid or meta['year_id']!=s.year_id or meta['currency']!=currency:
            ref.fail('Recu analytique hors exercice, devise ou societe.')
        src.update(analytical_start=meta['period_start'],analytical_end=meta['period_end'],
                   analytical_approved=meta['source_approved'],analytical_digest=meta['source_digest'])
        for r in fa.metrics(statements):
            emit('Indicateurs',**r)
        for r in statements:
            emit('Etats',**r)
    else:
        alert('finance','NO_ANALYTICAL_SOURCE',None,'Aucun recu RC15 selectionne; ratios non extraits.')
    emit('Sources',**src)
    # Reuse the existing accounting report: the balance shares the same pass as the journal.
    sage.verify_journal_receipts(rec)
    lr = ledger.report(rec,cid,s.year_id,limit=MAX_ROWS+1,view='journal',include_balance=True)
    for entry in lr['items']:
        ek=ref.digest([sid,entry['id']])
        for line in entry['lines']:
            emit('Journal',**{**line,'line_key':ref.digest([ek,line['line_number']]),'entry_key':ek,'entry_id':entry['id'],
                 'date':entry['accounting_date'],'journal':entry['journal'],'entry_number':entry['entry_number'],
                 'piece':entry.get('piece_reference'),'status':entry['status'],
                 'sage_batch_id':(entry.get('sage_source') or {}).get('batch_id')})
    for r in lr['balance_items']:
        emit('Balance',**r)
    alert('journal','PARTIAL_LEDGER',None,'Ecritures controlees uniquement; balance limitee aux ecritures approuvees.')
    if lr['legacy_count']:
        alert('journal','LEGACY_EXCLUDED',None,f"{lr['legacy_count']} ecritures historiques non controlees exclues.")
    commercial,_,_ = cycle.analyze(rec,end)
    for name,key in (('Factures','invoices'),('Reglements','payments')):
        for r in commercial[key]:
            if rec[r['id']][1].get('year') != s.year_id:
                continue
            if name=='Factures':emit(name,invoice_key=ref.digest([sid,r['id']]),invoice_id=r['id'],**r)
            else:emit(name,payment_id=r['id'],**r)
    for r in commercial['issues']:
        if r['record_id'] in rec and rec[r['record_id']][1].get('year')==s.year_id:
            alert('commercial',r['code'],r['record_id'],r['message'])
    fiscal=vat.report(rec,cid,vat.Request(revision=s.revision,year_id=s.year_id,start=str(start),end=str(end)))
    for r in fiscal['lines']:
        emit('TVA',invoice_key=ref.digest([sid,r['invoice_id']]),**r)
    for r in fiscal['issues']:
        alert('tva',r['code'],r['record_id'],r['message'])
    # Bank rows are documentary records, NOT inferred cash balances. Validate numeric and parent context.
    statements={}
    bank_rows={}
    statement_output={}
    for rid,(form,row) in rec.items():
        if form!='treasury.bank_statement' or not ledger.active(row) or row.get('year')!=s.year_id:continue
        v=row['values'];parent=bank.ref(rec,v.get('bank_account_id'),'treasury.bank_account',row,False)
        if ledger.val(parent,'currency_code')!=currency or not start<=bank.day(v['start_date'])<=bank.day(v['end_date'])<=end:
            ref.fail('Releve bancaire hors contexte RC8.',409)
        statements[rid]=v
        bank_rows[rid]=[]
        emit('Releves',**{**v,'statement_key':ref.digest([sid,rid]),'statement_id':rid,'status':row['status'],
             'opening_balance':cycle.fmt(bank.amt(v.get('opening_balance'))),'closing_balance':cycle.fmt(bank.amt(v.get('closing_balance')))})
        statement_output[rid]=tables['Releves'][-1]
    for rid,(form,row) in rec.items():
        if form!='treasury.bank_transaction' or not ledger.active(row) or row.get('year')!=s.year_id:continue
        v=row['values'];p=statements.get(v.get('statement_id'))
        if not p or not bank.day(p['start_date'])<=bank.day(v['operation_date'])<=bank.day(p['end_date']):
            ref.fail('Mouvement bancaire hors releve RC8.',409)
        bank.movement(v,True)
        bank_rows[v['statement_id']].append(v)
        amounts={k:cycle.fmt(bank.amt(v.get(k),Decimal(0))) for k in ('debit','credit')}
        amounts['reported_balance']=cycle.fmt(bank.amt(v['reported_balance'])) if v.get('reported_balance') not in (None,'') else None
        emit('Banque',**{**v,**amounts,'statement_key':ref.digest([sid,v['statement_id']]),'transaction_id':rid,'status':row['status']})
    for rid, values in statements.items():
        running=bank.amt(values['opening_balance'])
        numbers=set(); previous=None; ok=True
        try:
            ordered=sorted(bank_rows[rid],key=lambda r:int(r['line_number']))
        except (ValueError,TypeError,KeyError):
            ref.fail('Numerotation bancaire invalide.',409)
        for v in ordered:
            number=int(v['line_number']); when=bank.day(v['operation_date'])
            if number<=0 or number in numbers or (previous and when<previous):ok=False
            numbers.add(number);previous=when
            running+=bank.movement(v,True)
            if v.get('reported_balance') not in (None,'') and bank.amt(v['reported_balance'])!=running:ok=False
        ok=ok and running==bank.amt(values['closing_balance'])
        statement_output[rid].update(calculated_closing=cycle.fmt(running),balance_control='MATCH' if ok else 'MISMATCH')
        if not ok:alert('banque','STATEMENT_MISMATCH',rid,'Solde ou sequence documentaire incoherente; ne pas utiliser comme solde valide.')
    # Permanent inventory, current state, not a fiscal-period asset balance.
    if sum(form==assets.ASSET and ledger.active(row) for form,row in rec.values())>500:
        ref.fail('Registre immobilisations trop volumineux pour cette recette.',413)
    for r in assets.inventory(rec,cid):
        emit('Immobilisations',asset_id=r['id'],**r)
        for message in r['issues']+r['proposal_blockers']:
            alert('immobilisations','ASSET_REVIEW',r['id'],message)
    for rid,m in imports.verify_receipts(rec).items():
        if m['year_id']==s.year_id:
            emit('Imports',batch_id=rid,kind=m['kind'],source_reference=m['source_reference'],source_sha256=m['source_sha256'],created_count=len(m['created']),matched_count=m['matched'])
    # Sage receipts remain a separate grain: source SHA and journal rows, no double count of recovered balance.
    for rid,(form,row) in rec.items():
        m=sage.receipt(row) if form=='imports.batch' and row.get('year')==s.year_id else None
        if m and ledger.active(row):
            emit('Imports',batch_id=rid,kind='sage_journal' if m.get('journal_manifest') else 'sage_balance',source_sha256=m['sha256'],created_count=None,matched_count=None)


def validate(tables):
    for name,keys in KEYS.items():
        values=[tuple(r[k] for k in keys) for r in tables[name]]
        if any(any(v is None or v=='' for v in key) for key in values) or len(values)!=len(set(values)):
            ref.fail('Cles BI incoherentes : '+name,409)
    for child,ck,parent,pk in RELATIONS:
        valid={tuple(r[k] for k in pk) for r in tables[parent]}
        if any(tuple(r[k] for k in ck) not in valid for r in tables[child]):
            ref.fail('Relations BI incoherentes : '+child,409)


def dataset(body,user):
    sels=sorted(body.selections,key=lambda x:x.workspace_id)
    if len({s.workspace_id for s in sels})!=len(sels):
        ref.fail('Un seul exercice par dossier dans une extraction.')
    tables={k:[] for k in SCHEMA}
    with c.engine().begin() as conn:
        spaces=[c.indexed_read(conn,s.workspace_id,user)[0] for s in sels]
        for space,s in zip(spaces,sels):
            extract(space,s,tables)
            if sum(map(len,tables.values()))>MAX_ROWS:
                ref.fail('Extraction trop volumineuse : reduire les dossiers.',413)
        validate(tables)
    # Sort independently of state insertion order, making repeat exports reproducible.
    for rows in tables.values():rows.sort(key=lambda r: json.dumps(r,sort_keys=True,ensure_ascii=False))
    fingerprint=ref.digest({'version':VERSION,'tables':tables,'note':NOTE})
    counts={k:len(v) for k,v in tables.items()}
    summary=[]
    for source in tables['Sources']:
        sid=source['source_id']
        summary.append({**source,'counts':{k:sum(r['source_id']==sid for r in rows) for k,rows in tables.items() if k!='Sources'},
                        'journal_status':dict(Counter(r['status'] for r in tables['Journal'] if r['source_id']==sid))})
    return dict(version=VERSION,digest=fingerprint,note=NOTE,row_counts=counts,summary=summary,tables=tables)


@router.post('/report',dependencies=[Depends(c.write_guard)])
def report(body:Request,response:Response,user=Depends(c.require_user)):
    response.headers['Cache-Control']='no-store'
    d=dataset(body,user)
    return {k:v for k,v in d.items() if k!='tables'}


def archive(d):
    buf=io.BytesIO()
    hashes={}
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        for name,fields in SCHEMA.items():
            stream=io.StringIO(newline='');writer=csv.writer(stream,delimiter=';',lineterminator='\r\n',quoting=csv.QUOTE_ALL)
            writer.writerow(['dataset_digest',*fields])
            for row in d['tables'][name]:
                vals=[]
                for k in fields:
                    v=row[k]
                    if k in AMOUNTS.get(name,[]) and v is not None:
                        n=Decimal(v)
                        if not n.is_finite():ref.fail('Montant BI invalide.',409)
                        vals.append(format(n,'f'))
                    else:vals.append(bi.csv_cell(v))
                writer.writerow([d['digest'],*vals])
            payload=('\ufeff'+stream.getvalue()).encode('utf-8')
            hashes[name+'.csv']=sha256(payload).hexdigest()
            z.writestr(name+'.csv',payload)
        z.writestr('manifest.json',json.dumps(dict(version=VERSION,digest=d['digest'],note=NOTE,row_counts=d['row_counts'],schema=SCHEMA,keys=KEYS,relationships=RELATIONS,exact_decimal_columns=AMOUNTS,csv_sha256=hashes),ensure_ascii=False,indent=2))
    return buf.getvalue()


@router.post('/export',dependencies=[Depends(c.write_guard)])
def export(body:Export,user=Depends(c.require_user)):
    d=dataset(body,user)
    if d['digest']!=body.expected_digest:ref.fail('Extraction obsolete : recalculer le rapport.',409)
    return Response(archive(d),media_type='application/zip',headers={'Cache-Control':'no-store','Content-Disposition':'attachment; filename="DIAVIFIN_Operational_BI.zip"'})
