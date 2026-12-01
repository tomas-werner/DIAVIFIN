"""RC32.3D: documentary withholding worksheet on a restricted supplier-payment scope.
No rate inference, legal liability, settlement update, posting or filing.
"""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal
import csv, io, json
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import Field
from . import collaboration as c, accounting_reference as ar, business_cycle as b, fiscal_reference as fr
from .vat_declaration_review import Amount, Reference, Digest
from .bi_portfolio import csv_cell

router=APIRouter(prefix='/api/collab',tags=['withholding-review'])
NOTE=('Papier de travail RAS documentaire, non reglementaire. Perimetre : factures fournisseurs ordinaires et '
      'virements nets approuves en MAD, un seul reglement affecte a une seule facture, sans avoir ni autre affectation. '
      'La date bancaire est la date de selection du scenario, non une qualification du fait generateur fiscal. '
      'Les bases, retenues, montants comptabilises et verses sont declares avec references, non verifies juridiquement. '
      'Le rapprochement brut-net suppose une operation de solde complet documentee. Les retenues ne reduisent pas '
      'les encours commerciaux. Les sommes versees ne sont pas rapprochees avec la banque. Aucun calcul legal, '
      'aucune ecriture, aucun depot ni sauvegarde du papier de travail. Les autres regimes et operations restent hors perimetre.')

class Evidence(ar.Strict):
    amount:Amount
    reference:Reference

class Item(ar.Strict):
    invoice_id:str=Field(min_length=1,max_length=128)
    payment_id:str=Field(min_length=1,max_length=128)
    rule_code:str|None=Field(default=None,pattern=r'^[A-Za-z0-9_-]{1,40}$')
    basis:Evidence|None=None
    withheld:Evidence|None=None
    booked:Evidence|None=None
    remitted:Evidence|None=None
    operation_reference:Reference

class Request(ar.Strict):
    revision:int=Field(ge=0,le=2147483646,strict=True)
    year_id:str=Field(min_length=1,max_length=128)
    start:str=Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    end:str=Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    scope_reference:Reference
    confirm_scope:bool=Field(strict=True)
    items:list[Item]=Field(min_length=1,max_length=200)

class Export(Request):
    expected_digest:Digest
    dataset:Literal['items','issues','json']='json'


def report(rec,cid,q):
    if len(rec)>50000:ar.fail('Dossier trop volumineux.',413)
    rec={i:(k,r) for i,(k,r) in rec.items() if r.get('company')==cid or (k=='core.company' and i==cid)}
    fy=ar.record(rec,q.year_id,'core.fiscal_year',cid)
    start,end,ys,ye=[b.iso(x) for x in (q.start,q.end,ar.val(fy,'start_date'),ar.val(fy,'end_date'))]
    if not all((start,end,ys,ye)) or not ys<=start<=end<=ye:ar.fail('Periode hors exercice ou invalide.')
    if not q.confirm_scope:ar.fail('Confirmer le perimetre documentaire et le solde complet.')
    ar.verify_profiles(rec)
    cycle,_,_=b.analyze(rec,end)
    invs={x['id']:x for x in cycle['invoices']};pays={x['id']:x for x in cycle['payments']}
    by_inv=defaultdict(list);by_pay=defaultdict(list);by_bank=defaultdict(list)
    for x in cycle['allocations']:
        by_inv[x['invoice_id']].append(x)
        if x['type']=='payment':by_pay[x['source_id']].append(x)
    for rid,(kind,row) in rec.items():
        if kind==b.PAY and ar.active(row) and ar.val(row,'payment_state') not in ('cancelled','rejected'):
            tx=ar.val(row,'bank_transaction_id')
            if isinstance(tx,str) and tx:by_bank[tx].append(rid)
    seen_inv=set();seen_pay=set();seen_remit=set();issues=[];rows=[]
    def issue(code,i,msg):issues.append({'code':code,'invoice_id':i.invoice_id,'payment_id':i.payment_id,'message':msg})
    for item in q.items:
        iid,pid=item.invoice_id,item.payment_id
        if iid in seen_inv or pid in seen_pay:ar.fail('Facture ou paiement duplique dans le papier de travail.')
        seen_inv.add(iid);seen_pay.add(pid)
        ir=ar.record(rec,iid,b.INV,cid);pr=ar.record(rec,pid,b.PAY,cid)
        inv,pay=invs.get(iid),pays.get(pid)
        if not inv or not pay or not inv['eligible'] or not pay['eligible'] or inv['kind']!='invoice' or inv['direction']!='purchase' or pay['direction']!='outgoing' or inv['currency']!='MAD' or pay['currency']!='MAD' or inv['party_id']!=pay['party_id'] or ir.get('year')!=q.year_id or pr.get('year')!=q.year_id:
            ar.fail('Facture fournisseur et paiement effectif approuves, meme tiers, exercice et MAD requis.')
        when=b.iso(pay['cleared_on']);idt=b.iso(inv['date'])
        if not when or not idt or not start<=when<=end or not ys<=idt<=when:ar.fail('Date du virement hors periode ou anterieure a la facture.')
        if ar.val(pr,'method')!='transfer':ar.fail('Seuls les virements documentes sont admis dans ce perimetre.')
        tid=ar.val(pr,'bank_transaction_id');tx=ar.record(rec,tid,'treasury.bank_transaction',cid) if isinstance(tid,str) else None
        if not tx:ar.fail('Virement sans operation bancaire explicite.')
        sid=ar.val(tx,'statement_id');st=ar.record(rec,sid,'treasury.bank_statement',cid) if isinstance(sid,str) else None
        bankid=ar.val(pr,'bank_account_id');bank=ar.record(rec,bankid,'treasury.bank_account',cid) if isinstance(bankid,str) else None
        gross=b.d(inv['gross']);net=b.d(pay['amount']);de=b.d(ar.val(tx,'debit'));cr=b.d(ar.val(tx,'credit'))
        if not st or not bank or any(x['status']!='approved' for x in (tx,st,bank)) or tx.get('year')!=q.year_id or st.get('year')!=q.year_id or by_bank[tid]!=[pid] or de is None or cr is None or de!=net or cr!=0 or ar.val(tx,'operation_date')!=str(when):
            ar.fail('Operation bancaire unique, approuvee et concordante avec le virement net requise.')
        allocs=by_inv[iid];pa=by_pay[pid]
        if len(allocs)!=1 or len(pa)!=1 or allocs[0]!=pa[0]:ar.fail('Une seule affectation active de ce paiement a cette facture ; avoirs et paiements multiples exclus.')
        alloc=allocs[0];ad=b.iso(alloc['date'])
        if not alloc['valid'] or alloc['status']!='approved' or not ad or not when<=ad<=end or b.d(alloc['amount'])!=net or b.d(pay['unallocated'])!=0 or b.d(pay['reserved'])!=0:
            ar.fail('Affectation nette integrale, approuvee et datee requise.')
        if gross is None or net is None or not 0<net<=gross:ar.fail('Montants sources incompatibles.')
        def evidence(key):
            e=getattr(item,key)
            if e is None:
                issue(key.upper()+'_MISSING',item,'Montant non renseigne ; aucun zero presume.');return None
            v=b.d(e.amount)
            if v is None or v<0:ar.fail('Montant hors limite : '+key)
            return v
        basis,withheld,booked,remitted=[evidence(k) for k in ('basis','withheld','booked','remitted')]
        if any(x is not None and x>gross for x in (basis,withheld,booked,remitted)):ar.fail('Montant superieur au TTC source dans ce perimetre simple.')
        if remitted is not None and remitted>0:
            key=item.remitted.reference.casefold()
            if key in seen_remit:ar.fail('Reference de versement reutilisee ; documenter une ligne individualisee par operation.')
            seen_remit.add(key)
        rule=None;candidate=None
        if item.rule_code:
            rule=fr.resolve(rec,cid,q.year_id,str(when),'RAS',item.rule_code)
            if rule['rule']['mode']=='rate' and basis is not None:
                candidate=(basis*Decimal(rule['rule']['rate'])).quantize(b.Q,rounding=ROUND_HALF_UP)
            elif rule['rule']['mode']!='rate':issue('DOCUMENTARY_RULE',item,'Regle sans taux : scenario non calculable.')
        else:issue('RULE_MISSING',item,'Aucune regle RAS explicitement selectionnee.')
        gross_gap=net+withheld-gross if withheld is not None else None
        rate_gap=withheld-candidate if withheld is not None and candidate is not None else None
        book_gap=booked-withheld if booked is not None and withheld is not None else None
        outstanding=withheld-remitted if withheld is not None and remitted is not None else None
        for code,value,msg in [('GROSS_NET_GAP',gross_gap,'Le net bancaire augmente de la retenue declaree differe du TTC.'),('RATE_GAP',rate_gap,'Retenue declaree differente du scenario documentaire.'),('BOOK_GAP',book_gap,'Retenue comptabilisee declaree differente de la retenue declaree.'),('REMITTANCE_GAP',outstanding,'Retenue et versement declares differents ; solde documentaire, pas une dette certifiee.')]:
            if value is not None and value!=0:issue(code,item,msg)
        row={'invoice_id':iid,'invoice_number':inv['number'],'party_id':inv['party_id'],'party':inv['party'],'invoice_date':inv['date'],'payment_id':pid,'payment_date':str(when),'allocation_id':alloc['id'],'bank_transaction_id':tid,'bank_statement_id':sid,'operation_reference':item.operation_reference,'rule_code':item.rule_code,'rule':rule,'profile_id':rule['profile_id'] if rule else None,'profile_sha256':rule['profile_sha256'] if rule else None,'rule_sha256':rule['rule_sha256'] if rule else None,'rate':rule['rule'].get('rate') if rule else None}
        row.update({k:b.fmt(v) for k,v in {'invoice_gross':gross,'bank_net':net,'basis':basis,'withheld':withheld,'candidate':candidate,'booked':booked,'remitted':remitted,'gross_gap':gross_gap,'rate_gap':rate_gap,'book_gap':book_gap,'outstanding':outstanding}.items()})
        row.update({k+'_reference':getattr(item,k).reference if getattr(item,k) else None for k in ('basis','withheld','booked','remitted')});rows.append(row)
    totals={k:b.fmt(sum((Decimal(r[k]) for r in rows),b.ZERO)) if all(r[k] is not None for r in rows) else None for k in ('invoice_gross','bank_net','basis','withheld','candidate','booked','remitted','gross_gap','rate_gap','book_gap','outstanding')}
    result={'engine':'diavifin.withholding-review.rc323d.v1','company_id':cid,'year_id':q.year_id,'start':q.start,'end':q.end,'currency':'MAD','revision':q.revision,'scope_reference':q.scope_reference,'items':rows,'totals':totals,'issues':issues,'arithmetic_complete':all(v is not None for v in totals.values()),'documentary_match':not issues,'workpaper_complete':False,'tax_return_eligible':False,'legal_applicability_verified':False,'published':False,'note':NOTE}
    result['digest']=ar.digest(result);return result


def current(wid,q,user):
    with c.engine().begin() as conn:
        space,_=c.indexed_read(conn,wid,user)
        if space['revision']!=q.revision:ar.fail('Dossier modifie : actualiser et recalculer.',409)
        return report(c.record_map(json.loads(space['state'])),space['company_id'],q)

@router.post('/workspaces/{wid}/accounting-reference/withholding-review',dependencies=[Depends(c.write_guard)])
def preview(wid:str,q:Request,user=Depends(c.require_user)):
    return current(wid,q,user)

@router.post('/workspaces/{wid}/accounting-reference/withholding-export',dependencies=[Depends(c.write_guard)])
def export(wid:str,q:Export,user=Depends(c.require_user)):
    r=current(wid,q,user)
    if r['digest']!=q.expected_digest:ar.fail('Papier de travail modifie : recalculer.',409)
    if q.dataset=='json':return Response(json.dumps(r,ensure_ascii=False),media_type='application/json',headers={'Cache-Control':'no-store'})
    meta='company_id year_id start end currency revision scope_reference digest tax_return_eligible'.split()
    keys=('invoice_id invoice_number party_id party invoice_date payment_id payment_date allocation_id bank_transaction_id bank_statement_id operation_reference rule_code profile_id profile_sha256 rule_sha256 rate invoice_gross bank_net basis withheld candidate booked remitted gross_gap rate_gap book_gap outstanding basis_reference withheld_reference booked_reference remitted_reference' if q.dataset=='items' else 'code invoice_id payment_id message').split()
    numeric=set(r['totals'])|{'rate'}
    out=io.StringIO(newline='');w=csv.writer(out,delimiter=';',lineterminator='\r\n',quoting=csv.QUOTE_ALL);w.writerow(meta+keys)
    for x in r[q.dataset]:w.writerow([csv_cell(r[k]) for k in meta]+[x.get(k) if k in numeric else csv_cell(x.get(k)) for k in keys])
    return Response('\ufeff'+out.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="DIAVIFIN_RAS_{q.dataset}.csv"','Cache-Control':'no-store'})
