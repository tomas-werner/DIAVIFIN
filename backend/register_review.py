"""Read-only consistency checks on a verified pilot snapshot.

Only explicit links between pilot IDs are followed. Findings contain coordinates,
never the financial values. No posting, rewriting, certification or cutover.
"""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation, localcontext
from hashlib import sha256
import re
from typing import Literal

from pydantic import Field, StrictInt, StrictStr

from . import collaboration as c, grid_query as g, remote_grid as grid
from . import budget_builder as b, pilot_repository
from .analysis_data_center import REFERENCES

PAGE=100
BALANCE='accounting.balance_line'
JOURNAL='accounting.journal_line'
PAIRS=('opening','movement','closing')
BALANCE_FIELDS=tuple(p+'_'+side for p in PAIRS for side in ('debit','credit'))
EXTRA_LINKS={
    'accounting.statement_line':{'snapshot_id':'accounting.statement_snapshot'},
    'accounting.analysis_basis':{'balance_snapshot_id':'accounting.balance_snapshot',
                                 'statement_snapshot_id':'accounting.statement_snapshot'},
    'risk.control':{'risk_id':'risk.register'},
    'risk.control_test':{'control_id':'risk.control'},
    'risk.mitigation':{'risk_id':'risk.register'},
    'risk.incident':{'risk_id':'risk.register'},
    'risk.score_criterion':{'scorecard_id':'risk.scorecard'},
    'valuation.cash_flow':{'model_id':'valuation.model'},
    'planning.budget_line':{'scenario_id':'planning.scenario'},
}
COMMON={'account_id':'accounting.account','project_id':'core.project',
        'cost_center_id':'core.cost_center','period_id':'core.period'}

class Review(b.StrictBody):
    expected_revision:StrictInt=Field(ge=0)
    offset:StrictInt=Field(default=0,ge=0)
    format:Literal['json','xlsx','csv']='json'
    expected_digest:StrictStr|None=Field(default=None,pattern=r'^[0-9a-f]{64}$')


def blank(value):
    return value is None or (isinstance(value,str) and not value.strip())


def number(raw):
    if isinstance(raw,bool) or not isinstance(raw,(int,str,Decimal)) or len(str(raw))>64:
        return None
    if isinstance(raw,str) and not re.fullmatch(r'[+-]?(?:[0-9]+(?:[.][0-9]*)?|[.][0-9]+)',raw):
        return None
    try:
        value=Decimal(str(raw))
    except InvalidOperation:
        return None
    # Keep products and sums exact, including the supported sub-cent amounts.
    if not value.is_finite() or value.as_tuple().exponent < -18 or value.adjusted()>23:
        return None
    return value


def inspect(state,refs,offset=0,export=False):
    from .pilot_budget_exports import LIMIT
    forms={f['code']:f for f in g.catalog()['forms']}
    if set(forms)!=set(refs):b.fail('Catalogue de contrôle incomplet.',503)
    source=state['rows']
    active={code:{r['id']:r for r in source.get(code,()) if not r.get('deleted')} for code in forms}
    findings=[]
    summary=[]
    total=0
    with localcontext() as ctx:
        ctx.prec=96
        for code,form in forms.items():
            rows=active[code]
            fields={f['key']:f for f in form['fields']}
            required=[k for k,f in fields.items() if f['required']]
            bounds={k:f['settings'] for k,f in fields.items()
                    if f["type"] in ("amount","decimal","number")}
            links={k:target for k,target in COMMON.items() if k in fields}
            for mapping in (g.LINKS,grid.RELATION_TARGETS,REFERENCES,EXTRA_LINKS):
                links.update(mapping.get(code,{}))
            before=total
            affected=set()
            def issue(rid,field,rule):
                nonlocal total
                affected.add(rid)
                total+=1
                if export and total+len(forms)+1>LIMIT:b.fail('Export trop volumineux.',413)
                if export or offset<total<=offset+PAGE:
                    findings.append(dict(form=code,record_id=rid,field=field,rule=rule))
            sums=defaultdict(Counter)
            incomplete=set()
            first={}
            seen=set()
            for rid in sorted(rows):
                row=rows[rid]
                v=row['values']
                for key in required:
                    if blank(v.get(key)):issue(rid,key,'required')
                for key,target in sorted(links.items()):
                    ref=v.get(key)
                    if blank(ref):continue
                    parent=active.get(target,{}).get(ref) if isinstance(ref,str) else None
                    if parent is None:issue(rid,key,'missing_link')
                    elif (row.get('company') and parent.get('company')
                          and parent['company']!=row['company']):
                        issue(rid,key,'company_link')
                for key,settings in bounds.items():
                    if blank(v.get(key)):continue
                    amount=number(v[key])
                    if amount is None:issue(rid,key,'number')
                    elif fields[key]['type']=='number' and amount!=amount.to_integral_value():
                        issue(rid,key,'number')
                    elif (('min' in settings and amount<Decimal(str(settings['min']))) or
                          ('max' in settings and amount>Decimal(str(settings['max'])))):
                        issue(rid,key,'range')
                if code in ('accounting.account','operations.party'):
                    value=v.get('code')
                    if not blank(value) and (not isinstance(value,str) or not re.fullmatch('[0-9]{10}',value)):
                        issue(rid,'code','ten_digits')
                elif code=='valuation.model':
                    keys=('equity_weight','debt_weight')
                    a,z=(number(v.get(k)) for k in keys)
                    if all(x is not None for x in (a,z)) and a+z!=1:
                        issue(rid,'equity_weight','weights')
                    if sum(not blank(v.get(k)) for k in keys)==1:
                        issue(rid,'debt_weight' if blank(v.get('debt_weight')) else 'equity_weight','partial')
                elif code=='tax.vat_detail':
                    for left,rate,right in [('net_base','vat_rate','vat_amount'),
                                             ('vat_amount','deductible_ratio','eligible_vat')]:
                        if right=='eligible_vat' and blank(v.get(right)):continue
                        a,p,z=(number(v.get(k)) for k in (left,rate,right))
                        if right=='eligible_vat' and blank(v.get(rate)):issue(rid,rate,'partial')
                        if None not in (a,p,z) and 0<=p<=1 and abs(a*p-z)>Decimal('0.005'):
                            issue(rid,right,'vat_check')
                elif code in (BALANCE,JOURNAL):
                    is_balance=code==BALANCE
                    keys=BALANCE_FIELDS if is_balance else ('debit','credit')
                    ref=v.get('snapshot_id' if is_balance else 'entry_id')
                    group=ref if isinstance(ref,str) and ref.strip() else None
                    unique=v.get('account_id' if is_balance else 'line_number')
                    if group is not None:
                        first.setdefault(group,rid)
                        if not blank(unique):
                            key=(group,str(unique))
                            if key in seen:issue(rid,'account_id' if is_balance else 'line_number','duplicate')
                            seen.add(key)
                    amounts=[number(v.get(k)) for k in keys]
                    if None in amounts:
                        incomplete.add(group)
                        issue(rid,keys[amounts.index(None)],'partial')
                        continue
                    if is_balance:
                        nets=[a-z for a,z in zip(amounts[::2],amounts[1::2])]
                        if nets[0]+nets[1]!=nets[2]:issue(rid,'closing_debit','rollforward')
                        if group is not None:sums[group].update(dict(zip(PAIRS,nets)))
                    else:
                        a,z=amounts
                        if (a>0)==(z>0):issue(rid,'debit','side')
                        if group is not None:sums[group]['entry_id']+=a-z
            for group,totals in sorted(sums.items()):
                if group in incomplete:continue
                for key,net in totals.items():
                    if net:issue(first[group],key,'imbalance')
            summary.append(dict(form=code,active=len(rows),archived=len(source.get(code,()))-len(rows),
                affected=len(affected),issues=total-before,protected=bool(refs[code]['seed_missing'])))
    return dict(forms=summary,issues=total,findings=findings,offset=offset,
                custom_rows_excluded=sum(len(v) for k,v in source.items() if k not in forms))


def download(data,meta,fmt):
    from . import pilot_budget_exports as ex
    schemas=dict(Review=ex.fields('workspace_id source_digest',integer='revision issues custom_rows_excluded',
                                  boolean='production_authorized'),
        Forms=ex.fields('form',integer='active archived affected issues',boolean='protected'),
        Findings=ex.fields('form record_id field rule'))
    tables=dict(Review=[dict(meta,issues=data['issues'],custom_rows_excluded=data['custom_rows_excluded'])],
                Forms=data['forms'],Findings=data['findings'])
    return ex.download(ex.finish('RegisterReview',schemas,tables,['Forms.form = Findings.form'],
        'Contrôles indicatifs sur les formulaires standard actifs, tous exercices. '
        'Les écarts de groupe sont repérés sur la première ligne. Aucun avis fiscal ou de conformité.'),fmt)


def review(wid,body,request,response,user,refs):
    export=body.format!='json'
    if (export or body.offset) and not body.expected_digest:b.fail('Empreinte de la revue requise.')
    if export and body.offset:b.fail('Export intégral uniquement.')
    with c.engine().begin() as conn:
        space,_=c.lock_workspace(conn,wid,user)
        c.live_session(conn,request,user)
        if body.expected_revision!=space['revision']:b.fail('Révision modifiée.',409)
        pilot_repository.verify_head(conn,space)
        snapshot=space['state']
    digest=sha256(snapshot.encode('utf-8')).hexdigest()
    if body.expected_digest and body.expected_digest!=digest:b.fail('Dossier modifié.',409)
    data=inspect(g.exact_payload(snapshot),refs,body.offset,export)
    meta=dict(workspace_id=wid,revision=body.expected_revision,source_digest=digest,production_authorized=False)
    if export:return download(data,meta,body.format)
    response.headers['Cache-Control']='no-store'
    return dict(data,**meta)
