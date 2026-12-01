"""RC16: server-side commercial exposure and controlled draft allocations.
Current saved data, date cutoff, exact decimals. No ledger posting, FX or inferred settlement.
"""
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import json, re
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from . import collaboration as c

router=APIRouter(prefix='/api/collab',tags=['business-cycle'])
INV='operations.invoice'; LINE='operations.invoice_line'; DUE='operations.invoice_due'; PAY='treasury.payment'; ALLOC='operations.payment_allocation'; CREDIT='operations.credit_allocation'; PARTY='operations.party'
CODES={INV,LINE,DUE,PAY,ALLOC,CREDIT,PARTY,'core.fiscal_year','core.period','treasury.bank_account','treasury.cash_account','treasury.bank_transaction','treasury.bank_statement'}
ZERO=Decimal(0); Q=Decimal('0.0001'); MAX=Decimal('900719925474.0991')
def sid(v):return v if isinstance(v,str) else ''
def d(v,default=None):
    if v is None or v=='':return default
    if isinstance(v,bool) or not isinstance(v,(str,int,float,Decimal)):return None
    try:
        x=Decimal(str(v));return x if x.is_finite() and abs(x)<=MAX and x.as_tuple().exponent>=-4 else None
    except (InvalidOperation,ValueError,TypeError):return None

def iso(v):
    try:
        if not isinstance(v,str) or len(v)!=10:return None
        x=date.fromisoformat(v);return x if str(x)==v else None
    except ValueError:return None

def currency(v):return v if isinstance(v,str) and re.fullmatch('[A-Z]{3}',v) else None
def integer(v):
    try:
        if isinstance(v,bool):return None
        n=int(str(v));return n if 0<n<=2147483647 and str(n)==str(v) else None
    except (ValueError,TypeError):return None

def fmt(v):return None if v is None else format(v.quantize(Q),'f')
def fail(msg,status=422):raise HTTPException(status,msg)
def valid_text(v):return isinstance(v,str) and bool(v.strip())
def truth(v):return v is True or v in ('true','1')
def approved(r):return r and r['status']=='approved'
def invoice_amounts(quantity, price, discount, rate):
    """Shared documentary arithmetic; callers validate the operands and bounds."""
    with localcontext() as ctx:
        ctx.prec = 50
        net = (quantity * price * (1 - discount)).quantize(Q, rounding=ROUND_HALF_UP)
        vat = (net * rate).quantize(Q, rounding=ROUND_HALF_UP)
        return net, vat, net + vat


def analyze(records,cutoff=None):
    # All active allocations reserve capacity, irrespective of date or workflow.
    # Only valid approved allocations dated <= cutoff reduce exposure.
    cutoff=cutoff or date.max
    active={rid:(code,r) for rid,(code,r) in records.items() if not r.get('deleted') and code in CODES}
    by=defaultdict(dict)
    for rid,(code,r) in active.items():by[code][rid]=r
    issues=[];dependencies=defaultdict(set); bad=defaultdict(set)
    def issue(code,rid,msg,refs=()):
        issues.append({'code':code,'record_id':rid,'message':msg});bad[rid].add(code);dependencies[rid].update(x for x in refs if x)
    def ref(rid,code,r):
        rid=sid(rid);dependencies[r['id']].add(rid);p=by[code].get(rid)
        return p if p and p.get('company')==r.get('company') else None
    def in_year(r,when,period_id=None):
        y=ref(r.get('year'),'core.fiscal_year',r)
        if not y or not when:return False
        start,end=iso(y['values'].get('start_date')),iso(y['values'].get('end_date'))
        if not start or not end or not start<=when<=end:return False
        if period_id is None:return True
        p=ref(period_id,'core.period',r)
        if not p:return False
        pv=p['values'];ps,pe=iso(pv.get('start_date')),iso(pv.get('end_date'))
        return bool(p.get('year')==r.get('year') and pv.get('fiscal_year_id')==r.get('year') and ps and pe and start<=ps<=when<=pe<=end)
    lines=defaultdict(list);dues=defaultdict(list)
    for code,group in ((LINE,lines),(DUE,dues)):
        for rid,r in by[code].items():
            inv=ref(r['values'].get('invoice_id'),INV,r)
            if not inv or inv.get('year')!=r.get('year'):issue('ORPHAN_CHILD',rid,'Ligne ou échéance sans facture du même exercice.')
            if inv:group[inv['id']].append(r)
    invoices={}
    invoice_keys=defaultdict(list)
    for rid,r in by[INV].items():
        v=r['values'];party=ref(v.get('party_id'),PARTY,r);dr=v.get('direction');kind=v.get('invoice_kind') or 'invoice';dt=iso(v.get('invoice_date'));cur=currency(v.get('currency_code'));due=iso(v.get('due_date'))
        if dr in ('sale','purchase') and party and valid_text(v.get('invoice_number')):invoice_keys[(r.get('company'),party['id'],dr,v['invoice_number'].strip())].append(rid)
        if not party or dr not in ('sale','purchase') or not truth(party['values'].get('is_customer' if dr=='sale' else 'is_supplier')) or not valid_text(v.get('invoice_number')) or kind not in ('invoice','credit_note') or not cur or not in_year(r,dt,sid(v.get('period_id'))):issue('INVOICE_CONTEXT',rid,'Tiers, sens, numéro, devise, date ou période invalide.')
        if v.get('due_date') not in ('',None) and (not due or not dt or due<dt):issue('INVOICE_DUE_DATE',rid,'Date d’échéance invalide.')
        if kind=='invoice' and v.get('original_invoice_id'):issue('INVOICE_ORIGINAL',rid,'Une facture ordinaire ne référence pas une facture d’origine.')
        if kind=='credit_note' and v.get('original_invoice_id'):
            orig=ref(v['original_invoice_id'],INV,r)
            if not orig or orig['id']==rid or (orig['values'].get('invoice_kind') or 'invoice')!='invoice' or any(orig['values'].get(k)!=v.get(k) for k in ('party_id','currency_code','direction')) or not dt or not iso(orig['values'].get('invoice_date')) or iso(orig['values'].get('invoice_date'))>dt:issue('CREDIT_ORIGINAL',rid,'Facture d’origine de l’avoir incompatible.')
        total=[ZERO,ZERO,ZERO];seen=set();children=lines[rid]; valid_lines=bool(children)
        if not children:issue('INVOICE_EMPTY',rid,'Aucune ligne active.')
        for l in children:
            lv=l['values'];num=integer(lv.get('line_number'));qty=d(lv.get('quantity'));price=d(lv.get('unit_price'));disc=d(lv.get('discount_rate'));tax=d(lv.get('tax_rate'))
            dependencies[rid].add(l['id'])
            if bad[l['id']] or not num or num in seen or not valid_text(lv.get('label')) or qty is None or qty<=0 or price is None or price<0 or disc is None or not ZERO<=disc<=1 or tax is None or not ZERO<=tax<=1:
                issue('INVOICE_LINE',rid,'Ligne de facture invalide, incomplète ou dupliquée.',[l['id']]);valid_lines=False;continue
            seen.add(num)
            net,vat,gross=invoice_amounts(qty,price,disc,tax)
            if gross>MAX or any(lv.get(k) not in (None,'') and d(lv[k])!=val for k,val in zip(('net_amount','tax_amount','gross_amount'),(net,vat,gross))):issue('LINE_TOTAL',rid,'Montant déclaré différent du calcul ou hors limite.',[l['id']]);valid_lines=False;continue
            total=[a+b for a,b in zip(total,(net,vat,gross))]
        if valid_lines and (total[2]>MAX or total[2]<=0):issue('INVOICE_TOTAL',rid,'Total TTC nul ou hors limite.');valid_lines=False
        gross=total[2] if valid_lines else None
        schedule=[];seq=set()
        for u in dues[rid]:
            dependencies[rid].add(u['id']);uv=u['values'];n=integer(uv.get('sequence_no'));dd=iso(uv.get('due_date'));amount=d(uv.get('amount'))
            if bad[u['id']] or not n or n in seq or not dd or not dt or dd<dt or amount is None or amount<=0:issue('DUE_INVALID',rid,'Échéance invalide ou dupliquée.',[u['id']]);continue
            seq.add(n);schedule.append((u['id'],dd,amount))
        if dues[rid] and (gross is None or sum((x[2] for x in schedule),ZERO)!=gross or len(schedule)!=len(dues[rid]) or kind!='invoice'):issue('DUE_TOTAL',rid,'Échéancier incompatible avec le TTC ou le type de pièce.')
        ready=approved(r) and all(approved(l) for l in children+dues[rid])
        invoices[rid]={'r':r,'party':party,'kind':kind,'direction':dr,'date':dt,'currency':cur,'gross':gross,'net':total[0] if valid_lines else None,'tax':total[1] if valid_lines else None,'due':due,'schedule':schedule,'explicit':bool(dues[rid]),'approved':bool(ready)}
    for ids in invoice_keys.values():
        if len(ids)>1:
            for rid in ids:issue('DUPLICATE_INVOICE',rid,'Numéro de facture dupliqué pour ce tiers et ce sens.')
    payments={};bank_groups=defaultdict(list)
    for rid,r in by[PAY].items():
        v=r['values'];party=ref(v.get('party_id'),PARTY,r);dr=v.get('direction');cur=currency(v.get('currency_code'));dt=iso(v.get('payment_date'));clear=iso(v.get('cleared_on'));amount=d(v.get('amount'));status=v.get('payment_state') or 'pending';method=v.get('method');bank=sid(v.get('bank_account_id'));cash=sid(v.get('cash_account_id'));txid=sid(v.get('bank_transaction_id'))
        if not party or dr not in ('incoming','outgoing') or not cur or amount is None or amount<=0 or not in_year(r,dt,sid(v.get('period_id'))) or status not in ('pending','cleared','cancelled','rejected') or method not in ('cheque','transfer','cash','card','other'):issue('PAYMENT_CONTEXT',rid,'Tiers, sens, montant, date, devise ou état du règlement invalide.')
        account=ref(cash,'treasury.cash_account',r) if method=='cash' else ref(bank,'treasury.bank_account',r)
        if any(v.get(k) not in (None,'') and not sid(v.get(k)) for k in ('bank_account_id','cash_account_id','bank_transaction_id')) or not account or account['values'].get('currency_code')!=cur or (method=='cash' and (bank or txid)) or (method!='cash' and cash):issue('PAYMENT_ACCOUNT',rid,'Compte de trésorerie absent ou incompatible.')
        if status=='cleared' and (not clear or not dt or clear<dt):issue('PAYMENT_CLEAR_DATE',rid,'Date d’encaissement/décaissement effectif manquante ou invalide.')
        bank_cap=None
        if txid:
            tx=ref(txid,'treasury.bank_transaction',r);st=ref(tx['values'].get('statement_id'),'treasury.bank_statement',r) if tx else None
            if tx and st:
                tv=tx['values'];de=d(tv.get('debit'),ZERO);cr=d(tv.get('credit'),ZERO);td=iso(tv.get('operation_date'));st_start=iso(st['values'].get('start_date'));st_end=iso(st['values'].get('end_date'))
                if de is not None and cr is not None and de>=0 and cr>=0 and ((de>0)!=(cr>0)) and st['values'].get('bank_account_id')==bank and tx.get('year')==st.get('year') and td and st_start and st_end and st_start<=td<=st_end and (not clear or td==clear) and (not tv.get('party_id') or tv.get('party_id')==v.get('party_id')):
                    bank_cap=cr-de if dr=='incoming' else de-cr
            if bank_cap is None or bank_cap<=0 or amount is None or amount>bank_cap:issue('PAYMENT_BANK',rid,'Opération bancaire liée incompatible avec le règlement.')
            if status not in ('cancelled','rejected') and amount is not None and amount>0:bank_groups[txid].append((rid,amount,bank_cap))
        payments[rid]={'r':r,'party':party,'direction':dr,'currency':cur,'date':dt,'clear':clear,'amount':amount,'state':status,'bank_link':bool(txid)}
    for txid,group in bank_groups.items():
        caps=[x[2] for x in group if x[2] is not None];ids=[x[0] for x in group]
        if caps and sum((x[1] for x in group),ZERO)>min(caps):
            for rid in ids:issue('BANK_CAPACITY',rid,'Plusieurs règlements dépassent le montant de l’opération bancaire.',[txid])
    allocations=[];grouped=defaultdict(list);invalid_targets=set()
    for code in (ALLOC,CREDIT):
        for rid,r in by[code].items():
            v=r['values'];iid=sid(v.get('invoice_id'));src=sid(v.get('payment_id' if code==ALLOC else 'credit_note_id'));due_id=sid(v.get('invoice_due_id'));inv=invoices.get(iid);source=payments.get(src) if code==ALLOC else invoices.get(src);when=iso(v.get('allocated_on'));amount=d(v.get('invoice_amount' if code==ALLOC else 'amount'));pa=d(v.get('payment_amount')) if code==ALLOC else amount
            dependencies[rid].update([iid,src,due_id]);valid=bool(inv and source and iid!=src and inv['r'].get('company')==r.get('company')==source['r'].get('company') and inv['kind']=='invoice' and inv['approved'] and not bad[iid] and not bad[src] and inv['party'] and source['party'] and inv['party']['id']==source['party']['id'] and inv['currency']==source['currency'] and amount is not None and amount>0 and amount==pa and when and in_year(r,when) and inv['date'] and inv['date']<=when)
            if valid and code==ALLOC:
                valid=bool(approved(source['r']) and source['state']=='cleared' and source['clear'] and source['clear']<=when and source['direction']==('incoming' if inv['direction']=='sale' else 'outgoing'))
            elif valid:
                valid=bool(source['kind']=='credit_note' and source['approved'] and source['direction']==inv['direction'] and source['date'] and source['date']<=when and (not source['r']['values'].get('original_invoice_id') or source['r']['values']['original_invoice_id']==iid))
            if v.get('invoice_due_id') not in (None,'') and not due_id:valid=False
            if inv:
                if inv['explicit']:
                    valid=valid and code==ALLOC and any(u[0]==due_id for u in inv['schedule'])
                else:valid=valid and not due_id
            if not valid:issue('ALLOCATION_CONTEXT',rid,'Affectation incompatible : pièces approuvées, sens, tiers, devise, date, échéance et règlement effectif requis.');invalid_targets.update([iid,src])
            a={'id':rid,'code':code,'invoice':iid,'source':src,'due':due_id,'date':when,'amount':amount,'payment_amount':pa,'status':r['status'],'valid':valid};allocations.append(a)
            if amount is not None and amount>0:
                grouped[('invoice',iid)].append((a,amount,inv['gross'] if inv else None))
                if due_id and inv:grouped[('due',due_id)].append((a,amount,next((u[2] for u in inv['schedule'] if u[0]==due_id),None)))
                if code==CREDIT:grouped[('credit',src)].append((a,amount,source['gross'] if source else None))
            if code==ALLOC and pa is not None and pa>0:grouped[('payment',src)].append((a,pa,source['amount'] if source else None))
    for key,group in grouped.items():
        caps=[x[2] for x in group if x[2] is not None]
        if caps and sum((x[1] for x in group),ZERO)>min(caps):
            ids=[a['id'] for a,_,_ in group]
            for a,_,_ in group:
                issue('CAPACITY_'+key[0].upper(),a['id'],'Les affectations actives dépassent le montant disponible.',[key[1]]);a['valid']=False;invalid_targets.update([a['invoice'],a['source']])
    # Propagate invalidity across connected allocations: no partial misleading exposure.
    # A payment shared by several invoices cannot be counted on one if its allocation is inconsistent.
    connected=defaultdict(set)
    for a in allocations:
        connected[a['invoice']].add(a['source']);connected[a['source']].add(a['invoice'])
    stack=list(invalid_targets)
    while stack:
        target=stack.pop()
        for neighbor in connected[target]-invalid_targets:invalid_targets.add(neighbor);stack.append(neighbor)
    effective=defaultdict(lambda:ZERO);reserved=defaultdict(lambda:ZERO);due_paid=defaultdict(lambda:ZERO);pay_paid=defaultdict(lambda:ZERO);pay_reserved=defaultdict(lambda:ZERO);credit_paid=defaultdict(lambda:ZERO);credit_reserved=defaultdict(lambda:ZERO)
    for a in allocations:
        if not a['valid'] or a['invoice'] in invalid_targets or a['source'] in invalid_targets:continue
        amt=a['amount'];actual=a['status']=='approved' and a['date']<=cutoff
        if actual:
            effective[a['invoice']]+=amt;due_paid[a['due']]+=amt
            (pay_paid if a['code']==ALLOC else credit_paid)[a['source']]+=amt
        elif a['status']!='approved':reserved[a['invoice']]+=amt;(pay_reserved if a['code']==ALLOC else credit_reserved)[a['source']]+=amt
    summary=defaultdict(lambda:{'gross':ZERO,'settled':ZERO,'open':ZERO,'overdue':ZERO,'unknown_due':ZERO,'draft_reserved':ZERO,'included':0,'excluded':0})
    out=[];pout=[]
    for rid,x in invoices.items():
        r=x['r'];v=r['values'];valid=not bad[rid] and rid not in invalid_targets and x['gross'] is not None and x['approved'];visible=x['date'] is None or x['date']<=cutoff
        if not visible:continue
        isinv=x['kind']=='invoice';eligible=valid and bool(x['date']);gross=x['gross'];settled=(effective[rid] if isinv else credit_paid[rid]) if eligible else None;left=gross-settled if eligible else None;pending=(reserved[rid] if isinv else credit_reserved[rid]) if eligible else None
        overdue=unknown=None
        if eligible and isinv:
            if x['explicit']:overdue=sum((amt-due_paid[did] for did,dd,amt in x['schedule'] if dd<cutoff),ZERO);unknown=ZERO
            else:overdue=left if x['due'] and x['due']<cutoff else ZERO;unknown=left if not x['due'] else ZERO
        if isinv:
            g=summary[(x['direction'] if x['direction'] in ('sale','purchase') else 'unknown',x['currency'] or 'unknown')]
            if eligible:
                for k,val in [('gross',gross),('settled',settled),('open',left),('overdue',overdue),('unknown_due',unknown),('draft_reserved',pending)]:g[k]+=val
                g['included']+=1
            else:g['excluded']+=1
        out.append({'id':rid,'number':sid(v.get('invoice_number')),'party':sid(x['party']['values'].get('legal_name')) if x['party'] else '', 'party_id':x['party']['id'] if x['party'] else None,'direction':x['direction'] if x['direction'] in ('sale','purchase') else None,'kind':x['kind'] if x['kind'] in ('invoice','credit_note') else None,'currency':x['currency'],'date':str(x['date']) if x['date'] else None,'status':r['status'],'eligible':eligible,'gross':fmt(gross),'net':fmt(x['net']),'tax':fmt(x['tax']),'settled':fmt(settled),'open':fmt(left),'reserved':fmt(pending),'overdue':fmt(overdue),'unknown_due':fmt(unknown),'dues':[{'id':i,'date':str(dd),'amount':fmt(amt),'open':fmt(amt-due_paid[i]) if eligible else None} for i,dd,amt in x['schedule']]})
    for rid,x in payments.items():
        if x['date'] and x['date']>cutoff:continue
        valid=not bad[rid] and rid not in invalid_targets and approved(x['r']) and x['state']=='cleared' and x['clear'] and x['clear']<=cutoff
        pout.append({'id':rid,'reference':sid(x['r']['values'].get('payment_reference')),'party':sid(x['party']['values'].get('legal_name')) if x['party'] else '', 'party_id':x['party']['id'] if x['party'] else None,'direction':x['direction'] if x['direction'] in ('incoming','outgoing') else None,'currency':x['currency'],'date':str(x['date']) if x['date'] else None,'cleared_on':str(x['clear']) if x['clear'] else None,'status':x['r']['status'],'state':x['state'] if x['state'] in ('pending','cleared','cancelled','rejected') else None,'bank_link':x['bank_link'],'amount':fmt(x['amount']),'eligible':bool(valid),'allocated':fmt(pay_paid[rid]) if valid else None,'unallocated':fmt(x['amount']-pay_paid[rid]) if valid else None,'reserved':fmt(pay_reserved[rid]) if valid else None})
    public_alloc=[{'id':a['id'],'type':'payment' if a['code']==ALLOC else 'credit','invoice_id':a['invoice'],'source_id':a['source'],'due_id':a['due'] or None,'date':str(a['date']) if a['date'] else None,'invoice_number':sid(invoices[a['invoice']]['r']['values'].get('invoice_number')) if a['invoice'] in invoices else None,'source_label':sid((payments[a['source']]['r']['values'].get('payment_reference') if a['code']==ALLOC else invoices[a['source']]['r']['values'].get('invoice_number'))) if a['source'] in (payments if a['code']==ALLOC else invoices) else None,'amount':fmt(a['amount']),'status':a['status'],'valid':bool(a['valid'] and a['invoice'] not in invalid_targets and a['source'] not in invalid_targets)} for a in allocations]
    result={'as_of':str(cutoff),'invoices':out,'payments':pout,'allocations':public_alloc,'issues':issues,'summary':[{'direction':dr,'currency':cur,**{k:(fmt(val) if group['included'] else None) if isinstance(val,Decimal) else val for k,val in group.items()}} for (dr,cur),group in sorted(summary.items())],'note':'Situation indicative des données actuellement enregistrées à la date de coupure. Seules les pièces et affectations approuvées et les règlements déclarés effectifs sont retenus. Les affectations non approuvées réservent les montants, même futures, sans réduire les encours. Les affectations approuvées futures réservent aussi la capacité mais ne réduisent pas la situation à la date de coupure. Pas de certification, pas de conversion ni de comptabilisation.'}
    return result,dependencies,active


def validate_business_cycle(previous,records):
    changed={rid for rid in set(previous)|set(records) if previous.get(rid)!=records.get(rid) and ((records.get(rid) or previous[rid])[0] in CODES)}
    if not changed or not any(code in (ALLOC,CREDIT) and not r.get('deleted') for code,r in records.values()):return
    # Existing draft/legacy invoices stay editable. An active allocation must not be
    # created invalid or become invalid because of a linked record change.
    report,deps,active=analyze(records)
    invalid={x['id'] for x in report['allocations'] if not x['valid']}
    if not invalid:return
    old,_,_=analyze(previous);old_bad={x['id'] for x in old['allocations'] if not x['valid']}
    def touches(rid):
        seen=set();todo=[rid]
        while todo:
            p=todo.pop()
            if p in seen:continue
            if p in changed:return True
            seen.add(p);todo.extend(deps[p]-seen)
        return False
    if any(rid not in old_bad or touches(rid) for rid in invalid):fail('Lettrage invalide ou capacité dépassée : contrôler les factures, échéances et règlements liés.')


def allocation_open(records,row):
    year=records.get(row.get('year'));dt=iso(row['values'].get('allocated_on'))
    if not year or year[0]!='core.fiscal_year' or year[1].get('deleted') or year[1].get('company')!=row.get('company') or truth(year[1]['values'].get('closed')):fail('Exercice d’affectation absent ou clôturé.')
    for code,p in records.values():
        if code=='core.period' and not p.get('deleted') and p.get('company')==row.get('company') and p.get('year')==row.get('year') and truth(p['values'].get('closed')):
            start,end=iso(p['values'].get('start_date')),iso(p['values'].get('end_date'))
            if start and end and dt and start<=dt<=end:fail('Période d’affectation clôturée.')

class Allocation(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision:int=Field(ge=0,le=2147483646)
    kind:Literal['payment','credit']
    invoice_id:str=Field(min_length=1,max_length=128)
    source_id:str=Field(min_length=1,max_length=128)
    due_id:str|None=Field(default=None,max_length=128)
    year_id:str=Field(min_length=1,max_length=128)
    allocated_on:str=Field(min_length=10,max_length=10)
    amount:str=Field(min_length=1,max_length=32)

@router.get('/workspaces/{wid}/business-cycle')
def report(wid:str,as_of:str=Query(min_length=10,max_length=10),user=Depends(c.require_user)):
    dt=iso(as_of)
    if not dt:fail('Date de coupure invalide.')
    with c.engine().begin() as conn:
        space,role=c.indexed_read(conn,wid,user);rec=c.record_map(json.loads(space['state']));data,_,_=analyze(rec,dt)
        data.update(revision=space['revision'],label=space['label'],can_create=role in ('editor','reviewer'),years=[{'id':rid,'label':sid(r['values'].get('label')),'start':sid(r['values'].get('start_date')),'end':sid(r['values'].get('end_date'))} for rid,(code,r) in rec.items() if code=='core.fiscal_year' and not r.get('deleted') and not truth(r['values'].get('closed'))]);return data

@router.post('/workspaces/{wid}/business-cycle/allocations',dependencies=[Depends(c.write_guard)])
def create(wid:str,b:Allocation,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.lock_workspace(conn,wid,user)
        if role not in ('editor','reviewer'):fail('Lecture seule.',403)
        if b.revision!=space['revision']:fail('Dossier modifié : actualiser avant de lettrer.',409)
        amount=d(b.amount);dt=iso(b.allocated_on)
        if amount is None or amount<=0 or not dt:fail('Montant ou date invalide.')
        if b.kind=='credit' and b.due_id:fail('Avoir sur échéancier non pris en charge.')
        state=json.loads(space['state']);rec=c.record_map(state);cid=space['company_id'];stamp=datetime.now(timezone.utc).isoformat();rid=str(uuid4());code=ALLOC if b.kind=='payment' else CREDIT
        v={'invoice_id':b.invoice_id,'allocated_on':str(dt),'source_type':'manual'}
        if code==ALLOC:v.update(payment_id=b.source_id,invoice_amount=fmt(amount),payment_amount=fmt(amount),invoice_due_id=b.due_id or None)
        else:v.update(credit_note_id=b.source_id,amount=fmt(amount))
        row={'id':rid,'company':cid,'year':b.year_id,'values':v,'status':'draft','version':1,'created':stamp,'updated':stamp};allocation_open(rec,row)
        state['rows'].setdefault(code,[]).append(row)
        result=c.commit_workspace(conn,space,role,user,state);return {'id':rid,'revision':result['revision'],'status':'draft'}
