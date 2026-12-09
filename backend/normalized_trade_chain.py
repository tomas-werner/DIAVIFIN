"""RC05.2: guarded commercial/accounting chain and external evidence cross-check.
Only the in-memory recipe is permitted. Imported reports are not authenticated
SQL receipts; no matching, bank reconciliation or journal writes are performed.
Commercial exposure is current, not a historical balance at the review date.
"""
from decimal import Decimal
import json
from . import normalized_commercial_proposals as p
from . import normalized_commercial_drafts as d
from . import normalized_commercial_allocations as a
from . import normalized_auxiliary_reconciliation as aux
from . import normalized_advance_continuity as continuity
from . import normalized_matching as matching
from . import normalized_bank_reconciliation as bank


def require(ok, message):
    if not ok:
        p.fail(message)


def _lines(c, co, where, **params):
    # Fixed predicates only; all data values bound. Include status conflicts.
    return aux._rows(c, '''SELECT l.id AS line_id,l.entry_id,l.line_number,l.account_id,
        ac.code AS account_code,l.auxiliary_code,l.label,l.debit,l.credit,l.value_date,
        l.payment_reference,l.cheque_number,l.row_version,l.validation_status AS line_status,
        l.deleted_at AS line_deleted,e.id AS header_id,e.entry_number,e.accounting_date,
        e.period_id,e.validation_status AS entry_status,e.posting_state,e.deleted_at AS entry_deleted,
        e.row_version AS entry_version,ac.active AS account_active,ac.validation_status AS account_status,
        ac.deleted_at AS account_deleted FROM accounting.journal_line l
        LEFT JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id)
        LEFT JOIN accounting.account ac ON (ac.company_id,ac.id)=(l.company_id,l.account_id)
        WHERE l.company_id=:co AND '''+where+' ORDER BY l.id',dict(co=co,**params))


def _posted(line):
    require(line['header_id']==line['entry_id'] and line['posting_state']=='posted'
            and line['entry_status']==line['line_status']=='validated'
            and line['entry_deleted'] is None and line['line_deleted'] is None
            and line['account_code'] is not None and line['account_active']==1
            and line['account_status']=='validated' and line['account_deleted'] is None,
            'Ligne comptable non validee ou referentiel divergent')
    debit,credit=p.money(line['debit']),p.money(line['credit'])
    require((debit>0)!=(credit>0),'Ligne comptable non unilaterale')
    return debit-credit


def prepare(c, company, login, party_id, direction):
    """Read real fixture sources, allocations, approved entries and cash links.
    An unresolved auxiliary discrepancy never promotes a source to verified.
    """
    d._guard(c);co,pid=map(p.ident,(company,party_id))
    balance=a.party_balance(c,co,login,pid,direction)
    recon=continuity.reconcile(c,co,login,pid,direction)
    inv,credits,pays,allocs,excluded,party=a._scope(c,co,pid,direction)
    require(balance['commercial_net']==recon['commercial_net'],'Solde commercial divergent')
    sources=[];entries=[];cash=[];seen=set()
    groups={'invoice':{**inv,**credits},'payment':pays}
    for source in recon['sources']:
        kind,sid=source['source_kind'],source['source_id'];row=groups[kind][sid]
        item={**source,'source_sha256':row['evidence']}
        sources.append(item)
        if source['state']!='verified':continue
        eid=p.ident(source['entry_id']);require(eid not in seen,'Ecriture source dupliquee');seen.add(eid)
        lines=_lines(c,co,'l.entry_id=:eid',eid=eid)
        require(bool(lines) and sum((_posted(l) for l in lines),p.ZERO)==0,'Ecriture source desequilibree')
        entries.append(dict(entry_id=eid,source_kind=kind,source_id=sid,lines=lines))
        if kind=='payment':
            pay=row['row'];is_cash=pay['method']=='cash';key='cash_account_id' if is_cash else 'bank_account_id'
            tr=a._valid(a._one(c,'treasury.cash_account' if is_cash else 'treasury.bank_account',co,pay[key]))
            treasury=[l for l in lines if l['account_id']==tr['account_id']]
            sign=1 if direction=='sale' else -1
            require(len(treasury)==1 and _posted(treasury[0])==sign*row['total'], 'Contrepartie de tresorerie divergente')
            line=treasury[0]
            cash.append(dict(payment_id=sid,entry_id=eid,line_id=line['line_id'],account_id=tr['account_id'],
                             account_code=line['account_code'],kind='cash' if is_cash else 'bank',
                             treasury_id=pay[key],signed_amount=str(_posted(line)),date=line['accounting_date'],
                             payment_reference=pay['payment_reference'],cheque_number=pay['cheque_number'],
                             bank_transaction_id=pay['bank_transaction_id'],treasury_sha256=p.digest(tr)))
    for item in recon.get('verified_reclassifications',[]):
        eid=p.ident(item['entry_id']);require(eid not in seen,'Reclassement duplique');seen.add(eid)
        lines=_lines(c,co,'l.entry_id=:eid',eid=eid)
        require({l['line_id'] for l in lines}==set(item['line_ids']) and sum((_posted(l) for l in lines),p.ZERO)==0,'Reclassement divergent')
        entries.append(dict(entry_id=eid,source_kind='advance_reclassification',source_id=item['allocation_id'],lines=lines))
    # Include all normal auxiliary lines, even when an unlinked line blocks review.
    normal=_lines(c,co,'l.account_id=:account AND l.auxiliary_code=:aux',account=party['account_id'],aux=party['code'])
    result=dict(schema='diavifin.v5.rc052.trade-source.v1',company_id=co,party_id=pid,direction=direction,
                currency='MAD',scope='current open-period commercial recipe; not historical approval status',
                party_sha256=p.digest(party),normal_account_id=party['account_id'],auxiliary_code=party['code'],
                commercial=balance,reconciliation=recon,sources=sources,verified_entries=entries,
                treasury_lines=cash,normal_auxiliary_lines=normal,
                allocations=[dict(kind=k,allocation_id=i,source=row) for (k,i),row in sorted(allocs.items())],
                excluded=excluded,production_authorized=False,postgresql_runtime_verified=False)
    result['sha256']=p.digest(result);return result


def _interval(c,co,year,as_of):
    fy=a._one(c,'core.fiscal_year',co,p.ident(year));start=p.day(fy['start_date']);end=p.day(fy['end_date']);cut=p.day(as_of)
    require(start<=cut<=end,'Date de revue hors exercice');return start.isoformat(),cut.isoformat()


def _review_scope(c,src,year,as_of):
    require(src['reconciliation']['state']=='matched_in_recipe','Rapprochement auxiliaire a revoir avant preuves externes')
    start,cut=_interval(c,src['company_id'],year,as_of)
    # Do not compare a current commercial exposure against a historical excerpt.
    require(all(start<=l['accounting_date']<=cut for e in src['verified_entries'] for l in e['lines'])
            and all(start<=x['source']['allocated_on']<=cut for x in src['allocations']),
            'Les sources commerciales courantes depassent la periode de revue')
    return start,cut


def _aging_review(c,src,year,as_of,readback):
    co=src['company_id'];start,cut=_review_scope(c,src,year,as_of)
    arg=matching.parse(json.dumps(dict(action='aging',company_id=co,fiscal_year_id=year,as_of=cut)))
    r=matching.check_aging(arg,readback)
    require(r['fiscal_year_start']==start,'Debut exercice divergent')
    pid=src['party_id'];aid=src['normal_account_id'];code=src['auxiliary_code'];party_type='customer' if src['direction']=='sale' else 'supplier'
    expected={l['line_id']:l for l in src['normal_auxiliary_lines'] if l['posting_state']=='posted' and l['entry_status']=='validated' and l['line_status']=='validated' and l['entry_deleted'] is None and l['line_deleted'] is None and start<=l['accounting_date']<=cut}
    actual={l['line_id']:l for l in r['lines'] if l['account_id']==aid and l['auxiliary_code']==code}
    require(set(expected)==set(actual),'Couverture du lettrage auxiliaire divergente')
    for lid,l in expected.items():
        _posted(l);x=actual[lid]
        require(x['party_id']==pid and x['party_type']==party_type and x['entry_id']==l['entry_id'] and x['account_code']==l['account_code'] and x['accounting_date']==l['accounting_date'] and p.money(x['debit'])==p.money(l['debit']) and p.money(x['credit'])==p.money(l['credit']), 'Ligne de lettrage divergente')
    debit=sum((p.money(x['residual']) for x in actual.values() if p.money(x['debit'])>0),p.ZERO)
    credit=sum((p.money(x['residual']) for x in actual.values() if p.money(x['credit'])>0),p.ZERO)
    net=(debit-credit)*(1 if src['direction']=='sale' else -1) or p.ZERO
    require(net==Decimal(src['reconciliation']['ledger_normal']),'Net auxiliaire de lettrage divergent')
    return dict(state='readback_coherent_not_authenticated',source_sha256=p.digest(r),fiscal_year_id=year,as_of=cut,
                account_id=aid,line_count=len(actual),residual_debit=str(debit),residual_credit=str(credit),
                signed_normal_balance=str(net),coverage_complete_for_selected_lines=all(x['eligibility']=='eligible' and x['bucket']!='unknown_due' for x in actual.values()),
                lines=list(actual.values()),matching_certified=False,due_dates_certified=False)


def _bank_review(c,src,year,as_of,bank_id,readback):
    co=src['company_id'];start,cut=_review_scope(c,src,year,as_of)
    bank_id=p.ident(bank_id)
    tr=a._valid(a._one(c,'treasury.bank_account',co,bank_id));aid=tr['account_id']
    require(tr['currency_code']=='MAD' and p.flag(tr['active']),'Compte bancaire non eligible')
    scoped=[x for x in src['treasury_lines'] if x['kind']=='bank' and x['treasury_id']==bank_id]
    require(bool(scoped),'Aucun reglement bancaire verifie du tiers sur ce compte')
    arg=bank.parse(json.dumps(dict(action='report',company_id=co,bank_account_id=bank_id,fiscal_year_id=year,as_of=cut)))
    r=bank.check_report(arg,readback)
    require(r['fiscal_year_start']==start and r['account_id']==aid,'Compte ou exercice bancaire divergent')
    # The local fixture has no opening/carry proof. Refuse these cases rather than silently ignore them.
    require('book_opening' not in r and r['bank_opening']=='0.00','Reprise bancaire non verifiable dans ce lot')
    rows=_lines(c,co,"l.account_id=:aid AND (e.posting_state='posted' OR e.validation_status='validated' OR l.validation_status='validated')",aid=aid)
    expected={}
    for l in rows:
        signed=_posted(l)
        pe=a._one(c,'core.period',co,l['period_id'])
        # This fixture's period reference contains no opening evidence.
        period_type=c.exec_driver_sql('SELECT period_type FROM core.period WHERE company_id=? AND id=?',(co,l['period_id'])).scalar_one()
        require(pe['fiscal_year_id']==year and period_type=='month','Periode bancaire hors exercice ou non mensuelle')
        require(l['accounting_date']>=start,'Historique bancaire anterieur non couvert')
        if l['accounting_date']<=cut:expected[l['line_id']]=(l,signed)
    actual={l['id']:l for l in r['book_lines']}
    require(set(expected)==set(actual),'Couverture du grand livre bancaire divergente')
    for lid,(l,signed) in expected.items():
        x=actual[lid];require(x['entry_id']==l['entry_id'] and x['entry_number']==l['entry_number'] and x['date']==l['accounting_date'] and Decimal(x['signed_amount'])==signed and x['label']==l['label'],'Ligne bancaire comptable divergente')
    bank_rows={x['id']:x for x in r['bank_lines']};links=[]
    for pay in scoped:
        line=actual.get(pay['line_id']);require(line is not None,'Reglement absent du grand livre bancaire')
        related=[x for x in r['allocations'] if x['journal_line_id']==pay['line_id']]
        for x in related:
            b=bank_rows[x['bank_transaction_id']]
            if pay['cheque_number'] is not None and b['cheque_number'] is not None:
                require(b['cheque_number']==pay['cheque_number'],'Numero de cheque divergent')
        if pay['bank_transaction_id'] is not None:
            require(pay['bank_transaction_id'] in bank_rows and all(x['bank_transaction_id']==pay['bank_transaction_id'] for x in related),'Lien transaction bancaire divergent')
        links.append(dict(payment_id=pay['payment_id'],journal_line_id=pay['line_id'],allocated=line['allocated'],residual=line['residual'],bank_transaction_ids=[x['bank_transaction_id'] for x in related],
                          state='readback_fully_allocated' if line['residual']=='0.00' else 'readback_partial_or_unmatched'))
    return dict(state='readback_coherent_not_authenticated',source_sha256=p.digest(r),fiscal_year_id=year,as_of=cut,bank_account_id=bank_id,account_id=aid,
                account_book_closing=r['book_closing'],account_bank_closing=r['bank_closing'],account_difference=r['difference'],
                account_book_unmatched_net=r['book_unmatched_net'],account_bank_unmatched_net=r['bank_unmatched_net'],
                account_scope='entire bank account, not party-only balance',payments=links,bank_evidence_certified=False,statement_authenticity_verified=False)


def report(c, company, login, party_id, direction, *, expected_source_sha256,
           fiscal_year_id=None,as_of=None,aging_readback=None,bank_account_id=None,bank_readback=None):
    src=prepare(c,company,login,party_id,direction)
    require(expected_source_sha256==src['sha256'],'Sources communes modifiees: revoir le dossier')
    has_evidence=aging_readback is not None or bank_readback is not None
    require(has_evidence==(fiscal_year_id is not None and as_of is not None) and (fiscal_year_id is None)==(as_of is None),'Date et exercice de revue explicites requis')
    require((bank_readback is None)==(bank_account_id is None),'Compte bancaire et preuve indissociables')
    aging=_aging_review(c,src,fiscal_year_id,as_of,aging_readback) if aging_readback is not None else None
    banking=_bank_review(c,src,fiscal_year_id,as_of,bank_account_id,bank_readback) if bank_readback is not None else None
    require(prepare(c,company,login,party_id,direction)['sha256']==src['sha256'],'Sources changees pendant la revue')
    result=dict(schema='diavifin.v5.rc052.trade-chain.v1',source_sha256=src['sha256'],source=src,
                status=src['reconciliation']['state'],aging_review=aging,bank_review=banking,
                aging_status='readback_coherent_not_authenticated' if aging else 'not_provided',
                banking_status='readback_coherent_not_authenticated' if banking else 'not_provided',
                commercial_and_bank_amounts_non_additive=True,posting_authorized=False,matching_certified=False,
                bank_evidence_certified=False,postgresql_runtime_verified=False,production_authorized=False)
    result['sha256']=p.digest(result);return result
