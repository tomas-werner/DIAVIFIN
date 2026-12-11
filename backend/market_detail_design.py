"""Scoped, read-only detailed market design simulation.

The submitted snapshot is a user hypothesis, not a certified database
history. Local numeric references are NOT database document/payment IDs.
Only the existing pure RC07.3 calculator is reused; its recipe-only
authorization rules and PostgreSQL router remain untouched.
"""
from typing import Annotated, Literal
from pydantic import Field, StrictInt, StrictStr
from . import budget_builder as b, market_certificate_rc073 as engine
from . import statement_builder as sb

Id=Annotated[StrictInt,Field(gt=0,le=9007199254740991)]
Date=Annotated[StrictStr,Field(pattern=r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$')]
Exact=Annotated[StrictStr,Field(pattern=r'^[0-9]{1,16}(\.[0-9]{1,6})?$',max_length=23)]
Short=Annotated[StrictStr,Field(min_length=1,max_length=120)]
Code=Annotated[StrictStr,Field(min_length=1,max_length=80)]
Reason=Annotated[StrictStr,Field(min_length=1,max_length=500)]
Kind=Literal['price_increase','price_decrease','retention_withheld','retention_released',
             'advance_recovery','penalty','other_deduction','other_addition']

class Item(b.StrictBody):
    item_code:Code
    contracted_quantity:Exact
    unit_price_ht:Exact
    tax_fraction:Exact

class Revision(b.StrictBody):
    revision_no:Id
    effective_on:Date
    reference:Short
    document_id:Id
    items:list[Item]=Field(min_length=1,max_length=500)

class Line(b.StrictBody):
    item_code:Code
    period_quantity:Exact

class Adjustment(b.StrictBody):
    line_no:Id
    kind:Kind
    advance_no:Id|None
    amount_ht:Exact|None
    amount_tax:Exact|None
    settlement_ttc:Exact|None
    reason:Reason
    document_id:Id

class Certificate(b.StrictBody):
    certificate_no:Id
    revision_no:Id
    measured_on:Date
    period_start:Date
    period_end:Date
    reference:Short
    document_id:Id
    lines:list[Line]=Field(max_length=500)
    adjustments:list[Adjustment]=Field(max_length=100)

class Advance(b.StrictBody):
    advance_no:Id
    payment_id:Id
    paid_on:Date
    document_id:Id
    amount_ttc:Exact

class Snapshot(b.StrictBody):
    reference:Reason
    revisions:list[Revision]=Field(min_length=1,max_length=50)
    certificates:list[Certificate]=Field(max_length=100)
    advances:list[Advance]=Field(max_length=100)

def preview(src,contract_id,snapshot,source_digest):
    if src['digest']!=source_digest:
        b.fail('Sources modifiées : actualiser la situation.',409)
    ct=next((x for x in src['contracts'] if x['id']==contract_id),None)
    if ct is None:b.fail('Marché hors périmètre.',404)
    if ct['recorded_currency']!='MAD':b.fail('Simulation disponible en MAD uniquement.')
    data=snapshot.model_dump()
    count=(len(data['revisions'])+len(data['certificates'])+len(data['advances'])
           +sum(len(x['items']) for x in data['revisions'])
           +sum(len(x['lines'])+len(x['adjustments']) for x in data['certificates']))
    if count>2000:b.fail('Historique trop volumineux.',413)
    if not data['reference'].strip():b.fail('Référence de simulation obligatoire.')
    # The pure calculator requires "validated" inputs; here this is solely
    # a simulation convention, never an assertion of actual validation.
    revs=[dict(x,state='validated') for x in data['revisions']]
    certs=[dict(x,state='validated') for x in data['certificates']]
    try:
        start=engine.day(ct['start_date'])
        cutoff=engine.day(src['cutoff'])
        engine.require(start<=cutoff,'Marché non commencé à l’arrêté')
        engine.require(all(engine.day(x['measured_on'])>=start and
                           engine.day(x['period_end'])<=cutoff for x in certs),
                       'Décompte hors dates du marché ou de l’arrêté')
        report=engine.calculate(revisions=revs,certificates=certs,advances=data['advances'],
                                cutoff=src['cutoff'],currency='MAD')
    except (ValueError,TypeError,ArithmeticError) as exc:
        # No private values or source payload in the error message.
        b.fail('Historique de simulation incohérent : '+str(exc)[:180])
    document=ct.get('documentary_evidence') or {}
    result=dict(engine='diavifin.market-detail.design.v1',source_digest=src['digest'],
                revision=src['revision'],contract_id=contract_id,
                contract_reference=ct['reference'],snapshot_reference=data['reference'],
                snapshot_digest=sb.digest(data),cutoff=src['cutoff'],report=report,
                documentary_comparison={k:document.get(k) for k in (
                    'net_invoiced_ht','invoiced_ttc','credit_ttc','payment_allocated_ttc',
                    'credit_allocated_ttc','open_invoice_ttc')},
                simulation_only=True,document_content_verified=False,
                source_completeness_verified=False,invoice_reconciliation_verified=False,
                approval_authorized=False,posting_authorized=False,production_authorized=False,
                note='Historique détaillé fourni manuellement, non certifié. Identifiants numériques locaux à la simulation, non vérifiés en base. Les quantités restantes valorisées au dernier bordereau ne sont ni le reste à comptabiliser, ni le budget disponible, ni un solde fournisseur. Aucun rapprochement automatique avec les pièces documentaires. Aucune écriture ni validation.')
    result['digest']=sb.digest(result)
    return result
