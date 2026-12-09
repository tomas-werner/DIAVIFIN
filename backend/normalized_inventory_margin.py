"""RC03.3 analytical inventory workpaper, not a statutory stock valuation.
Memory-only, read-only. Current register, declared cutoff evidence, verified sale
invoice postings. No inferred zero, no postings, no production authorization.
"""
from decimal import Decimal
from collections import defaultdict
from . import normalized_cost_price as cost, normalized_project_forecast as f
from . import normalized_budget_actual as b, normalized_commercial_proposals as p
from . import normalized_commercial_allocations as a, normalized_commercial_drafts as d
from . import normalized_auxiliary_reconciliation as r

STATES={'wip','finished','sold','unknown'}

def prepare(c,company,login,scenario,periods,project,account_rules,**opts):
    d._guard(c);co=p.ident(company);pid=p.ident(project)
    src=f.prepare(c,co,login,scenario,periods,pid,account_rules,**opts)
    plan=src['actual']['unit_result']
    if not plan or plan['origin']!='property_register_current':p.fail('Registre immobilier requis pour cette recette')
    keys={p.ident(int(u['key'])) for u in plan['units']};sales=[];units=[]
    for key in sorted(keys):
        u=a._valid(b._one(c,'sector.property_unit',co,key));units.append(u)
        sales.extend(r._rows(c,'SELECT * FROM sector.property_sale WHERE company_id=:co AND unit_id=:uid ORDER BY id',dict(co=co,uid=key)))
    # Include every revenue line of this project and unassigned sales lines,
    # excluding stock variations (713), financial and other income.
    sales_lines=[];other_class7=[];unassigned=[];stock=[];evidence=[]
    for pe in src['period_ids']:
        comp=b.compare(c,co,login,scenario,pe)
        for row in comp['rows']:
            if row['actual'] is None or row['project_id'] not in (pid,None):continue
            code=row['account_code']
            if code.startswith(('711','712')):
                for lid in row['actual_line_ids']:
                    z=b._one(c,'accounting.journal_line',co,lid)
                    x=dict(line_id=lid,entry_id=z['entry_id'],account_code=code,project_id=z['project_id'],net_credit=b._fmt(p.money(z['credit'])-p.money(z['debit'])))
                    (sales_lines if row['project_id']==pid else unassigned).append(x)
            elif code.startswith('7') and row['project_id']==pid:
                other_class7.append(dict(account_code=code,net_credit=b._fmt(-Decimal(row['actual'])),line_ids=row['actual_line_ids']))
        for z in r._rows(c,"""SELECT l.id,l.entry_id,l.account_id,l.debit,l.credit,l.project_id,ac.code FROM accounting.journal_line l
        JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id)
        JOIN accounting.account ac ON (ac.company_id,ac.id)=(l.company_id,l.account_id)
        JOIN accounting.journal j ON (j.company_id,j.id)=(e.company_id,e.journal_id)
        WHERE l.company_id=:co AND e.period_id=:pe AND l.project_id=:pid AND ac.code LIKE '31%'
        AND e.posting_state='posted' AND e.validation_status='validated' AND e.deleted_at IS NULL
        AND l.validation_status='validated' AND l.deleted_at IS NULL AND j.journal_type NOT IN ('opening','closing','result_closing','year_end_closing','result_transfer','result_allocation') ORDER BY l.id""",dict(co=co,pe=pe,pid=pid)):
            stock.append(dict(line_id=z['id'],entry_id=z['entry_id'],account_code=z['code'],net_debit=b._fmt(p.money(z['debit'])-p.money(z['credit']))))
    # Include current sale rows, related invoices/credits, link and decision rows
    # in the snapshot; source changes require re-review of assumptions.
    for s in sales:
        if s['contract_id'] is not None:
            evidence.append(r._rows(c,'SELECT * FROM operations.contract WHERE company_id=:co AND id=:cid',dict(co=co,cid=p.ident(s['contract_id']))))
        if s['invoice_id'] is None:continue
        iid=p.ident(s['invoice_id'])
        invoices=r._rows(c,'SELECT * FROM operations.invoice WHERE company_id=:co AND (id=:iid OR original_invoice_id=:iid) ORDER BY id',dict(co=co,iid=iid))
        for inv in invoices:
            x=dict(co=co,iid=inv['id']);links=r._rows(c,'SELECT * FROM cloud4.commercial_draft_link WHERE company_id=:co AND invoice_id=:iid ORDER BY id',x)
            evidence.append([inv,r._rows(c,'SELECT * FROM operations.invoice_line WHERE company_id=:co AND invoice_id=:iid ORDER BY id',x),links,[r._rows(c,'SELECT * FROM cloud4.commercial_workflow_event WHERE company_id=:co AND entry_id=:eid ORDER BY id',dict(co=co,eid=l['entry_id'])) for l in links]])
    result=dict(schema='diavifin.v5.rc033.inventory-source.v1',company_id=co,project_id=pid,scenario_id=p.ident(scenario),period_ids=src['period_ids'],start_date=src['start_date'],cutoff=src['cutoff'],currency='MAD',cost=src['actual'],company_unassigned_cost=src['company_unassigned_cost'],excluded_cost_lines=src['excluded_cost_lines'],units=units,sales=sales,sales_lines=sorted(sales_lines,key=lambda z:z['line_id']),unassigned_sales_lines=sorted(unassigned,key=lambda z:z['line_id']),other_class7=other_class7,stock_movements=stock,source_forecast_sha256=src['sha256'],sale_evidence_sha256=p.digest(evidence),current_register_not_historical=True)
    result['sha256']=p.digest(result);return result

def _mapping(x,keys,msg):return f._mapping(x,keys,msg)

def _verified_sale(c,src,unit,sale_id,recognized_on):
    co=src['company_id'];pid=src['project_id'];start=p.day(src['start_date']);end=p.day(src['cutoff'])
    sid=p.ident(sale_id);matches=[s for s in src['sales'] if s['unit_id']==unit['id'] and s['id']==sid]
    if len(matches)!=1:p.fail('Vente absente ou hors bien')
    s=a._valid(matches[0]);active=[x for x in src['sales'] if x['unit_id']==unit['id'] and x['deleted_at'] is None and x['validation_status']=='validated' and x['state']!='cancelled']
    if len(active)!=1 or s['state']!='completed' or unit['state']!='sold':p.fail('Vente unique achevee et bien vendu requis')
    if s['final_deed_on'] is None or s['source_document_id'] is None:p.fail('Acte definitif documente requis')
    p.ident(s['source_document_id']);deed=p.day(s['final_deed_on']);when=p.day(recognized_on)
    if not start<=deed<=when<=end:p.fail('Vente hors horizon ou reconnaissance avant acte')
    buyer=p.ident(s['buyer_party_id']);iid=p.ident(s['invoice_id']);p.money(s['agreed_price'])
    if s['contract_id'] is not None:
        ct=a._valid(b._one(c,'operations.contract',co,s['contract_id']))
        if ct['contract_type']!='sale' or ct['party_id']!=buyer or ct['project_id']!=pid or ct['currency_code']!='MAD':p.fail('Contrat de vente incompatible')
    party=a._valid(a._one(c,'operations.party',co,buyer))
    if not p.flag(party['is_customer']):p.fail('Acquereur non client')
    # Each invoice must be dedicated to one unit; ambiguous split sales fail.
    refs=r._rows(c,"SELECT id FROM sector.property_sale WHERE company_id=:co AND invoice_id=:iid AND deleted_at IS NULL AND state<>'cancelled'",dict(co=co,iid=iid))
    if len(refs)!=1 or refs[0]['id']!=sid:p.fail('Facture partagee entre ventes')
    original=a._valid(b._one(c,'operations.invoice',co,iid))
    if original['invoice_kind']!='invoice' or original['original_invoice_id'] is not None:p.fail('Facture origine invalide')
    invoices=[original]+[x for x in r._rows(c,'SELECT * FROM operations.invoice WHERE company_id=:co AND original_invoice_id=:iid AND deleted_at IS NULL ORDER BY id',dict(co=co,iid=iid)) if x['validation_status']=='validated']
    net=p.ZERO;line_ids=[];inv_ids=[];entries=[]
    for inv in invoices:
        a._valid(inv);a._mad(inv);did=p.ident(inv['id']);dt=p.day(inv['invoice_date']);credit=did!=iid
        if inv['direction']!='sale' or inv['party_id']!=buyer or inv['invoice_kind']!=('credit_note' if credit else 'invoice') or not start<=dt<=end or (credit and dt<p.day(original['invoice_date'])):p.fail('Facture ou avoir hors perimetre')
        if inv['project_id']!=pid:p.fail('Facture hors projet')
        if s['contract_id'] is not None and inv.get('contract_id')!=s['contract_id']:p.fail('Marche de vente divergent')
        if credit and inv['original_invoice_id']!=iid:p.fail('Avoir hors origine')
        links=r._rows(c,'SELECT * FROM cloud4.commercial_draft_link WHERE company_id=:co AND invoice_id=:iid ORDER BY id',dict(co=co,iid=did))
        if len(links)!=1:p.fail('Liaison comptable unique requise')
        l=links[0];v=r._approved(c,co,l);eid=p.ident(l['entry_id'])
        if v['source_kind']!='invoice' or v['source_id']!=did or v['period_id'] not in src['period_ids'] or p.day(v['accounting_date'])>end:p.fail('Ecriture hors perimetre')
        invoice_lines=a._rows(c,'operations.invoice_line','company_id=:co AND invoice_id=:iid AND deleted_at IS NULL',dict(co=co,iid=did))
        if not invoice_lines:p.fail('Facture sans lignes')
        ht=p.ZERO
        for il in invoice_lines:
            a._valid(il);acc=a._valid(b._one(c,'accounting.account',co,il['account_id']))
            if not acc['code'].startswith(('711','712')) or (il['project_id'] if il['project_id'] is not None else inv['project_id'])!=pid:p.fail('Facture multi-projet ou non commerciale')
            amount=p.money(il['net_amount']);tax=p.money(il['tax_amount']);gross=p.money(il['gross_amount'])
            if amount<=0 or amount+tax!=gross:p.fail('Facture incoherente')
            ht+=amount
        posted=[x for x in src['sales_lines'] if x['entry_id']==eid]
        if not posted or sum((Decimal(x['net_credit']) for x in posted),p.ZERO)!=(-ht if credit else ht):p.fail('Produit comptable HT divergent')
        # Reject any missing revenue dimensions or other sales lines on this entry.
        if any(x['entry_id']==eid for x in src['unassigned_sales_lines']):p.fail('Produit non affecte')
        net+=-ht if credit else ht;line_ids.extend(x['line_id'] for x in posted);inv_ids.append(did);entries.append(eid)
    if net<0 or len(set(line_ids))!=len(line_ids) or len(set(entries))!=len(entries):p.fail('Produit net ou liaison invalide')
    return dict(sale_id=sid,invoice_ids=inv_ids,entry_ids=entries,revenue_line_ids=sorted(line_ids),revenue_ht=b._fmt(net),recognized_on=recognized_on,final_deed_on=s['final_deed_on'])

def calculate(c,company,login,scenario,periods,project,account_rules,review,**opts):
    src=prepare(c,company,login,scenario,periods,project,account_rules,**opts)
    _mapping(review,{'source_sha256','reference','coverage_confirmed','unit_reviews'},'Revue de valorisation incomplete')
    if review['source_sha256']!=src['sha256']:p.fail('Sources modifiees: nouvelle revue requise')
    p.string(review['reference'],500)
    if type(review['coverage_confirmed']) is not bool:p.fail('Confirmation explicite requise')
    ur=review['unit_reviews'];plan=src['cost']['unit_result'];_mapping(ur,{x['key'] for x in plan['units']},'Chaque bien doit etre revu')
    units={str(x['id']):x for x in src['units']};rows=[];issues=[];used_lines=set();used_inv=set()
    for u in plan['units']:
        k=u['key'];spec=_mapping(ur[k],{'state','opening_cost','nrv','evidence_reference','recognized_on','sale_id'},'Revue unitaire invalide')
        state=spec['state'];raw=units[k]
        if state not in STATES:p.fail('Etat de valorisation invalide')
        p.string(spec['evidence_reference'],500);opening=f._nullable(spec['opening_cost']);nrv=f._nullable(spec['nrv']);period=f._nullable(u['allocated_cost']);gross=f._sum([opening,period]);sale=None
        # Explicit zero opening allowed only as a declared hypothesis, not a ledger proof.
        if state=='sold':
            if nrv is not None:p.fail('VNR non applicable au bien vendu')
            sale=_verified_sale(c,src,raw,spec['sale_id'],spec['recognized_on'])
            if used_lines.intersection(sale['revenue_line_ids']) or used_inv.intersection(sale['invoice_ids']):p.fail('Double reconnaissance du produit')
            used_lines.update(sale['revenue_line_ids']);used_inv.update(sale['invoice_ids'])
        else:
            if spec['sale_id'] is not None or spec['recognized_on'] is not None:p.fail('Vente sur bien non reconnu')
            if state in ('wip','finished') and (raw['state']=='sold' or any(x['unit_id']==raw['id'] and x['state']=='completed' and x['validation_status']=='validated' and x['deleted_at'] is None for x in src['sales'])):p.fail('Bien vendu non rapproche: etat inconnu requis')
            if state=='unknown' and nrv is not None:p.fail('VNR sur etat inconnu')
        if not review['coverage_confirmed']:gross=None
        revenue=Decimal(sale['revenue_ht']) if sale else None
        inv_gross=gross if state in ('wip','finished') else None
        impairment=max(inv_gross-nrv,p.ZERO) if inv_gross is not None and nrv is not None else None
        inv_net=inv_gross-impairment if impairment is not None else None
        cogs=gross if state=='sold' else None
        margin=revenue-cogs if revenue is not None and cogs is not None else None
        if gross is None or state=='unknown' or (state in ('wip','finished') and nrv is None):issues.append(dict(kind='unit_review_incomplete',unit_key=k))
        rows.append(dict(unit_key=k,label=u['label'],state=state,opening_cost=b._fmt(opening),period_selected_cost=b._fmt(period),gross_cost=b._fmt(gross),inventory_gross=b._fmt(inv_gross),nrv=b._fmt(nrv),impairment=b._fmt(impairment),inventory_net=b._fmt(inv_net),cost_of_sold=b._fmt(cogs),revenue_ht=b._fmt(revenue),margin=b._fmt(margin),margin_pct=f._percent(margin,revenue),sale=sale,evidence_reference=spec['evidence_reference']))
    unresolved=[x for x in src['sales_lines'] if x['line_id'] not in used_lines]
    if unresolved:issues.append(dict(kind='unmatched_project_sales',line_ids=[x['line_id'] for x in unresolved]))
    if src['unassigned_sales_lines']:issues.append(dict(kind='company_unassigned_sales_review',line_ids=[x['line_id'] for x in src['unassigned_sales_lines']]))
    if src['company_unassigned_cost'] is not None or any(src['excluded_cost_lines'].values()) or plan['issues']:issues.append(dict(kind='cost_or_unit_scope_review'))
    if not review['coverage_confirmed']:issues.append(dict(kind='coverage_not_confirmed'))
    unknown=any(x['state']=='unknown' for x in rows)
    def total(field,states):
        vals=[f._nullable(x[field]) for x in rows if x['state'] in states]
        return f._sum(vals) if not unknown and review['coverage_confirmed'] else None
    opening=f._sum([f._nullable(x['opening_cost']) for x in rows]);gross=total('gross_cost',STATES);wip=total('inventory_gross',{'wip'});finished=total('inventory_gross',{'finished'});cogs=total('cost_of_sold',{'sold'});imp=total('impairment',{'wip','finished'});stock=total('inventory_net',{'wip','finished'});verified=f._sum([f._nullable(x['revenue_ht']) for x in rows if x['state']=='sold']);project_rev=verified if not unresolved and not src['unassigned_sales_lines'] and not unknown and review['coverage_confirmed'] and not plan['issues'] else None
    if gross is not None and f._sum([wip,finished,cogs])!=gross:p.fail('Conservation des couts non respectee')
    if stock is not None and f._sum([wip,finished])-imp!=stock:p.fail('Conservation du stock non respectee')
    pm=project_rev-cogs if project_rev is not None and cogs is not None else None
    result=dict(schema='diavifin.v5.rc033.inventory-margin.v1',company_id=src['company_id'],project_id=src['project_id'],start_date=src['start_date'],cutoff=src['cutoff'],currency='MAD',metrics=dict(opening_cost=b._fmt(opening),period_selected_cost=src['cost']['total_selected_cost'],gross_cost=b._fmt(gross),wip_gross=b._fmt(wip),finished_gross=b._fmt(finished),cost_of_sold=b._fmt(cogs),impairment=b._fmt(imp),inventory_net=b._fmt(stock),verified_unit_revenue_ht=b._fmt(verified),unmatched_project_sales_ht=b._fmt(sum((Decimal(x['net_credit']) for x in unresolved),p.ZERO)),project_revenue_ht=b._fmt(project_rev),project_margin=b._fmt(pm),project_margin_pct=f._percent(pm,project_rev),stock_31_net_movement=b._fmt(sum((Decimal(x['net_debit']) for x in src['stock_movements']),p.ZERO)) if src['stock_movements'] else None),units=rows,unmatched_sales=unresolved,unassigned_sales=src['unassigned_sales_lines'],other_class7=src['other_class7'],stock_movements=src['stock_movements'],issues=issues,review_reference=review['reference'],source_sha256=src['sha256'],review_sha256=p.digest(review),scope='conditional analytical workpaper; opening and readiness/recognition evidence declared; period costs selected by RC03.1; no full-life certification, no stock posting',certified_inventory_valuation=False,realized_margin_certified=False,production_authorized=False,postgresql_runtime_verified=False)
    result['sha256']=p.digest(result);return result
