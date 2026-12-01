"""RC31.7: documentary invoice VAT vs controlled journal movements.
No legal tax point, tax eligibility, deductible VAT or declaration calculation.
All tax account roles are explicit; only RC27.1 invoice provenance is accepted.
The report and its exports are ephemeral, revision-bound and read-only.
"""
from collections import defaultdict, Counter
from decimal import Decimal
from typing import Literal
import csv, io, json
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import Field
from . import collaboration as c, accounting_reference as ref, accounting_ledger as l, accounting_proposals as ap, business_cycle as b
from .bi_portfolio import csv_cell

router=APIRouter(prefix='/api/collab',tags=['vat-reconciliation'])
PREFIX={'sale':'4455','purchase':'3455'}
MAX_RECORDS=50000
MAX_MOVEMENTS=10000
NOTE=('Papier de travail en MAD : TVA documentaire des pieces approuvees versus mouvements du journal controle, hors a-nouveaux. '
      'Les montants des achats ne sont pas une TVA deductible certifiee. Aucun calcul de TVA exigible, prorata fiscal, '
      'declaration, report de credit ou ecriture automatique. Les regimes de paiement, acomptes, regularisations et comptes de liquidation restent a traiter.')

class Request(ref.Review):
    start:str=Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    end:str=Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    sale_accounts:list[str]=Field(default_factory=list,max_length=200)
    purchase_accounts:list[str]=Field(default_factory=list,max_length=200)
    confirm_scope:bool=False
    scope_reference:str=Field(min_length=1,max_length=500)

class Export(Request):
    expected_digest:str=Field(pattern=r'^[0-9a-f]{64}$')
    dataset:Literal['documents','movements','issues','json']='json'


def report(rec,cid,q):
    if len(rec)>MAX_RECORDS:ref.fail('Dossier trop volumineux pour le rapprochement TVA.',413)
    # Scope is explicit even if the pure function is reused outside the route.
    rec={i:(k,r) for i,(k,r) in rec.items() if (i==cid if k==l.COMPANY else r.get('company')==cid)}
    if not q.confirm_scope or not l.text(q.scope_reference,500):ref.fail('Confirmer et documenter le perimetre des comptes TVA.')
    start,end=b.iso(q.start),b.iso(q.end)
    if not start or not end or start>end:ref.fail('Intervalle invalide.')
    profile=ref.record(rec,q.profile_id,ref.BATCH,cid)
    if ref.val(profile,'target_code')!=ref.TARGET:ref.fail('Profil indisponible.',404)
    ref.verify_profiles(rec);m=ref.receipt(profile);p=m['profile'];year=p['year_id']
    fy=l.row(l.FY,rec,year,cid);co=l.row(l.COMPANY,rec,cid,cid)
    ys,ye=b.iso(l.val(fy,'start_date')),b.iso(l.val(fy,'end_date'))
    if l.val(co,'currency_code')!='MAD' or not ys or not ye or not ys<=start<=end<=ye:ref.fail('Exercice et devise MAD requis.')
    current=ref.require_general_model(rec,cid,year,start,end,required=True)
    if current[0]['id']!=profile['id']:ref.fail('Choisir la version applicable la plus recente.',409)
    # Existing ledger models use these invoice VAT families, not liquidation accounts.
    inventory={a['id']:a for a in ref.inventory(rec,cid)}
    selected={};accounts=[]
    for direction,ids in [('sale',q.sale_accounts),('purchase',q.purchase_accounts)]:
        for aid in sorted(ids):
            a=inventory.get(aid)
            if aid in selected or not a or not a['active'] or not a['leaf'] or a['issues'] or not a['code'].startswith(PREFIX[direction]):ref.fail('Compte TVA duplique, non mouvementable ou incompatible avec le role documentaire.')
            selected[aid]=direction;accounts.append({'account_id':aid,'code':a['code'],'name':a['name'],'direction':direction})
    if not selected:ref.fail('Selectionner les comptes TVA de facturation a rapprocher.')
    audit=ref.audit(rec,cid,p,q.assignments)
    docs={};issues=[];moves=[];lines=[]
    def issue(code,rid,message):issues.append({'code':code,'record_id':rid,'message':message})
    for x in audit['lines']:
        if not q.start<=x['date']<=q.end:continue
        lines.append(x)
        z=docs.setdefault(x['invoice_id'],{'invoice_id':x['invoice_id'],'number':x['number'],'date':x['date'],'direction':x['direction'],'kind':x['kind'],'document_vat':b.ZERO,'base':b.ZERO,'ledger_vat':b.ZERO,'entry_ids':[],'rule_issues':0,'pending':0,'reversals':0,'invalid':False})
        z['document_vat']+=Decimal(x['vat']);z['base']+=Decimal(x['base']);z['rule_issues']+=int(x['control']!='RATE_MATCH')
    for x in audit['excluded_invoices']:
        if not x['date'] or q.start<=x['date']<=q.end:issue('EXCLUDED_DOCUMENT',x['invoice_id'],x['reason'])
    for rid in audit['orphan_line_ids']:issue('ORPHAN_DOCUMENT_LINE',rid,'Ligne de facture sans parent valide dans exercice.')
    # Include excluded/missing-date records and unselected invoice VAT accounts in the issue register.
    entries,grouped=l.group(rec)
    def source(entry):
        mark=entry.get(ap.MARK)
        if not isinstance(mark,dict) or mark.get('schema')!=ap.VERSION or mark.get('source_kind')!='invoice':return None
        if mark.get('sha256')!=ap.digest({k:v for k,v in mark.items() if k!='sha256'}):return None
        iid=mark.get('source_id');src=rec.get(iid) if isinstance(iid,str) else None
        if not src or src[0]!=b.INV or not l.active(src[1]) or src[1].get('company')!=cid:return None
        return iid
    totals={d:{'document_vat':b.ZERO,'selected_ledger_vat':b.ZERO,'unselected_ledger_vat':b.ZERO,'unlinked_ledger_vat':b.ZERO,'linked_ledger_vat':b.ZERO} for d in PREFIX}
    for z in docs.values():totals[z['direction']]['document_vat']+=z['document_vat']
    for eid,e in sorted(entries.items()):
        if e['company']!=cid or e['year']!=year:continue
        dt=b.iso(l.val(e,'accounting_date'));reverse=e.get('ledger_reversal_of');origin=entries.get(reverse) if isinstance(reverse,str) else None
        iid=source(origin) if origin else source(e);doc=docs.get(iid);taxlines=[]
        for row in grouped[eid]:
            aid=l.val(row,'account_id');a=inventory.get(aid);ac=a['code'] if a else str(row.get('ledger_account_code') or '')
            direction=next((k for k,prefix in PREFIX.items() if ac.startswith(prefix)),None)
            if direction:taxlines.append((row,aid,ac,direction))
        if not dt:
            if taxlines or doc:issue('UNDATED_ENTRY',eid,'Date comptable absente ou invalide.');
            if doc:doc['invalid']=True
            continue
        if not start<=dt<=end:
            if doc and not reverse:doc['invalid']=True;issue('ENTRY_OUTSIDE_PERIOD',eid,'Piece dans intervalle, ecriture hors intervalle.')
            continue
        if not taxlines and not doc:continue
        try:_,opening,_=l.validate_entry(rec,e,grouped[eid])
        except HTTPException:
            issue('INVALID_LEDGER_ENTRY',eid,'Ecriture controlee incoherente : montants non retenus.');
            if doc:doc['invalid']=True
            continue
        if opening:
            if taxlines:issue('OPENING_EXCLUDED',eid,'A-nouveaux TVA exclus des mouvements de la periode.')
            continue
        if e['status']!='approved':
            issue('PENDING_ENTRY',eid,'Ecriture non approuvee exclue des mouvements.')
            if doc:doc['pending']+=1
            continue
        if doc:
            doc['entry_ids'].append(eid)
            if reverse:doc['reversals']+=1;issue('REVERSAL',eid,'Contrepassation liee a une piece : controle manuel necessaire.')
            elif str(dt)!=doc['date']:doc['invalid']=True;issue('DATE_GAP',eid,'Date de piece et date comptable differentes.')
            if not reverse:
                mark=e[ap.MARK];cfg=mark.get('configuration',{});aid=cfg.get('tax_account_id')
                try:
                    tax=Decimal(mark['tax']);expected=abs(doc['document_vat'])
                    if tax!=expected or (tax!=0 and (aid not in selected or selected[aid]!=doc['direction'] or not any(a==aid for _,a,_,_ in taxlines))):raise ValueError()
                except (ValueError,TypeError,KeyError,ArithmeticError):doc['invalid']=True;issue('PROVENANCE_GAP',eid,'TVA de provenance ou compte de TVA non conforme au perimetre choisi.')
        for row,aid,ac,direction in sorted(taxlines,key=lambda x:x[0]['id']):
            de=l.amount(l.val(row,'debit'));cr=l.amount(l.val(row,'credit'));net=cr-de if direction=='sale' else de-cr
            mapped=selected.get(aid)==direction;linked=bool(doc and doc['direction']==direction and mapped)
            state='LINKED' if linked else 'UNSELECTED_ACCOUNT' if not mapped else 'UNLINKED'
            if not mapped:issue('UNSELECTED_ACCOUNT',row['id'],'Mouvement sur compte de TVA de facturation non selectionne.')
            elif not linked:issue('UNLINKED_MOVEMENT',row['id'],'Mouvement sans lien explicite vers une piece eligible de la periode.')
            if doc and not linked:doc['invalid']=True
            g=totals[direction];g['selected_ledger_vat' if mapped else 'unselected_ledger_vat']+=net
            if mapped:g['linked_ledger_vat' if linked else 'unlinked_ledger_vat']+=net
            if linked:doc['ledger_vat']+=net
            moves.append({'line_id':row['id'],'entry_id':eid,'entry_number':l.val(e,'entry_number'),'date':str(dt),'account_id':aid,'account_code':ac,'direction':direction,'debit':b.fmt(de),'credit':b.fmt(cr),'signed_vat':b.fmt(net),'invoice_id':iid if doc else None,'reversal_of':reverse,'control':state})
    # Legacy/orphan journal lines cannot silently become controlled actuals.
    for rid,(k,r) in rec.items():
        if k!=l.LINE or not l.active(r) or r.get('year')!=year or l.val(r,'entry_id') in entries:continue
        aid=l.val(r,'account_id');ac=inventory.get(aid,{}).get('code','');parent=rec.get(l.val(r,'entry_id')) if isinstance(l.val(r,'entry_id'),str) else None
        dt=b.iso(l.val(parent[1],'accounting_date')) if parent and parent[0]==l.ENTRY else None
        if (aid in selected or ac.startswith(tuple(PREFIX.values()))) and (not dt or start<=dt<=end):issue('LEGACY_OR_ORPHAN',rid,'Ligne historique/non controlee : rapprochement manuel requis, montant exclu.')
    if len(moves)>MAX_MOVEMENTS:ref.fail('Plus de 10 000 mouvements : reduire intervalle.',413)
    out=[]
    for iid,z in sorted(docs.items(),key=lambda x:(x[1]['date'],x[0])):
        original_count=sum(not entries[e].get('ledger_reversal_of') for e in z['entry_ids'])
        control='RULE_UNRESOLVED' if z['rule_issues'] else 'REVERSED' if z['reversals'] else 'PENDING' if z['pending'] else 'NO_POSTED_LINK' if original_count==0 else 'PROVENANCE_GAP' if original_count!=1 or z['invalid'] else 'AMOUNT_GAP' if z['ledger_vat']!=z['document_vat'] else 'MATCH'
        if control!='MATCH':issue(control,iid,'Piece a rapprocher avant utilisation du papier de travail.')
        # Missing linked posting is not a zero balance. Difference is informative only with a posted link.
        z['difference']=b.fmt(z['ledger_vat']-z['document_vat']) if z['entry_ids'] and not z['invalid'] else None
        z['ledger_vat']=b.fmt(z['ledger_vat']) if z['entry_ids'] and not z['invalid'] else None
        z['base']=b.fmt(z['base']);z['document_vat']=b.fmt(z['document_vat']);z['control']=control
        out.append(z)
    if not out and not moves:issue('EMPTY_SCOPE',year,'Aucune piece ou mouvement retenu : ne pas conclure a absence de TVA.')
    result={'engine':'diavifin.vat-reconciliation.rc317.v1','company_id':cid,'year_id':year,'profile_id':profile['id'],'profile_version':m['version'],'profile_sha256':m['sha256'],'standard':p['standard'],'revision':q.revision,'start':q.start,'end':q.end,'currency':'MAD','scope_reference':q.scope_reference,'accounts':accounts,'documents':out,'document_lines':lines,'movements':moves,'issues':sorted(issues,key=lambda x:(x['code'],x['record_id'])),'counts':dict(Counter(x['control'] for x in out)),'totals':[{'direction':d,**{k:b.fmt(v) for k,v in t.items()},'observed_gap':b.fmt(t['selected_ledger_vat']-t['document_vat'])} for d,t in totals.items()],'documentary_match':not issues,'tax_return_eligible':False,'note':NOTE}
    result['sha256']=ref.digest(result);return result


def current(wid,q,user):
    with c.engine().begin() as conn:
        space,_=c.indexed_read(conn,wid,user)
        if q.revision!=space['revision']:ref.fail('Dossier modifie : recalculer le rapprochement.',409)
        return report(c.record_map(json.loads(space['state'])),space['company_id'],q)

@router.post('/workspaces/{wid}/accounting-reference/vat-reconciliation',dependencies=[Depends(c.write_guard)])
def reconcile(wid:str,q:Request,user=Depends(c.require_user)):return current(wid,q,user)

FIELDS={'documents':'invoice_id number date direction kind base document_vat ledger_vat difference control entry_ids'.split(),'movements':'line_id entry_id entry_number date account_id account_code direction debit credit signed_vat invoice_id reversal_of control'.split(),'issues':'code record_id message'.split()}
NUMERIC={'base','document_vat','ledger_vat','difference','debit','credit','signed_vat'}
@router.post('/workspaces/{wid}/accounting-reference/vat-export',dependencies=[Depends(c.write_guard)])
def export(wid:str,q:Export,user=Depends(c.require_user)):
    result=current(wid,q,user)
    if result['sha256']!=q.expected_digest:ref.fail('Empreinte ou selection obsolete : recalculer.',409)
    if q.dataset=='json':return result
    keys=FIELDS[q.dataset];meta=['company_id','year_id','profile_id','profile_version','revision','start','end','currency','sha256']
    buf=io.StringIO(newline='');w=csv.writer(buf,delimiter=';',lineterminator='\r\n',quoting=csv.QUOTE_ALL);w.writerow(meta+keys)
    for row in result[q.dataset]:
        w.writerow([csv_cell(result[k]) for k in meta]+[row.get(k) if k in NUMERIC else csv_cell('|'.join(row[k]) if isinstance(row.get(k),list) else row.get(k)) for k in keys])
    return Response('\ufeff'+buf.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="DIAVIFIN_TVA_{q.dataset}.csv"','Cache-Control':'no-store'})
