"""RC19: current property register and documentary reconciliation, not an accounting ledger.
Company base currency only; linked treasury receipt is evidence, not another flow.
"""
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from hashlib import sha256
import csv, io, json, unicodedata
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from . import collaboration as c, business_cycle as bc

PROGRAM='sector.property_program'; UNIT='sector.property_unit'; SALE='sector.property_sale'; PAY='sector.property_payment'
CODES={PROGRAM,UNIT,SALE,PAY}; ZERO=Decimal(0)
CATEGORIES={'advance','personal_contribution','daam_sakane','bank_credit','other'}
UNIT_STATES={'available','reserved','sold','blocked','cancelled'}; SALE_STATES={'reserved','contracted','completed','cancelled'}
MAX_ROWS=20000
EXPORT_FIELDS={
 'sales':'id program program_id unit_id unit_code land_title unit_label buyer state workflow price advance_expected advance_received advance_remaining advance_due advance_status overdue company_received daam_received notary_balance notary_reference payment_count eligible'.split(),
 'payments':'id sale_id category status expected expected_on declared_received verified_received received_on notary_received notary_remitted notary_balance payment_id payment_method cheque_number notary_reference payment_status'.split(),
 'stock':'id program_id program unit_code label land_title state workflow list_price estimated_cost active_sales'.split(),
 'issues':'code record_id message blocking'.split(),
}
router=APIRouter(prefix='/api/collab',tags=['real-estate'])

def text(v):return v.strip() if isinstance(v,str) else ''
def key(v):return unicodedata.normalize('NFKC',text(v)).casefold()
def missing(v):return v is None or v==''
def amount(v):
    a=bc.d(v);return a if a is not None and a>=0 else None

def analyze(records,cutoff,include_treasury=True):
    active={rid:(code,r) for rid,(code,r) in records.items() if not r.get('deleted')}
    by=defaultdict(dict)
    for rid,(code,r) in active.items():by[code][rid]=r
    relevant=sum(len(by[code]) for code in CODES)
    if relevant>MAX_ROWS:raise HTTPException(422,'Registre immobilier trop volumineux pour ce pilote.')
    issues=[];hard=set();bad=defaultdict(set);links=defaultdict(set)
    def issue(code,rid,msg,blocking=False,refs=()):
        issues.append({'code':code,'record_id':rid,'message':msg,'blocking':blocking})
        if blocking:hard.add((code,rid));bad[rid].add(code)
        links[rid].update(refs)
    def ref(r,field,code,required=True):
        rid=r['id'];val=r['values'].get(field);target=bc.sid(val);p=by[code].get(target)
        if target:links[rid].add(target)
        if not p or p.get('company')!=r.get('company'):
            if required or not missing(val):issue('REF_'+field.upper(),rid,'Référence absente ou hors société : '+field,True)
            return None
        return p
    def duplicates(groups,code,msg):
        for ids in groups.values():
            if len(ids)>1:
                for rid in ids:issue(code,rid,msg,True)
    def date_field(r,field):
        v=r['values'].get(field);dt=bc.iso(v)
        if not missing(v) and dt is None:issue('DATE_'+field.upper(),r['id'],'Date invalide : '+field,True)
        return dt
    def money(r,field,required=False):
        v=r['values'].get(field);a=amount(v)
        if a is None and (required or not missing(v)):issue('AMOUNT_'+field.upper(),r['id'],'Montant absent ou invalide : '+field,True)
        return a
    company=next(iter(by['core.company'].values()),None);currency=bc.currency(company['values'].get('currency_code')) if company else None
    programs=defaultdict(list);units=defaultdict(list);titles=defaultdict(list);sales_by_unit=defaultdict(list);receipt_links=defaultdict(list)
    unit_program={};sale_unit={};sale_buyer={};sale_info={};payment_info={}
    for rid,r in by[PROGRAM].items():
        v=r['values'];ref(r,'project_id','core.project');code=key(v.get('program_code'))
        if not code or not text(v.get('name')):issue('PROGRAM_IDENTITY',rid,'Code ou nom du programme absent.',True)
        else:programs[(r.get('company'),code)].append(rid)
    duplicates(programs,'DUPLICATE_PROGRAM','Code programme en double.')
    for rid,r in by[UNIT].items():
        v=r['values'];p=ref(r,'program_id',PROGRAM);unit_program[rid]=p
        code=key(v.get('unit_code'));tf=key(v.get('land_title'))
        if not code or not text(v.get('label')):issue('UNIT_IDENTITY',rid,'Code ou désignation du bien absent.',True)
        if p and code:units[(p['id'],code)].append(rid)
        if tf:titles[(r.get('company'),tf)].append(rid)
        else:issue('MISSING_LAND_TITLE',rid,'Titre foncier manquant : vérifier le dossier.')
        if text(v.get('state')) not in UNIT_STATES:issue('UNIT_STATE',rid,'État du bien non renseigné ou invalide.',True)
        money(r,'list_price');money(r,'estimated_cost')
    duplicates(units,'DUPLICATE_UNIT','Code du bien en double dans le programme.')
    # A shared master land title may legitimately cover several units. Never merge or block it.
    for ids in titles.values():
        if len(ids)>1:
            for rid in ids:issue('SHARED_LAND_TITLE',rid,'Titre foncier partagé : confirmer la désignation individuelle.')
    for rid,r in by[SALE].items():
        v=r['values'];u=ref(r,'unit_id',UNIT);party=ref(r,'buyer_party_id',bc.PARTY);sale_unit[rid]=u;sale_buyer[rid]=party
        state=text(v.get('state'));price=money(r,'agreed_price',True);advance=money(r,'expected_advance')
        dates=[date_field(r,x) for x in ('reservation_on','preliminary_contract_on','final_deed_on')];due=date_field(r,'advance_due_on')
        chronological=[x for x in dates if x is not None]
        if chronological!=sorted(chronological):issue('SALE_DATES',rid,'Chronologie réservation, compromis, acte incohérente.',True)
        if state not in SALE_STATES:issue('SALE_STATE',rid,'État de la vente invalide.',True)
        if state=='completed' and not dates[2]:issue('MISSING_DEED',rid,'Acte définitif non daté.')
        if state!='cancelled' and u:sales_by_unit[u['id']].append(rid)
        if party and not bc.truth(party['values'].get('is_customer')):issue('BUYER_TYPE',rid,'Le tiers ne porte pas le statut client.',True)
        if price is not None and advance is not None and advance>price:issue('ADVANCE_GT_PRICE',rid,'Avance attendue supérieure au prix convenu.',True)
        if advance is None:issue('ADVANCE_UNKNOWN',rid,'Avance contractuelle non renseignée.')
        if advance and not due:issue('MISSING_ADVANCE_DUE',rid,'Échéance de l’avance non renseignée.')
        if not text(v.get('notary_reference')):issue('MISSING_NOTARY_REFERENCE',rid,'Référence notaire absente.')
        inv=ref(r,'invoice_id',bc.INV,False)
        if inv and (not party or inv['values'].get('party_id')!=party['id'] or inv['values'].get('direction')!='sale' or inv['values'].get('currency_code')!=currency):issue('INVOICE_MISMATCH',rid,'Facture liée incompatible avec l’acquéreur ou la devise.',True)
        sale_info[rid]=(price,advance,due,state)
    duplicates(sales_by_unit,'MULTIPLE_ACTIVE_SALES','Plusieurs ventes non annulées pour le même bien.')
    for uid,ids in sales_by_unit.items():
        u=by[UNIT][uid];states={sale_info[x][3] for x in ids}
        if u['values'].get('state') in ('available','cancelled') or ('completed' in states and u['values'].get('state')!='sold'):
            issue('UNIT_SALE_STATE',uid,'État du bien différent de la situation des ventes.')
    for uid,u in by[UNIT].items():
        if u['values'].get('state') in ('reserved','sold') and uid not in sales_by_unit:issue('MISSING_ACTIVE_SALE',uid,'Bien réservé ou vendu sans vente active.')
    for rid,r in by[PAY].items():
        v=r['values'];s=ref(r,'sale_id',SALE);p=ref(r,'payment_id',bc.PAY,False);cat=text(v.get('payment_category'))
        if cat not in CATEGORIES:issue('PAYMENT_CATEGORY',rid,'Catégorie de paiement invalide.',True)
        exp=money(r,'expected_amount');expected_on=date_field(r,'expected_on')
        vals={f:money(r,f) for f in ('received_amount','notary_received_amount','notary_remitted_amount')}
        ds={f:date_field(r,f.replace('_amount','_on')) for f in vals}
        for f,a in vals.items():
            if a and not ds[f]:issue('UNDATED_'+f.upper(),rid,'Montant positif sans date : '+f)
            if a is None and ds[f]:issue('MISSING_'+f.upper(),rid,'Date sans montant : '+f)
        received=vals['received_amount'];nr=vals['notary_received_amount'];nm=vals['notary_remitted_amount']
        if nr is not None and nm is not None and nm>nr:issue('NOTARY_OVER_REMIT',rid,'Reversement notaire supérieur aux fonds reçus.',True)
        if ds['notary_received_amount'] and ds['notary_remitted_amount'] and ds['notary_remitted_amount']<ds['notary_received_amount']:issue('NOTARY_DATE_ORDER',rid,'Reversement antérieur à la réception notaire.',True)
        if nm and (received is None or nm>received):issue('NOTARY_COMPANY_GAP',rid,'Reversement déclaré non couvert par la réception société.')
        if s and sale_info[s['id']][3]=='cancelled' and any(a and a>0 for a in vals.values()):issue('CANCELLED_SALE_FUNDS',rid,'Fonds déclarés sur une vente annulée : traiter le remboursement.')
        if p:
            receipt_links[p['id']].append(rid);pv=p['values'];buyer=sale_buyer.get(s['id']) if s else None
            if not buyer or pv.get('party_id')!=buyer['id'] or pv.get('direction')!='incoming' or pv.get('currency_code')!=currency:issue('RECEIPT_MISMATCH',rid,'Règlement lié incompatible avec le tiers, le sens ou la devise.',True)
            if received is not None and received>0 and bc.d(pv.get('amount'))!=received:issue('RECEIPT_AMOUNT_MISMATCH',rid,'Montant différent du règlement de trésorerie ; ventilation non prise en charge.',True)
            if received and ds['received_amount'] and bc.iso(pv.get('cleared_on'))!=ds['received_amount']:issue('RECEIPT_DATE_MISMATCH',rid,'Date de réception différente de la date d’encaissement déclaré.',True)
        if received and not p:issue('MISSING_RECEIPT_LINK',rid,'Réception société sans règlement de trésorerie lié.')
        payment_info[rid]=(r,s,p,cat,exp,expected_on,vals,ds)
    duplicates(receipt_links,'DUPLICATE_RECEIPT_LINK','Même règlement lié à plusieurs lignes immobilières.')
    if not include_treasury:return {'hard':hard,'links':links}
    treasury={}
    if payment_info:
        data,_,_=bc.analyze(records,cutoff);treasury={x['id']:x for x in data['payments']}
    def at_cutoff(a,dt):return None if a is None or (a>0 and dt is None) else (ZERO if dt and dt>cutoff else a)
    bysale=defaultdict(list);details=[]
    for rid,(r,s,p,cat,exp,expected_on,vals,ds) in payment_info.items():
        nr,nm,received=(at_cutoff(vals[f],ds[f]) for f in ('notary_received_amount','notary_remitted_amount','received_amount'))
        u=sale_unit.get(s['id']) if s else None;program=unit_program.get(u['id']) if u else None
        eligible=bool(s and u and program and bc.approved(s) and bc.approved(r) and not bad[rid] and not bad[s['id']] and not bad[u['id']] and not bad[program['id']] and sale_info[s['id']][3]!='cancelled' and currency)
        verified=None;tre=treasury.get(p['id']) if p else None
        if eligible and received==ZERO:verified=ZERO
        elif eligible and received is not None and received>0 and tre and tre['eligible'] and tre['amount']==bc.fmt(received):verified=received
        elif eligible and received and received>0:issue('UNVERIFIED_COMPANY_RECEIPT',rid,'Encaissement non confirmé par un règlement approuvé et effectif à la coupure.')
        if not eligible or bad[rid] or nr is None or nm is None or nm>nr:notary_balance=None
        else:notary_balance=nr-nm
        x={'id':rid,'sale_id':s['id'] if s else None,'category':cat,'status':r['status'],'expected':bc.fmt(exp),'expected_on':str(expected_on) if expected_on else None,'declared_received':bc.fmt(received),'verified_received':bc.fmt(verified),'received_on':str(ds['received_amount']) if ds['received_amount'] else None,'notary_received':bc.fmt(nr),'notary_remitted':bc.fmt(nm),'notary_balance':bc.fmt(notary_balance),'payment_id':p['id'] if p else None,'payment_method':text(p['values'].get('method')) if p else None,'cheque_number':text(p['values'].get('cheque_number')) if p else None,'notary_reference':text(r['values'].get('notary_reference')),'payment_status':tre['state'] if tre else None}
        details.append(x)
        if s:bysale[s['id']].append(x)
    result=[]
    def total(rows,f):
        if not rows or any(x[f] is None for x in rows):return None
        return sum((Decimal(x[f]) for x in rows),ZERO)
    for rid,r in by[SALE].items():
        u=sale_unit[rid];party=sale_buyer[rid];price,advance,due,state=sale_info[rid];p=unit_program.get(u['id']) if u else None;items=bysale[rid];adv=[x for x in items if x['category']=='advance'];daam=[x for x in items if x['category']=='daam_sakane'];valid=bool(bc.approved(r) and u and p and currency and not bad[rid] and not bad[u['id']] and not bad[p['id']] and state!='cancelled')
        av=total(adv,'verified_received') if valid else None;all_cash=total(items,'verified_received') if valid else None;aid=total(daam,'verified_received') if valid else None
        if advance is None or not valid:status='unknown'
        elif advance==ZERO:status='not_required'
        elif av is None:status='undocumented' if not adv else 'unverified'
        elif av>=advance:status='paid'
        elif av==ZERO:status='unpaid'
        else:status='partial'
        remaining=max(ZERO,advance-av) if valid and advance is not None and av is not None else None
        late=bool(remaining and due and due<cutoff)
        if all_cash is not None and price is not None and all_cash>price:issue('SALE_OVER_RECEIPT',rid,'Encaissements vérifiés supérieurs au prix convenu.')
        result.append({'id':rid,'program':text(p['values'].get('name')) if p else None,'program_id':p['id'] if p else None,'unit_id':u['id'] if u else None,'unit_code':text(u['values'].get('unit_code')) if u else None,'land_title':text(u['values'].get('land_title')) if u else None,'unit_label':text(u['values'].get('label')) if u else None,'buyer':text(party['values'].get('legal_name')) if party else None,'state':state,'workflow':r['status'],'price':bc.fmt(price),'advance_expected':bc.fmt(advance),'advance_received':bc.fmt(av),'advance_remaining':bc.fmt(remaining),'advance_due':str(due) if due else None,'advance_status':status,'overdue':late,'company_received':bc.fmt(all_cash),'daam_received':bc.fmt(aid),'notary_balance':bc.fmt(total(items,'notary_balance') if valid else None),'notary_reference':text(r['values'].get('notary_reference')),'payment_count':len(items),'eligible':valid})
    stock=[]
    for rid,r in by[UNIT].items():
        p=unit_program[rid];v=r['values'];stock.append({'id':rid,'program_id':p['id'] if p else None,'program':text(p['values'].get('name')) if p else None,'unit_code':text(v.get('unit_code')),'label':text(v.get('label')),'land_title':text(v.get('land_title')),'state':text(v.get('state')),'workflow':r['status'],'list_price':bc.fmt(amount(v.get('list_price'))),'estimated_cost':bc.fmt(amount(v.get('estimated_cost'))),'active_sales':len(sales_by_unit[rid])})
    for seq in (result,details,stock):seq.sort(key=lambda x:x['id'])
    issues.sort(key=lambda x:(x['code'],x['record_id']))
    return {'currency':currency,'as_of':str(cutoff),'sales':result,'payments':details,'stock':stock,'issues':issues,'summary':{'programs':len(by[PROGRAM]),'units':len(stock),'unit_states':dict(Counter(x['state'] for x in stock)),'sales':len(result),'advance_states':dict(Counter(x['advance_status'] for x in result)),'overdue':sum(x['overdue'] for x in result),'issues':len(issues)},'note':'Situation des données actuellement saisies, et non photographie historique. Avance = catégorie advance uniquement. Daam Sakane séparé. Fonds notaire non ajoutés aux encaissements société. Un montant absent ou non vérifié reste inconnu. Règlement approuvé et déclaré effectif, pas preuve bancaire indépendante. Pas de comptabilisation.'}


def validate_real_estate(previous,records):
    changed={rid for rid in set(previous)|set(records) if previous.get(rid)!=records.get(rid)}
    refs=CODES|{bc.PARTY,bc.PAY,bc.INV,'core.project','core.company'}
    if not any((records.get(rid) or previous[rid])[0] in refs for rid in changed) or not any(code in CODES for code,_ in records.values()):return
    new=analyze(records,date.max,False);old=analyze(previous,date.max,False)
    # Preserve incomplete legacy drafts; reject new structural violations, including
    # duplicate live sales and reused receipts, even if introduced by generic API.
    if new['hard']-old['hard']:raise HTTPException(422,'Contrôle immobilier : référence, montant, chronologie ou doublon invalide. Consulter le registre des anomalies.')
    for code,rid in new['hard']:
        pair=records.get(rid)
        if pair and rid in changed and bc.approved(pair[1]):raise HTTPException(422,'Approbation immobilière refusée : anomalie structurelle non résolue.')


def snapshot(conn,wid,user,cutoff):
    space,_=c.indexed_read(conn,wid,user);records=c.record_map(json.loads(space['state']));data=analyze(records,cutoff)
    data.update(revision=space['revision'],label=space['label']);data['digest']=sha256(c.dumps(data).encode()).hexdigest();return data

def cutoff_date(as_of):
    dt=bc.iso(as_of)
    if not dt:raise HTTPException(422,'Date de coupure invalide.')
    return dt

@router.get('/workspaces/{wid}/real-estate')
def estate_route(wid:str,as_of:str=Query(min_length=10,max_length=10),view:str=Query(default='sales',pattern='^(sales|payments|stock|issues)$'),offset:int=Query(default=0,ge=0,le=MAX_ROWS*20),limit:int=Query(default=50,ge=1,le=100),search:str=Query(default='',max_length=120),advance_status:str=Query(default='',pattern='^(|paid|partial|unpaid|undocumented|unverified|unknown|not_required|review)$'),user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        data=snapshot(conn,wid,user,cutoff_date(as_of));rows=data[view];needle=key(search)
        if needle:rows=[r for r in rows if any(needle in key(v) for v in r.values() if isinstance(v,str))]
        if view=='sales' and advance_status:
            states={'partial','unpaid','undocumented','unverified','unknown'} if advance_status=='review' else {advance_status}
            rows=[r for r in rows if r['advance_status'] in states]
        return {**{k:v for k,v in data.items() if k not in ('sales','payments','stock','issues')},'view':view,'rows':rows[offset:offset+limit],'total':len(rows),'offset':offset,'limit':limit}

def safe_csv(value):
    if value is None:return ''
    if isinstance(value,bool):return 'true' if value else 'false'
    s=str(value);return "'"+s if s.lstrip().startswith(('=','+','-','@','\t','\r','\n')) else s

@router.get('/workspaces/{wid}/real-estate/export')
def estate_export(wid:str,as_of:str=Query(min_length=10,max_length=10),digest:str=Query(pattern='^[0-9a-f]{64}$'),view:str=Query(default='sales',pattern='^(sales|payments|stock|issues)$'),user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        data=snapshot(conn,wid,user,cutoff_date(as_of))
        if data['digest']!=digest:raise HTTPException(409,'Sources modifiées : recalculer le registre avant export.')
        rows=data[view];out=io.StringIO(newline='');w=csv.writer(out,delimiter=';');fields=EXPORT_FIELDS[view];w.writerow(['revision','as_of','currency','digest',*fields])
        for row in rows:w.writerow([data['revision'],as_of,data['currency'] or '',digest,*[safe_csv(row.get(f)) for f in fields]])
        return Response('\ufeff'+out.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="DIAVIFIN_immobilier_{view}.csv"','Cache-Control':'no-store'})
