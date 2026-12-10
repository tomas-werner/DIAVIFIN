"""RC07.3: pure MAD workpaper for reviewed construction-market snapshots.

Not an API, tax determination, database adapter or authorization decision.
Caller must supply a complete, independently authorized and validated history
for ONE company/contract through cutoff. No draft is silently included or
omitted. Revisions are complete BOQ snapshots; quantities are period inputs.
Prices/taxes of previous certificates are never recalculated at newer rates.
No invoice or actual payment balance is inferred from a certificate.
"""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext
import re

ZERO=Decimal('0')
CENT=Decimal('0.01')
PRICE={'price_increase':1,'price_decrease':-1}
SETTLEMENT={'retention_withheld':-1,'retention_released':1,
            'advance_recovery':-1,'penalty':-1,'other_deduction':-1,'other_addition':1}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def rows(value):
    require(type(value) is list and len(value)<=10000,'Liste hors limites')
    return value


def shape(value, keys):
    require(type(value) is dict and set(value)==set(keys.split()),'Champs inattendus ou manquants')
    return value


def integer(value):
    require(type(value) is int and 0<value<10**18,'Identifiant entier positif requis')
    return value


def text(value, size=120):
    require(type(value) is str and 0<len(value.strip()) and len(value)<=size,'Reference invalide')
    return value


def day(value):
    require(type(value) is str and re.fullmatch(r'\d{4}-\d{2}-\d{2}',value) is not None,'Date ISO requise')
    return date.fromisoformat(value)


def number(value, scale, digits=18, positive=False):
    require(type(value) in (str,int,Decimal),'Decimal exact requis, flottant interdit')
    s=str(value)
    require(len(s)<=40 and re.fullmatch(r'[0-9]+(?:\.[0-9]+)?',s) is not None,'Decimal positif ou nul requis')
    q=Decimal(s)
    require(q<Decimal(10)**(digits-scale) and q==q.quantize(Decimal(1).scaleb(-scale))
            and (not positive or q>0),'Precision, signe ou montant hors limites')
    return q


def money(value):
    return value.quantize(CENT,rounding=ROUND_HALF_UP)


def fmt(value):
    return format(money(value),'f')


def validated(record):
    require(record['state']=='validated','Document non valide')
    integer(record['document_id'])


def calculate(*, revisions, certificates, advances, cutoff, currency='MAD'):
    """Return deterministic amounts; no data writes and no implicit deductions."""
    with localcontext() as ctx:
        ctx.prec=60
        return _calculate(revisions,certificates,advances,day(cutoff),currency)


def _calculate(revisions,certificates,advances,cutoff,currency):
    require(currency=='MAD','Premier perimetre MAD uniquement')
    revisions=rows(revisions);certificates=rows(certificates);advances=rows(advances)
    require(bool(revisions),'Marche initial requis')
    revs=[];refs=set()
    for n,r in enumerate(revisions,1):
        shape(r,'revision_no effective_on reference document_id state items')
        validated(r);require(integer(r['revision_no'])==n,'Sequence des avenants invalide')
        dt=day(r['effective_on']);ref=text(r['reference'])
        require(dt<=cutoff and (not revs or dt>revs[-1][0]) and ref not in refs,'Avenant hors ordre, date ou reference')
        refs.add(ref);items={}
        for i in rows(r['items']):
            shape(i,'item_code contracted_quantity unit_price_ht tax_fraction')
            code=text(i['item_code'],80)
            require(code not in items,'Article duplique')
            q=number(i['contracted_quantity'],6);p=number(i['unit_price_ht'],4)
            tax=number(i['tax_fraction'],6,9)
            require(tax<=1,'Taux TVA hors limites')
            items[code]=(q,p,tax)
        require(bool(items),'Bordereau vide')
        revs.append((dt,items))

    paid={};payment_ids=set()
    for a in advances:
        shape(a,'advance_no payment_id paid_on document_id amount_ttc')
        aid=integer(a['advance_no']);pid=integer(a['payment_id']);integer(a['document_id'])
        dt=day(a['paid_on'])
        require(aid not in paid and pid not in payment_ids and revs[0][0]<=dt<=cutoff,'Avance dupliquee ou hors dates')
        payment_ids.add(pid);paid[aid]=(dt,number(a['amount_ttc'],2,positive=True))

    recovered={aid:ZERO for aid in paid};retention=ZERO;qty={};reports=[];refs=set()
    base_cum=certified_cum=tax_cum=net_cum=ZERO
    rev_index=-1;last_date=None

    def activate(through):
        nonlocal rev_index
        while rev_index+1<len(revs) and revs[rev_index+1][0]<=through:
            rev_index+=1
            items=revs[rev_index][1]
            require(all(code in items and used<=items[code][0] for code,used in qty.items()),
                    'Avenant incompatible avec quantites deja validees')

    for n,c in enumerate(certificates,1):
        shape(c,'certificate_no revision_no measured_on period_start period_end reference document_id state lines adjustments')
        validated(c);require(integer(c['certificate_no'])==n,'Historique de decompte incomplet ou non ordonne')
        dt=day(c['measured_on']);start=day(c['period_start']);end=day(c['period_end']);ref=text(c['reference'])
        require(start<=dt<=end and dt<=cutoff and (last_date is None or dt>=last_date) and ref not in refs,
                'Date, periode ou reference du decompte invalide')
        refs.add(ref);last_date=dt;activate(dt)
        require(rev_index>=0 and integer(c['revision_no'])==rev_index+1,'Avenant non applicable a la date du decompte')
        items=revs[rev_index][1];seen=set();lines=[];base=vat=ZERO
        for l in rows(c['lines']):
            shape(l,'item_code period_quantity')
            code=text(l['item_code'],80)
            require(code in items and code not in seen,'Article absent ou duplique')
            seen.add(code);maximum,price,tax=items[code];q=number(l['period_quantity'],6,positive=True)
            used=qty.get(code,ZERO)+q
            require(used<=maximum,'Quantite cumulee superieure au marche')
            qty[code]=used;ht=money(q*price);tv=money(ht*tax);base+=ht;vat+=tv
            lines.append(dict(item_code=code,period_quantity=str(q),cumulative_quantity=str(used),
                              ht=fmt(ht),tax=fmt(tv),ttc=fmt(ht+tv)))
        ph=pt=withheld=released=rec=penalty=other_deduction=other_addition=ZERO
        adjustments=rows(c['adjustments']);require(bool(lines or adjustments),'Decompte vide')
        adj_seen=set()
        for a in adjustments:
            shape(a,'line_no kind advance_no amount_ht amount_tax settlement_ttc reason document_id')
            lid=integer(a['line_no']);integer(a['document_id']);text(a['reason'],500)
            require(lid not in adj_seen,'Ajustement duplique');adj_seen.add(lid)
            kind=a['kind'];require(type(kind) is str and kind in PRICE.keys()|SETTLEMENT.keys(),'Type ajustement invalide')
            if kind in PRICE:
                require(a['advance_no'] is None and a['settlement_ttc'] is None,'Base revision de prix ambigue')
                ph+=PRICE[kind]*number(a['amount_ht'],2,positive=True)
                pt+=PRICE[kind]*number(a['amount_tax'],2)
                continue
            require(a['amount_ht'] is None and a['amount_tax'] is None,'Base deduction ambigue')
            v=number(a['settlement_ttc'],2,positive=True)
            if kind=='advance_recovery':
                aid=integer(a['advance_no'])
                require(aid in paid and paid[aid][0]<=dt,'Avance inexistante ou non encore versee')
                recovered[aid]+=v;require(recovered[aid]<=paid[aid][1],'Recuperation superieure a avance')
                rec+=v
            else:
                require(a['advance_no'] is None,'Reference avance inattendue')
                if kind=='retention_withheld':withheld+=v
                elif kind=='retention_released':released+=v
                elif kind=='penalty':penalty+=v
                elif kind=='other_deduction':other_deduction+=v
                elif kind=='other_addition':other_addition+=v
        retention+=withheld-released;require(retention>=0,'Liberation de retenue superieure au solde')
        ht=base+ph;tax=vat+pt;gross=ht+tax
        net=gross-withheld+released-rec-penalty-other_deduction+other_addition
        require(ht>=0 and tax>=0 and net>=0,'Montant negatif: circuit de correction distinct requis')
        base_cum+=base;certified_cum+=ht;tax_cum+=tax;net_cum+=net
        reports.append(dict(certificate_no=n,revision_no=rev_index+1,measured_on=str(dt),lines=lines,
                            base_ht=fmt(base),price_adjustment_ht=fmt(ph),price_adjustment_tax=fmt(pt),
                            certified_ht=fmt(ht),tax=fmt(tax),gross_ttc=fmt(gross),
                            retention_withheld=fmt(withheld),retention_released=fmt(released),
                            retention_outstanding=fmt(retention),advance_recovery=fmt(rec),
                            penalties=fmt(penalty),other_deduction=fmt(other_deduction),other_addition=fmt(other_addition),
                            net_to_pay=fmt(net),cumulative_base_ht=fmt(base_cum),
                            cumulative_certified_ht=fmt(certified_cum),cumulative_tax=fmt(tax_cum),
                            cumulative_net_to_pay=fmt(net_cum)))
    activate(cutoff)
    def total(items):
        hts=[(money(q*p),tax) for q,p,tax in items.values()]
        return sum((h for h,t in hts),ZERO),sum((money(h*t) for h,t in hts),ZERO)
    initial_ht,initial_tax=total(revs[0][1]);current_ht,current_tax=total(revs[-1][1])
    # At current BOQ prices; not current contract HT minus historical HT if
    # unit prices changed. Keep remaining quantities and the estimate explicit.
    latest=revs[-1][1];remaining=[];remaining_ht=ZERO
    for code,(q,p,tax) in sorted(latest.items()):
        left=q-qty.get(code,ZERO);value=money(left*p);remaining_ht+=value
        remaining.append(dict(item_code=code,remaining_quantity=str(left),estimate_ht=fmt(value)))
    return dict(schema='diavifin.market-certificate.rc073.preview.v1',currency=currency,cutoff=str(cutoff),
                initial_contract_ht=fmt(initial_ht),initial_contract_tax=fmt(initial_tax),
                current_contract_ht=fmt(current_ht),current_contract_tax=fmt(current_tax),
                current_contract_ttc=fmt(current_ht+current_tax),contract_change_ht=fmt(current_ht-initial_ht),
                certificates=reports,cumulative_base_ht=fmt(base_cum),cumulative_certified_ht=fmt(certified_cum),
                cumulative_tax=fmt(tax_cum),cumulative_net_to_pay=fmt(net_cum),
                retention_outstanding=fmt(retention),
                advance_outstanding=fmt(sum((v-recovered[k] for k,(_,v) in paid.items()),ZERO)),
                remaining_items=remaining,remaining_quantity_estimate_ht=fmt(remaining_ht),
                historical_base_ht_over_current_contract_pct=fmt(base_cum/current_ht*100) if current_ht>0 else None,
                source_completeness_verified=False,invoice_reconciliation_verified=False,
                actual_payment_balance_verified=False,production_authorized=False)
