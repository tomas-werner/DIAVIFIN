"""RC28.2: read-only cross-module evidence graph. Never infer matches or sum cash twice."""
from collections import Counter, defaultdict
from datetime import date
import csv, io, json
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from . import collaboration as c, business_cycle as b, real_estate as re, accounting_ledger as l, accounting_proposals as ap, sage_exchange as sx

router=APIRouter(prefix='/api/collab',tags=['cycle-trace'])
MAX_RECORDS=50000
MAX_LINKS=100000
FIELDS={
 'pieces': 'kind id reference party currency date workflow state amount open_amount verified_received advance_status advance_remaining daam_received notary_balance cheque_number bank_movement_id bank_link_state reconciliation_ids invoice_ids payment_ids property_ids proposal_id proposal_status reversal_ids sage_state package_id ack_id'.split(),
 'links': 'relation source_id source_type source_status target_id target_type target_status date amount currency evidence'.split(),
 'issues': 'module code record_id message'.split(),
}
# Explicit foreign-key-like links only; no matching on labels, cheque or document number.
SPECS={
 b.INV:[('party_id',b.PARTY,'invoice_party'),('original_invoice_id',b.INV,'credit_origin'),('project_id','core.project','invoice_project'),('contract_id','operations.contract','invoice_contract'),('cost_center_id','core.cost_center','invoice_cost_center')],
 b.LINE:[('invoice_id',b.INV,'invoice_line'),('account_id',l.ACCOUNT,'invoice_line_account'),('cost_center_id','core.cost_center','invoice_line_cost_center'),('project_id','core.project','invoice_line_project')],
 b.DUE:[('invoice_id',b.INV,'invoice_due')],
 b.PAY:[('party_id',b.PARTY,'payment_party'),('bank_account_id','treasury.bank_account','payment_bank'),('cash_account_id','treasury.cash_account','payment_cash'),('bank_transaction_id','treasury.bank_transaction','payment_bank_movement')],
 b.ALLOC:[('invoice_id',b.INV,'payment_allocation_invoice'),('payment_id',b.PAY,'payment_allocation_payment'),('invoice_due_id',b.DUE,'payment_allocation_due')],
 b.CREDIT:[('invoice_id',b.INV,'credit_allocation_invoice'),('credit_note_id',b.INV,'credit_allocation_credit')],
 re.PROGRAM:[('project_id','core.project','program_project')],
 re.UNIT:[('program_id',re.PROGRAM,'unit_program')],
 re.SALE:[('unit_id',re.UNIT,'sale_unit'),('buyer_party_id',b.PARTY,'sale_buyer'),('invoice_id',b.INV,'sale_invoice'),('contract_id','operations.contract','sale_contract')],
 re.PAY:[('sale_id',re.SALE,'property_payment_sale'),('payment_id',b.PAY,'property_payment_treasury')],
 b.PARTY:[('account_id',l.ACCOUNT,'party_account')],
 'operations.contract':[('party_id',b.PARTY,'contract_party'),('project_id','core.project','contract_project')],
 'core.project':[('cost_center_id','core.cost_center','project_cost_center')],
 'treasury.bank_account':[('account_id',l.ACCOUNT,'bank_account_ledger')],
 'treasury.cash_account':[('account_id',l.ACCOUNT,'cash_account_ledger')],
 'treasury.bank_statement':[('bank_account_id','treasury.bank_account','statement_bank')],
 'treasury.bank_transaction':[('statement_id','treasury.bank_statement','movement_statement')],
 'treasury.reconciliation':[('bank_transaction_id','treasury.bank_transaction','reconciliation_bank'),('journal_line_id',l.LINE,'reconciliation_book')],
 l.ENTRY:[('journal_id',l.JOURNAL,'entry_journal'),('period_id',l.PERIOD,'entry_period')],
 l.LINE:[('entry_id',l.ENTRY,'journal_line_entry'),('account_id',l.ACCOUNT,'journal_line_account'),('cost_center_id','core.cost_center','journal_line_cost_center'),('project_id','core.project','journal_line_project')],
}


def report(records,cid,cutoff):
    if len(records)>MAX_RECORDS:raise HTTPException(422,'Dossier trop volumineux pour la revue transversale du pilote.')
    # Strict scope even when called outside the authenticated route. No leaked target ids.
    scoped={rid:(code,r) for rid,(code,r) in records.items() if (rid==cid if code==l.COMPANY else r.get('company')==cid)}
    rec={rid:(code,r) for rid,(code,r) in scoped.items() if not r.get('deleted')}
    # Exchange verifier expects the full scoped register, including retired records when checking receipts.
    try:packages,acks,_,_,_=sx.verify_receipts(scoped)
    except ValueError as exc:raise HTTPException(409,'Preuves Sage incohérentes : contrôler le registre des échanges.') from exc
    commercial,_,_=b.analyze(rec,cutoff);estate=re.analyze(rec,cutoff)
    entries,lines=l.group(rec)
    issues=[];links=[];pieces=[];proposals=defaultdict(list);reversals=defaultdict(list);exchange={}
    def issue(module,code,rid,message):issues.append(dict(module=module,code=code,record_id=rid,message=message))
    for module,data in [('commercial',commercial),('immobilier',estate)]:
        for x in data['issues']:issue(module,x['code'],x['record_id'],x['message'])
    def edge(rid,tid,target_code,relation,when=None,amount=None,currency=None,evidence='reference_declaree'):
        src=rec.get(rid);dst=rec.get(tid) if isinstance(tid,str) else None
        if not src:return False
        if not dst or dst[0]!=target_code:
            issue('relations','INVALID_REFERENCE',rid,'Référence absente, inactive ou hors périmètre : '+relation);return False
        links.append(dict(relation=relation,source_id=rid,source_type=src[0],source_status=src[1]['status'],target_id=tid,target_type=dst[0],target_status=dst[1]['status'],date=when,amount=amount,currency=currency,evidence=evidence))
        if len(links)>MAX_LINKS:raise HTTPException(422,'Trop de relations pour cette revue pilote.')
        return True
    allocation={x['id']:x for x in commercial['allocations']}
    comp=rec.get(cid);base_currency=comp[1]['values'].get('currency_code') if comp else None
    for rid,(code,r) in rec.items():
        v=r['values'];when=None;amount=None;currency=None;evidence='reference_declaree'
        if code in (b.ALLOC,b.CREDIT):
            x=allocation.get(rid)
            if x:
                when=x['date'];amount=x['amount'];inv=rec.get(x['invoice_id']);currency=inv[1]['values'].get('currency_code') if inv and inv[0]==b.INV else None
                evidence='affectation_valide_approuvee_a_coupure' if x['valid'] and x['status']=='approved' and b.iso(when) and b.iso(when)<=cutoff else 'affectation_non_effective_ou_invalide'
        elif code=='treasury.reconciliation':
            when=v.get('matched_on');amount=b.fmt(b.d(v.get('matched_amount_base')));currency=base_currency;evidence='rapprochement_declare_non_certifie'
        elif code==b.PAY:
            when=v.get('cleared_on');amount=b.fmt(b.d(v.get('amount')));currency=v.get('currency_code')
        # Do not expose monetary values on multiple edges other than their explicit context; edge amounts are non-additive.
        for field,target,relation in SPECS.get(code,[]):
            tid=v.get(field)
            if tid not in (None,''):edge(rid,tid,target,relation,when,amount,currency,evidence)
    for eid,e in entries.items():
        if e.get('ledger_reversal_of'):
            if edge(eid,e['ledger_reversal_of'],l.ENTRY,'counter_entry',l.val(e,'accounting_date'),evidence='contrepassation_controlee'):reversals[e['ledger_reversal_of']].append(eid)
        mark=e.get(ap.MARK)
        if not isinstance(mark,dict):continue
        kind=mark.get('source_kind');sid=mark.get('source_id');target={'invoice':b.INV,'payment':b.PAY}.get(kind)
        if not target or mark.get('schema')!=ap.VERSION or mark.get('sha256')!=ap.digest({k:v for k,v in mark.items() if k!='sha256'}):
            issue('comptabilite','INVALID_PROPOSAL',eid,'Provenance de proposition non vérifiable.');continue
        if edge(eid,sid,target,'proposal_origin',l.val(e,'accounting_date'),evidence='provenance_hachee_du_pilote'):
            proposals[sid].append(eid)
    for pid,(r,p) in packages.items():
        ack=acks.get(pid);aid=ack[0]['id'] if ack else None
        if aid:edge(aid,pid,sx.BATCH,'sage_return_package',evidence='retour_atteste')
        for eid in p['entry_hashes']:
            if edge(pid,eid,l.ENTRY,'sage_package_entry',evidence='lot_rapproche_atteste' if ack else 'lot_prepare_retour_non_atteste'):
                exchange[eid]=(pid,aid)
    # Cross-references by exact identifiers; allocations are not assumed to be cash receipt evidence.
    invoices_by_payment=defaultdict(set);payments_by_invoice=defaultdict(set);property_by_invoice=defaultdict(set);property_by_payment=defaultdict(set);payments_by_sale=defaultdict(set);recon_by_bank=defaultdict(list);payments_by_bank=defaultdict(set)
    for x in commercial['allocations']:
        if x['type']=='payment' and x['valid']:
            invoices_by_payment[x['source_id']].add(x['invoice_id']);payments_by_invoice[x['invoice_id']].add(x['source_id'])
    for rid,(code,r) in rec.items():
        v=r['values']
        if code==re.SALE and b.sid(v.get('invoice_id')) in rec and rec[v['invoice_id']][0]==b.INV:property_by_invoice[v['invoice_id']].add(rid)
        if code==re.PAY:
            pid=b.sid(v.get('payment_id'));sid=b.sid(v.get('sale_id'))
            if pid in rec and rec[pid][0]==b.PAY:
                property_by_payment[pid].add(rid)
                if sid in rec and rec[sid][0]==re.SALE:payments_by_sale[sid].add(pid)
        if code==b.PAY and b.sid(v.get('bank_transaction_id')):payments_by_bank[v['bank_transaction_id']].add(rid)
        if code=='treasury.reconciliation' and b.sid(v.get('bank_transaction_id')):recon_by_bank[v['bank_transaction_id']].append(r)
    def ids(values):return ';'.join(sorted(values)) or None
    def piece(kind,x,**kw):
        rid=x['id'];p={k:None for k in FIELDS['pieces']};p.update(kind=kind,id=rid,**kw)
        proposals_for_piece=proposals.get(rid,[])
        if len(proposals_for_piece)>1:issue('comptabilite','MULTIPLE_PROPOSALS',rid,'Plusieurs propositions actives : vérifier le registre.')
        elif proposals_for_piece:
            eid=proposals_for_piece[0];e=entries[eid];pid,aid=exchange.get(eid,(None,None));p.update(proposal_id=eid,proposal_status=e['status'],reversal_ids=';'.join(sorted(reversals.get(eid,[]))) or None,sage_state='reconciled_attested' if aid else 'prepared' if pid else 'not_prepared',package_id=pid,ack_id=aid)
        elif kind in ('invoice','payment') and x.get('eligible') and x.get('currency')=='MAD':
            issue('comptabilite','NO_CONTROLLED_PROPOSAL',rid,'Aucune proposition contrôlée liée ; vérifier avant création pour éviter une double comptabilisation.')
        pieces.append(p)
    for x in commercial['invoices']:
        piece('invoice',x,reference=x['number'],party=x['party'],currency=x['currency'],date=x['date'],workflow=x['status'],state=x['kind'],amount=x['gross'],open_amount=x['open'],payment_ids=ids(payments_by_invoice[x['id']]),property_ids=ids(property_by_invoice[x['id']]))
    for x in commercial['payments']:
        r=rec[x['id']][1];v=r['values'];bid=b.sid(v.get('bank_transaction_id'));bank=rec.get(bid);has_bank=bool(bank and bank[0]=='treasury.bank_transaction');recons=recon_by_bank[bid] if has_bank else [];recon_ids=ids(r['id'] for r in recons if rec.get(b.sid(r['values'].get('journal_line_id')),(None,))[0]==l.LINE)
        state='cash_declared' if v.get('method')=='cash' else 'no_bank_link' if not has_bank else 'shared_bank_movement' if len(payments_by_bank[bid])>1 else 'bank_with_reconciliation_links' if recon_ids else 'bank_link_only'
        piece('payment',x,reference=x['reference'],party=x['party'],currency=x['currency'],date=x['date'],workflow=x['status'],state=x['state'],amount=x['amount'],open_amount=x['unallocated'],cheque_number=v.get('cheque_number'),bank_movement_id=bid if has_bank else None,bank_link_state=state,reconciliation_ids=recon_ids,invoice_ids=ids(invoices_by_payment[x['id']]),property_ids=ids(property_by_payment[x['id']]))
        if x['eligible'] and v.get('method')=='cheque' and not b.valid_text(v.get('cheque_number')):issue('banque','NO_CHEQUE_REFERENCE',x['id'],'Numéro de chèque non renseigné.')
        if x['eligible'] and has_bank and not recon_ids:issue('banque','NO_RECONCILIATION_LINK',x['id'],'Mouvement lié, mais aucune relation vers une ligne comptable de rapprochement.')
        if x['eligible'] and v.get('method')!='cash' and not v.get('bank_transaction_id'):issue('banque','NO_BANK_LINK',x['id'],'Règlement déclaré effectif sans lien vers un mouvement bancaire.')
    for x in estate['sales']:
        piece('property_sale',x,reference=' / '.join(v for v in (x['unit_code'],x['land_title'],x['notary_reference']) if v),party=x['buyer'],currency=estate['currency'],workflow=x['workflow'],state=x['state'],amount=x['price'],verified_received=x['company_received'],advance_status=x['advance_status'],advance_remaining=x['advance_remaining'],daam_received=x['daam_received'],notary_balance=x['notary_balance'],invoice_ids=ids([rec[x['id']][1]['values']['invoice_id']]) if b.sid(rec[x['id']][1]['values'].get('invoice_id')) in rec and rec[rec[x['id']][1]['values']['invoice_id']][0]==b.INV else None,payment_ids=ids(payments_by_sale[x['id']]))
    sales={x['id']:x for x in estate['sales']}
    for x in estate['payments']:
        sale=sales.get(x['sale_id'],{});piece('property_payment',x,reference=' / '.join(v for v in (sale.get('unit_code'),sale.get('land_title'),x['cheque_number'],x['notary_reference']) if v),party=sale.get('buyer'),currency=estate['currency'],date=x['received_on'],workflow=x['status'],state=x['category'],amount=x['declared_received'],verified_received=x['verified_received'],notary_balance=x['notary_balance'],cheque_number=x['cheque_number'],payment_ids=x['payment_id'],property_ids=x['sale_id'])
    pieces.sort(key=lambda x:(x['kind'],x['id']));links.sort(key=lambda x:(x['relation'],x['source_id'],x['target_id']));issues.sort(key=lambda x:(x['module'],x['code'],x['record_id'],x['message']))
    return dict(as_of=str(cutoff),pieces=pieces,links=links,issues=issues,summary={'pieces':dict(Counter(x['kind'] for x in pieces)),'links':len(links),'issues':len(issues),'proposals_linked':sum(bool(x['proposal_id']) for x in pieces),'packages_linked':sum(bool(x['package_id']) for x in pieces),'returns_attested':sum(bool(x['ack_id']) for x in pieces)},note='Montants des pièces et encours à la coupure sur données actuelles. Liens, statuts et preuves d’échange actuels, pas un historique à la coupure. Les vues ne sont pas additives : un même fonds peut figurer dans plusieurs modules. Aucun rapprochement inféré ni comptabilisation officielle.')


def snapshot(conn,wid,user,as_of):
    sp,_=c.indexed_read(conn,wid,user);data=report(c.record_map(json.loads(sp['state'])),sp['company_id'],re.cutoff_date(as_of));data.update(revision=sp['revision'],label=sp['label']);data['digest']=ap.digest(data);return data


def selected(data,view,search):
    needle=search.strip().casefold();return [x for x in data[view] if not needle or any(needle in str(v).casefold() for v in x.values() if v is not None)]


@router.get('/workspaces/{wid}/cycle-trace')
def get_trace(wid:str,as_of:str=Query(min_length=10,max_length=10),view:str=Query(default='pieces',pattern='^(pieces|links|issues)$'),search:str=Query(default='',max_length=120),offset:int=Query(default=0,ge=0,le=MAX_LINKS),limit:int=Query(default=50,ge=1,le=100),user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        d=snapshot(conn,wid,user,as_of);rows=selected(d,view,search);return {**{k:v for k,v in d.items() if k not in FIELDS},'view':view,'search':search,'offset':offset,'limit':limit,'total':len(rows),'rows':rows[offset:offset+limit]}


@router.get('/workspaces/{wid}/cycle-trace/export')
def export_trace(wid:str,as_of:str=Query(min_length=10,max_length=10),view:str=Query(default='pieces',pattern='^(pieces|links|issues)$'),search:str=Query(default='',max_length=120),digest:str=Query(pattern='^[0-9a-f]{64}$'),user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        d=snapshot(conn,wid,user,as_of)
        if d['digest']!=digest:raise HTTPException(409,'Sources modifiées : actualiser la revue avant export.')
        output=io.StringIO(newline='');w=csv.writer(output,delimiter=';');fields=FIELDS[view];w.writerow(['revision','as_of','digest',*fields])
        for x in selected(d,view,search):w.writerow([d['revision'],as_of,digest,*[re.safe_csv(x.get(k)) for k in fields]])
        return Response('\ufeff'+output.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="DIAVIFIN_cycle_{view}.csv"','Cache-Control':'no-store'})
