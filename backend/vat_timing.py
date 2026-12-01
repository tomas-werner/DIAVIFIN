"""RC31.9: restricted, evidenced VAT timing workpaper; not a tax return.
The regime and purchase eligibility are explicit documentary assertions, not legal determinations.
No writes. Partial totals must never be treated as a tax liability or a VAT credit.
"""
from collections import defaultdict, Counter
from decimal import Decimal, ROUND_HALF_UP, localcontext
from calendar import monthrange
from typing import Literal
import csv, io, json
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import Field
from . import collaboration as c, accounting_reference as ref, accounting_ledger as l, business_cycle as b, vat_reconciliation as vr
from .bi_portfolio import csv_cell

router=APIRouter(prefix='/api/collab',tags=['vat-timing'])
NOTE=('Simulation documentaire partielle en MAD, pas de declaration ni TVA nette due. '
      'Ventes ordinaires sur encaissement ou debit documente; achats ordinaires par virement rapproche, fraction admise saisie par le responsable. '
      'Acomptes, avoirs, compensations, retenues, changements de regime, reports, operations speciales, justificatifs douaniers et exercices anterieurs a traiter manuellement. '
      'Les references de justificatifs sont declaratives; aucune verification juridique des pieces ni du droit a deduction.')
class Evidence(ref.Strict):
    record_id:str=Field(min_length=1,max_length=128)
    reference:str=Field(min_length=1,max_length=500)
class Deduction(ref.Strict):
    invoice_id:str=Field(min_length=1,max_length=128)
    fraction:str=Field(pattern=r'^(0(\.\d{1,4})?|1(\.0{1,4})?)$')
    reference:str=Field(min_length=1,max_length=500)
class Request(vr.Request):
    frequency:Literal['monthly','quarterly']='monthly'
    sales_regime:Literal['receipts','debits']
    regime_reference:str=Field(min_length=1,max_length=500)
    confirm_ordinary_scope:bool=False
    evidence:list[Evidence]=Field(default_factory=list,max_length=5000)
    deductions:list[Deduction]=Field(default_factory=list,max_length=5000)
class Export(Request):
    expected_digest:str=Field(pattern=r'^[0-9a-f]{64}$')
    dataset:Literal['events','issues','json']='json'


def calc(tax,gross,paid,fraction=Decimal(1)):
    with localcontext() as ctx:
        ctx.prec=50
        return (tax*paid/gross*fraction).quantize(b.Q,rounding=ROUND_HALF_UP)


def report(rec,cid,q):
    if len(rec)>vr.MAX_RECORDS:ref.fail('Dossier trop volumineux.',413)
    rec={i:(k,r) for i,(k,r) in rec.items() if (i==cid if k==l.COMPANY else r.get('company')==cid)}
    start,end=b.iso(q.start),b.iso(q.end)
    if not start or not end or start>end or start.day!=1 or end.day!=monthrange(end.year,end.month)[1]:ref.fail('Mois ou trimestre civil complet requis.')
    months=(end.year-start.year)*12+end.month-start.month+1
    if (q.frequency=='monthly' and months!=1) or (q.frequency=='quarterly' and (months!=3 or start.month not in (1,4,7,10))):ref.fail('Periode incompatible avec la periodicite.')
    if not q.confirm_ordinary_scope or not l.text(q.regime_reference,500):ref.fail('Confirmer le regime documente et les limites du perimetre.')
    profile=ref.record(rec,q.profile_id,ref.BATCH,cid)
    if ref.val(profile,'target_code')!=ref.TARGET:ref.fail('Profil indisponible.',404)
    ref.verify_profiles(rec);p=ref.receipt(profile)['profile'];year=p['year_id']
    fy=l.row(l.FY,rec,year,cid);ys,ye=b.iso(l.val(fy,'start_date')),b.iso(l.val(fy,'end_date'))
    if not ys or not ye or not ys<=start<=end<=ye:ref.fail('Periode hors exercice.')
    # Full elapsed fiscal year is necessary for cumulative installment rounding.
    source=vr.report(rec,cid,q.model_copy(update={'start':str(ys),'end':q.end}))
    cycle,_,_=b.analyze(rec,end)
    docs={x['invoice_id']:x for x in source['documents']};invoices={x['id']:x for x in cycle['invoices']};payments={x['id']:x for x in cycle['payments']}
    evidence={};deductions={}
    for x in q.evidence:
        raw=rec.get(x.record_id)
        if x.record_id in evidence or not raw or raw[0] not in (b.INV,b.PAY) or not l.active(raw[1]) or not l.text(x.reference,500):ref.fail('Justificatif duplique, absent ou incompatible.')
        evidence[x.record_id]=x.reference
    for x in q.deductions:
        if x.invoice_id in deductions or x.invoice_id not in docs or docs[x.invoice_id]['direction']!='purchase' or docs[x.invoice_id]['kind']!='invoice' or not l.text(x.reference,500):ref.fail('Decision de deduction dupliquee ou hors facture achat.')
        deductions[x.invoice_id]=(Decimal(x.fraction),x.reference)
    issues=[];events=[];lines=defaultdict(list);alloc=defaultdict(list);by_payment=defaultdict(list);bank_payments=defaultdict(list)
    def issue(code,rid,message):issues.append({'code':code,'record_id':rid,'message':message})
    for x in source['issues']:issue('DOCUMENTARY_'+x['code'],x['record_id'],x['message'])
    for x in cycle['issues']:issue('CYCLE_'+x['code'],x['record_id'],x['message'])
    for x in source['document_lines']:lines[x['invoice_id']].append(x)
    for x in cycle['allocations']:
        # Do not let a later allocation hide an earlier receipt in the period.
        payment=payments.get(x['source_id']) if x['type']=='payment' else None
        effective=b.iso(payment['cleared_on']) if payment else None
        dt=b.iso(x['date'])
        if (dt and dt<=end) or (effective and effective<=end) or not dt:
            alloc[x['invoice_id']].append(x)
            if x['type']=='payment':by_payment[x['source_id']].append(x)
    for pid,pay in payments.items():
        raw=rec[pid][1];txid=l.val(raw,'bank_transaction_id')
        if txid and l.val(raw,'payment_state') not in ('cancelled','rejected'):bank_payments[txid].append(pid)
        clear=b.iso(pay['cleared_on']);dt=b.iso(pay['date'])
        if pay['state'] in ('cancelled','rejected'):continue
        if clear and ys<=clear<=end or (not clear and dt and ys<=dt<=end):
            if not pay['eligible'] or pay['currency']!='MAD':issue('PAYMENT_NOT_ELIGIBLE',pid,'Reglement non effectif/approuve ou hors MAD.')
            elif Decimal(pay['unallocated'])!=0:issue('UNALLOCATED_PAYMENT',pid,'Reglement partiellement ou non affecte : acompte ou ecart a examiner.')
    for iid,inv in invoices.items():
        dt=b.iso(inv['date'])
        if iid not in docs and (not dt or dt<=end) and any(x['type']=='payment' for x in alloc[iid]):issue('OUTSIDE_DOCUMENT_SCOPE',iid,'Reglement lie a une facture hors exercice/profil ou non rapprochee.')
    def payment_proof(pay):
        pid=pay['id'];raw=rec[pid][1];method=l.val(raw,'method');clear=b.iso(pay['cleared_on'])
        if not pay['eligible'] or not clear or pay['currency']!='MAD' or pid not in evidence:return False
        if method=='cash':
            # Cash receipts only; no automatic purchase deduction or statutory limits.
            account=rec.get(l.val(raw,'cash_account_id'))
            return pay['direction']=='incoming' and bool(account and account[0]=='treasury.cash_account' and l.active(account[1]))
        if method!='transfer':return False
        txid=l.val(raw,'bank_transaction_id');tx=rec.get(txid) if isinstance(txid,str) else None
        if not tx or tx[0]!='treasury.bank_transaction' or not l.active(tx[1]) or tx[1]['status']!='approved' or len(bank_payments[txid])!=1:return False
        stid=l.val(tx[1],'statement_id');st=rec.get(stid) if isinstance(stid,str) else None
        if not st or st[0]!='treasury.bank_statement' or not l.active(st[1]) or st[1]['status']!='approved':return False
        de=b.d(l.val(tx[1],'debit'),b.ZERO);cr=b.d(l.val(tx[1],'credit'),b.ZERO)
        return de is not None and cr is not None and (cr-de if pay['direction']=='incoming' else de-cr)==Decimal(pay['amount']) and b.iso(l.val(tx[1],'operation_date'))==clear
    def emit(iid,doc,kind,dt,amount,tax,ref_text,aid=None,pid=None,fraction=None,decision=None):
        if not start<=dt<=end:return
        events.append({'event_id':aid or iid,'invoice_id':iid,'number':doc['number'],'direction':doc['direction'],'basis':kind,'date':str(dt),'allocation_id':aid,'payment_id':pid,'gross_basis':b.fmt(amount),'candidate_vat':b.fmt(tax),'eligibility_fraction':str(fraction) if fraction is not None else None,'evidence_reference':ref_text,'deduction_reference':decision})
    for iid,doc in sorted(docs.items()):
        inv=invoices.get(iid);dt=b.iso(doc['date']);tax=Decimal(doc['document_vat'])
        if doc['kind']!='invoice':issue('CREDIT_NOTE',iid,'Avoir exclu de la simulation : regularisation manuelle.');continue
        if doc['control']!='MATCH' or not inv or not inv['eligible'] or inv['currency']!='MAD' or inv['tax'] is None or Decimal(inv['tax'])!=tax:
            issue('DOCUMENT_NOT_READY',iid,'Facture non rapprochee ou cycle commercial incoherent.');continue
        if tax==0:continue
        if not lines[iid] or any(x['category']!='taxable' for x in lines[iid]) or len({x['rate'] for x in lines[iid]})!=1:
            issue('MIXED_OR_SPECIAL_RATE',iid,'Taux mixtes ou regime special : ventilation manuelle requise.');continue
        gross=Decimal(inv['gross']);a_list=alloc[iid];bad=False;ordered=[]
        if any(a['type']=='credit' for a in a_list):issue('CREDIT_ALLOCATION',iid,'Compensation par avoir : calcul automatique exclu.');continue
        # Any known receipt before the invoice, or later allocation of an earlier receipt, is a reserve.
        for a in a_list:
            pay=payments.get(a['source_id']);when=b.iso(a['date']);clear=b.iso(pay['cleared_on']) if pay else None
            if not a['valid'] or a['status']!='approved' or not when or when>end or not clear or clear<dt or clear>end or not pay or not pay['eligible']:
                issue('ALLOCATION_NOT_READY',a['id'],'Affectation non approuvee, tardive, anterieure a la facture ou incompatible.');bad=True;continue
            if doc['direction']=='sale' and q.sales_regime=='debits':continue
            if not payment_proof(pay) or Decimal(pay['unallocated'])!=0 or len({x['invoice_id'] for x in by_payment[pay['id']]})!=1:
                issue('PAYMENT_PROOF_REQUIRED',a['id'],'Justificatif, virement bancaire approuve ou encaissement caisse documente; affectation integrale a une facture requise.');bad=True;continue
            ordered.append((clear,a['id'],a,pay))
        if bad:continue
        if doc['direction']=='sale' and q.sales_regime=='debits':
            if iid not in evidence:issue('DEBIT_EVIDENCE_REQUIRED',iid,'Reference de facture/debit et confirmation de non-anticipation requises.');continue
            emit(iid,doc,'debit',dt,gross,tax,evidence[iid]);continue
        if not ordered:continue
        fraction=Decimal(1);decision=None
        if doc['direction']=='purchase':
            if iid not in deductions:issue('DEDUCTION_DECISION_REQUIRED',iid,'Fraction admise et justification a renseigner.');continue
            fraction,decision=deductions[iid]
        total=b.ZERO
        for clear,aid,a,pay in sorted(ordered):
            amount=Decimal(a['amount']);before=calc(tax,gross,total,fraction);total+=amount
            # b.analyze already checks capacity; keep an explicit arithmetic guard.
            if total>gross:ref.fail('Affectations superieures au TTC.')
            value=calc(tax,gross,total,fraction)-before
            emit(iid,doc,'receipt' if doc['direction']=='sale' else 'purchase_payment',clear,amount,value,evidence[pay['id']],aid,pay['id'],fraction if doc['direction']=='purchase' else None,decision)
    if not events:issue('NO_SUPPORTED_EVENTS',year,'Aucun evenement calculable : ne pas conclure a TVA nulle.')
    if len(events)>10000:ref.fail('Trop d evenements; reduire le perimetre.',413)
    totals=[]
    for direction in ('sale','purchase'):
        rows=[e for e in events if e['direction']==direction]
        totals.append({'direction':direction,'event_count':len(rows),'candidate_vat':b.fmt(sum((Decimal(e['candidate_vat']) for e in rows),b.ZERO)) if rows else None})
    result={'engine':'diavifin.vat-timing.rc319.v1','company_id':cid,'year_id':year,'profile_id':q.profile_id,'profile_version':source['profile_version'],'profile_sha256':source['profile_sha256'],'documentary_sha256':source['sha256'],'revision':q.revision,'start':q.start,'end':q.end,'currency':'MAD','frequency':q.frequency,'sales_regime':q.sales_regime,'regime_reference':q.regime_reference,'scope_reference':q.scope_reference,'events':sorted(events,key=lambda x:(x['date'],x['event_id'])),'issues':sorted(issues,key=lambda x:(x['code'],x['record_id'])),'totals':totals,'counts':dict(Counter(x['code'] for x in issues)),'workpaper_complete':False,'tax_return_eligible':False,'note':NOTE}
    result['sha256']=ref.digest(result);return result


def current(wid,q,user):
    with c.engine().begin() as conn:
        space,_=c.indexed_read(conn,wid,user)
        if q.revision!=space['revision']:ref.fail('Dossier modifie : recalculer la simulation TVA.',409)
        return report(c.record_map(json.loads(space['state'])),space['company_id'],q)
@router.post('/workspaces/{wid}/accounting-reference/vat-timing',dependencies=[Depends(c.write_guard)])
def timing(wid:str,q:Request,user=Depends(c.require_user)):return current(wid,q,user)
@router.post('/workspaces/{wid}/accounting-reference/vat-timing-export',dependencies=[Depends(c.write_guard)])
def export(wid:str,q:Export,user=Depends(c.require_user)):
    result=current(wid,q,user)
    if result['sha256']!=q.expected_digest:ref.fail('Empreinte ou selection obsolete : recalculer.',409)
    if q.dataset=='json':return result
    keys=('event_id invoice_id number direction basis date allocation_id payment_id gross_basis candidate_vat eligibility_fraction evidence_reference deduction_reference' if q.dataset=='events' else 'code record_id message').split()
    meta='company_id year_id profile_id profile_version revision start end currency sales_regime frequency regime_reference sha256'.split()
    numeric={'gross_basis','candidate_vat','eligibility_fraction'}
    buf=io.StringIO(newline='');w=csv.writer(buf,delimiter=';',lineterminator='\r\n',quoting=csv.QUOTE_ALL);w.writerow(meta+keys)
    for row in result[q.dataset]:w.writerow([csv_cell(result[k]) for k in meta]+[row.get(k) if k in numeric else csv_cell(row.get(k)) for k in keys])
    return Response('\ufeff'+buf.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="DIAVIFIN_TVA_TIMING_{q.dataset}.csv"','Cache-Control':'no-store'})
