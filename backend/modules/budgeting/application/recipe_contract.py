"""Opt-in FastAPI adapter for the disposable normalized budget recipe only."""
from dataclasses import dataclass, field
from datetime import date, datetime
from calendar import monthrange
from decimal import Decimal, localcontext, ROUND_HALF_UP
import hashlib
import json
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator, model_validator

DB = 'diavifin_test_rc301_budget_unified'
GROUP = 'diavifin_v5_budget_recipe_operator'
Hash = Annotated[str, Field(strict=True, pattern=r'^[0-9a-f]{64}$')]
Ident = Annotated[int, Field(strict=True, ge=1, lt=10**18)]
Version = Annotated[int, Field(strict=True, ge=1, le=2147483647)]
ACTIONS = {'submit': ('submitted', 'submitted'), 'review': ('submitted', 'reviewed'),
           'approve': ('validated', 'approved'), 'return': ('draft', 'returned')}

class Selection(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    company_id: Ident
    scenario_id: Ident

class Decision(Selection):
    version: Version
    action: Literal['submit', 'review', 'approve', 'return']
    fingerprint: Hash

class Receipt(Selection):
    cycle: Version

# The SQL accepts numeric(20,4); the import contract is MAD cents only.
Code = Annotated[str, Field(strict=True, min_length=1, max_length=512)]
Period = Annotated[str, Field(strict=True, pattern=r'^[0-9]{4}-[0-9]{2}-01$')]
Account = Annotated[str, Field(strict=True, pattern=r'^[67][0-9]{9}$')]
Amount = Annotated[str, Field(strict=True, pattern=r'^-?(0|[1-9][0-9]{0,15})[.][0-9]{2}$')]

class MonthlyComparison(Receipt):
    period: Period
    plan_type: Literal['budget','forecast']

    @field_validator('period')
    @classmethod
    def real_month(cls,value):
        date.fromisoformat(value)
        return value

class RevisionComparison(MonthlyComparison):
    revised_scenario_id: Ident
    revised_cycle: Version

    @model_validator(mode='after')
    def distinct_scenarios(self):
        if self.scenario_id==self.revised_scenario_id:
            raise ValueError('Distinct revisions required')
        return self

class OutlookComparison(RevisionComparison):
    plan_type: Literal['budget'] = 'budget'
    forecast_scenario_id: Ident
    forecast_cycle: Version

    @model_validator(mode='after')
    def independent_forecast(self):
        if self.forecast_scenario_id in (self.scenario_id,self.revised_scenario_id):
            raise ValueError('Independent forecast required')
        return self

class ComparisonExport(MonthlyComparison):
    file_format: Literal['xlsx', 'csv']
    expected_fingerprint: Hash

class DraftLine(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    period: Period
    account_code: Account
    project_code: Code | None
    cost_center_code: Code | None
    plan_type: Literal['budget','forecast']
    amount: Amount
    justification: Annotated[str, Field(strict=True, max_length=8000)] | None

    @field_validator('period')
    @classmethod
    def real_month(cls,value):
        date.fromisoformat(value)
        return value

    @field_validator('amount')
    @classmethod
    def no_negative_zero(cls,value):
        if value=='-0.00': raise ValueError('Use 0.00 for zero')
        return value

    @field_validator('project_code','cost_center_code')
    @classmethod
    def explicit_code(cls,value):
        if value is not None and (not value.strip() or value!=value.strip()):
            raise ValueError('Unambiguous reference code required')
        return value

    def grain(self):
        return (self.period,self.account_code,self.project_code,self.cost_center_code,self.plan_type)

class AppendDraft(Selection):
    version: Version
    rows: Annotated[list[DraftLine], Field(min_length=1,max_length=1200)]

    @field_validator('rows')
    @classmethod
    def no_duplicate_grain(cls,rows):
        if len({r.grain() for r in rows})!=len(rows):
            raise ValueError('Duplicate budget grain')
        return rows

class IdempotentAppend(AppendDraft):
    request_key: Annotated[str, Field(strict=True,min_length=32,max_length=32,pattern=r'^[0-9a-f]{32}$')]

class CreateScenario(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    company_id: Ident
    code: Annotated[str, Field(strict=True,min_length=1,max_length=128,pattern=r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$')]
    label: Annotated[str, Field(strict=True,min_length=1,max_length=2000)]
    scenario_type: Literal['base','optimistic','pessimistic','stress','custom']
    start_date: Annotated[str, Field(strict=True,pattern=r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$')]
    end_date: Annotated[str, Field(strict=True,pattern=r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$')]

    @property
    def scenario_id(self):
        # No client-selected scenario exists before creation.
        return None

    @field_validator('label')
    @classmethod
    def explicit_label(cls,value):
        if not value.strip() or value!=value.strip() or '\x00' in value:
            raise ValueError('Explicit scenario label required')
        return value

    @model_validator(mode='after')
    def complete_months(self):
        start,end=date.fromisoformat(self.start_date),date.fromisoformat(self.end_date)
        if start.day!=1 or end.day!=monthrange(end.year,end.month)[1] or not 0<=(end.year-start.year)*12+end.month-start.month<12:
            raise ValueError('One to twelve complete calendar months required')
        return self

class IdempotentCreateScenario(CreateScenario):
    request_key: Annotated[str, Field(strict=True,min_length=32,max_length=32,pattern=r'^[0-9a-f]{32}$')]

class ReviseScenario(Selection):
    version: Version
    cycle: Version
    fingerprint: Hash
    label: Annotated[str, Field(strict=True,min_length=1,max_length=2000)]
    request_key: Annotated[str, Field(strict=True,min_length=32,max_length=32,pattern=r'^[0-9a-f]{32}$')]

    @field_validator('label')
    @classmethod
    def explicit_label(cls,value):
        if not value.strip() or value!=value.strip() or '\x00' in value:
            raise ValueError('Explicit scenario label required')
        return value

class DraftAdjustmentLine(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    line_id: Annotated[str, Field(strict=True,pattern=r'^[1-9][0-9]{0,17}$')]
    amount: Amount
    reason: Annotated[str, Field(strict=True,min_length=1,max_length=8000)]

    @field_validator('amount')
    @classmethod
    def no_negative_zero(cls,value):
        if value=='-0.00':
            raise ValueError('Use 0.00 for zero')
        return value

    @field_validator('reason')
    @classmethod
    def explicit_reason(cls,value):
        if not value.strip() or value!=value.strip() or '\x00' in value:
            raise ValueError('Explicit adjustment reason required')
        return value

class AdjustDraft(Selection):
    version: Version
    fingerprint: Hash
    rows: Annotated[list[DraftAdjustmentLine], Field(min_length=1,max_length=1200)]
    request_key: Annotated[str, Field(strict=True,min_length=32,max_length=32,pattern=r'^[0-9a-f]{32}$')]

    @field_validator('rows')
    @classmethod
    def unique_lines(cls,rows):
        if len({r.line_id for r in rows})!=len(rows):
            raise ValueError('Duplicate adjustment line')
        return rows

class WorkbookSelection(Selection):
    operation: Literal['append','adjust']
    version: Version
    request_key: Annotated[str, Field(strict=True,min_length=32,max_length=32,pattern=r'^[0-9a-f]{32}$')]
    fingerprint: Hash | None = None

    @model_validator(mode='after')
    def require_snapshot(self):
        if (self.operation=='adjust')!=(self.fingerprint is not None):
            raise ValueError('Adjustment requires snapshot fingerprint')
        return self

class WorkbookAppend(IdempotentAppend):
    _source_raw: bytes | None = PrivateAttr(default=None)

    @property
    def source_raw(self):
        return self._source_raw

    source_sha256: Hash
    source_bytes: Annotated[int, Field(strict=True,ge=1,le=4194304)]

class WorkbookAdjust(AdjustDraft):
    _source_raw: bytes | None = PrivateAttr(default=None)

    @property
    def source_raw(self):
        return self._source_raw

    source_sha256: Hash
    source_bytes: Annotated[int, Field(strict=True,ge=1,le=4194304)]

@dataclass(frozen=True)
class Binding:
    """Trusted server-side binding, never created from request credentials."""
    company_id: int
    scenario_id: int | None
    login: str
    password: str = field(repr=False)
    port: int = 0

class RecipeFailure(Exception):
    def __init__(self, status=503):
        super().__init__('Budget recipe unavailable or request refused')
        self.status = status

def require(ok):
    if not ok:
        raise RecipeFailure()

def is_int(x, high=2147483647):
    return type(x) is int and 1 <= x <= high

def is_hash(x):
    return isinstance(x, str) and re.fullmatch(r'[0-9a-f]{64}', x) is not None

def check_binding(binding, body):
    if not isinstance(binding, Binding) or (binding.company_id, binding.scenario_id) != (body.company_id, body.scenario_id):
        raise RecipeFailure(403)
    require(isinstance(binding.login, str) and re.fullmatch(r'v5_approval_[0-9a-f]{16}', binding.login) is not None)
    require(isinstance(binding.password, str) and re.fullmatch(r'[0-9a-f]{48}', binding.password) is not None)
    require(type(binding.port) is int and 1024 <= binding.port <= 65535)

def check_environment(env):
    require(env.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST') == '1' and env.get('DIAVIFIN_RECIPE_NO_DOTENV') == '1')
    require(not any(env.get(k) and not env[k].startswith('sqlite:') for k in (
        'DATABASE_URL','DIAVIFIN_DATABASE_URL','DIAVIFIN_RESTORE_DATABASE_URL','DIAVIFIN_NORMALIZED_DATABASE_URL')))
    require(not any(env.get(k) for k in ('PGSERVICE','PGSERVICEFILE','PGOPTIONS')))

def check_dossier(dossier, line_count):
    """Strict display contract; never derive missing amounts or round floats."""
    require(isinstance(dossier, dict) and set(dossier) == {
        'code','label','revision','start_date','end_date','currency_code','coverage_certified','lines'})
    require(dossier['currency_code']=='MAD' and dossier['coverage_certified'] is False)
    def txt(v,limit):
        return isinstance(v,str) and 0<len(v.strip()) and len(v)<=limit
    def as_date(v):
        require(isinstance(v,str) and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}',v) is not None)
        try: return date.fromisoformat(v)
        except ValueError: raise RecipeFailure() from None
    require(txt(dossier['code'],512) and txt(dossier['label'],2000) and is_int(dossier['revision']))
    start,end=as_date(dossier['start_date']),as_date(dossier['end_date'])
    require(start.day==1 and end.day==monthrange(end.year,end.month)[1] and 0<=(end.year-start.year)*12+end.month-start.month<12)
    lines=dossier['lines']
    require(isinstance(lines,list) and len(lines)==line_count and is_int(line_count,2000))
    ids=set(); grains=set(); references={}
    for row in lines:
        require(isinstance(row,dict) and set(row)=={'line_id','period','account_code','account_name',
            'project_code','project_name','cost_center_code','cost_center_name','plan_type','amount','justification'})
        ident=row['line_id']; code=row['account_code']; amount=row['amount']; period=as_date(row['period'])
        require(isinstance(ident,str) and re.fullmatch(r'[1-9][0-9]{0,18}',ident) is not None and int(ident)<2**63 and ident not in ids)
        require(start<=period<=end and period.day==1)
        require(isinstance(code,str) and re.fullmatch(r'[67][0-9]{9}',code) is not None and txt(row['account_name'],2000))
        require(row['plan_type'] in ('budget','forecast'))
        require(isinstance(amount,str) and re.fullmatch(r'-?(0|[1-9][0-9]{0,29})\.[0-9]{2}',amount) is not None and amount!='-0.00')
        for prefix in ('project','cost_center'):
            c,n=row[prefix+'_code'],row[prefix+'_name']
            require((c is None and n is None) or (txt(c,512) and txt(n,2000)))
        require(row['justification'] is None or (isinstance(row['justification'],str) and len(row['justification'])<=8000))
        for prefix in ('account','project','cost_center'):
            c,n=row[prefix+'_code'],row[prefix+'_name']
            if c is not None:
                require(references.setdefault((prefix,c),n)==n)
        grain=(period,code,row['project_code'],row['cost_center_code'],row['plan_type'])
        require(grain not in grains)
        ids.add(ident); grains.add(grain)
    return dossier

def check_comparison(body, result):
    """Fail closed on malformed monthly comparison; never certify completeness."""
    require(isinstance(body,MonthlyComparison) and isinstance(result,dict))
    require(set(result)=={'company_id','scenario_id','cycle','approved_fingerprint','ledger_fingerprint',
        'period','plan_type','currency','signed_convention','posted_entries','excluded_opening_closing_entries',
        'actual_completeness_confirmed','source_workflow_certified','production_authorized','rows','counts',
        'comparable_totals','fingerprint'})
    require(result['company_id']==str(body.company_id) and result['scenario_id']==str(body.scenario_id)
        and type(result['cycle']) is int and result['cycle']==body.cycle
        and result['period']==body.period and result['plan_type']==body.plan_type)
    require(result['currency']=='MAD' and result['signed_convention']=='debit_minus_credit')
    require(all(result[k] is False for k in ('actual_completeness_confirmed','source_workflow_certified','production_authorized')))
    require(all(is_hash(result[k]) for k in ('approved_fingerprint','ledger_fingerprint','fingerprint')))
    def count(v,limit):
        return type(v) is int and 0<=v<=limit
    def ident(v):
        return isinstance(v,str) and re.fullmatch(r'[1-9][0-9]{0,18}',v) is not None and int(v)<2**63
    def amount(v):
        if v is None:return None
        require(isinstance(v,str) and re.fullmatch(r'-?(0|[1-9][0-9]{0,31})[.][0-9]{2}',v) is not None and v!='-0.00')
        return Decimal(v)
    def code(v):
        return v is None or (isinstance(v,str) and 0<len(v.strip()) and len(v)<=512)
    require(count(result['posted_entries'],5000) and count(result['excluded_opening_closing_entries'],20000))
    rows=result['rows'];require(isinstance(rows,list) and len(rows)<=22000)
    counts={'comparable':0,'budget_only':0,'actual_only':0}
    grains=set();budget_ids=set();actual_ids=set()
    with localcontext() as ctx:
        ctx.prec=80
        budget_total=actual_total=Decimal(0)
        for row in rows:
            require(isinstance(row,dict) and set(row)=={'account_code','account_name','project_code','cost_center_code',
                'budget_line_id','budget','actual','actual_debit','actual_credit','delta','delta_pct','state',
                'assessment','actual_line_ids'})
            ac=row['account_code'];name=row['account_name'];pr=row['project_code'];cc=row['cost_center_code']
            require(isinstance(ac,str) and re.fullmatch(r'[67][0-9]{9}',ac) is not None
                and isinstance(name,str) and 0<len(name.strip()) and len(name)<=2000 and code(pr) and code(cc))
            grain=(ac,pr,cc);require(grain not in grains);grains.add(grain)
            b,a,db,cr,delta,pct=(amount(row[k]) for k in ('budget','actual','actual_debit','actual_credit','delta','delta_pct'))
            bid=row['budget_line_id'];ids=row['actual_line_ids']
            require(isinstance(ids,list) and len(ids)<=20000 and all(ident(v) for v in ids)
                and len(set(ids))==len(ids) and not actual_ids.intersection(ids))
            actual_ids.update(ids);require(len(actual_ids)<=20000)
            if b is None:require(bid is None)
            else:
                require(ident(bid) and bid not in budget_ids);budget_ids.add(bid)
            if a is None:require(db is None and cr is None and not ids)
            else:require(db is not None and cr is not None and db>=0 and cr>=0 and db+cr>0 and db-cr==a and bool(ids))
            require(b is not None or a is not None)
            if b is not None and a is not None:
                state='comparable';require(delta==a-b)
                require(row['assessment']==('favorable' if delta<0 else 'unfavorable' if delta>0 else 'on_budget'))
                # Preserve the SQL result only if its percentage agrees with the
                # signed delta / absolute budget, rounded half away from zero.
                # Reject discrepancies rather than replacing source values.
                if b == 0:
                    require(pct is None)
                else:
                    expected_pct = (delta / abs(b) * 100).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                    require(pct == expected_pct)
                budget_total+=b;actual_total+=a
            else:
                state='budget_only' if b is not None else 'actual_only'
                require(delta is None and pct is None and row['assessment'] is None)
            require(row['state']==state);counts[state]+=1
        # Actual line identifiers come only from posted, non-closing entries.
        # A report with no posted entries cannot have observed actuals. The
        # reverse need not hold: posted balance-sheet entries can have no 6/7 lines.
        require(not actual_ids or result['posted_entries'] > 0)
        reported=result['counts'];require(isinstance(reported,dict) and set(reported)==set(counts)
            and all(type(reported[k]) is int and reported[k]==v for k,v in counts.items()))
        totals=result['comparable_totals'];require(isinstance(totals,dict) and set(totals)=={'budget','actual','delta'})
        expected=(budget_total,actual_total,actual_total-budget_total) if counts['comparable'] else (None,None,None)
        require(tuple(amount(totals[k]) for k in ('budget','actual','delta'))==expected)
    return result


def check_revision_comparison(body,result):
    require(isinstance(body,RevisionComparison) and isinstance(result,dict)
        and set(result)=={'source_revision','revision','original','revised','production_authorized','fingerprint'})
    require(is_int(result['source_revision']) and is_int(result['revision'])
        and result['revision']==result['source_revision']+1
        and result['production_authorized'] is False and is_hash(result['fingerprint']))
    original=check_comparison(MonthlyComparison(company_id=body.company_id,scenario_id=body.scenario_id,
        cycle=body.cycle,period=body.period,plan_type=body.plan_type),result['original'])
    revised=check_comparison(MonthlyComparison(company_id=body.company_id,scenario_id=body.revised_scenario_id,
        cycle=body.revised_cycle,period=body.period,plan_type=body.plan_type),result['revised'])
    require(original['ledger_fingerprint']==revised['ledger_fingerprint']
        and original['approved_fingerprint']!=revised['approved_fingerprint']
        and original['posted_entries']==revised['posted_entries']
        and original['excluded_opening_closing_entries']==revised['excluded_opening_closing_entries'])
    def actuals(report):
        return {(r['account_code'],r['project_code'],r['cost_center_code']):
                (r['actual'],r['actual_debit'],r['actual_credit'],tuple(r['actual_line_ids']))
                for r in report['rows'] if r['actual'] is not None}
    require(actuals(original)==actuals(revised))
    return result


def check_outlook(body,result):
    require(isinstance(body,OutlookComparison) and isinstance(result,dict)
        and set(result)=={'revisions','forecast','production_authorized','fingerprint'})
    require(result['production_authorized'] is False and is_hash(result['fingerprint']))
    revisions=check_revision_comparison(body,result['revisions'])
    forecast=check_comparison(MonthlyComparison(company_id=body.company_id,scenario_id=body.forecast_scenario_id,
        cycle=body.forecast_cycle,period=body.period,plan_type='forecast'),result['forecast'])
    original=revisions['original']
    require(forecast['ledger_fingerprint']==original['ledger_fingerprint']
        and forecast['approved_fingerprint'] not in (original['approved_fingerprint'],revisions['revised']['approved_fingerprint'])
        and forecast['posted_entries']==original['posted_entries']
        and forecast['excluded_opening_closing_entries']==original['excluded_opening_closing_entries']
        and any(r['budget'] is not None for r in forecast['rows']))
    def actuals(report):
        return {(r['account_code'],r['project_code'],r['cost_center_code']):
                (r['actual'],r['actual_debit'],r['actual_credit'],tuple(r['actual_line_ids']))
                for r in report['rows'] if r['actual'] is not None}
    require(actuals(original)==actuals(forecast))
    return result


# Presentation projection of three already validated reports, not new SQL writes.
# All differences use debit-minus-credit; a positive delta raises net expense.
OUTLOOK_SERIES=('budget_initial','budget_revised','actual','forecast')
OUTLOOK_PAIRS={
    'revision':('budget_revised','budget_initial'),
    'actual_initial':('actual','budget_initial'),
    'actual_revised':('actual','budget_revised'),
    'forecast_initial':('forecast','budget_initial'),
    'forecast_revised':('forecast','budget_revised'),
    'forecast_actual':('forecast','actual'),
}


def outlook_summary(body,result):
    """Align full union of grains, preserve nulls and calculate exact deltas.

    Pair totals include only grains with both observations. Coverage of
    different pairs need not match; the actual ledger is counted only once.
    """
    check_outlook(body,result)
    reports=(result['revisions']['original'],result['revisions']['revised'],result['forecast'])
    aligned={}
    def money(value):
        if value is None:return None
        rounded=value.quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
        return format(abs(rounded) if not rounded else rounded,'f')
    def difference(left,right):
        if left is None or right is None:return {'amount':None,'pct':None}
        delta=left-right
        return {'amount':money(delta),'pct':money(delta/abs(right)*100) if right else None}
    with localcontext() as ctx:
        ctx.prec=100
        for series,report in zip(('budget_initial','budget_revised','forecast'),reports):
            for source in report['rows']:
                key=tuple(source[k] for k in ('account_code','project_code','cost_center_code'))
                row=aligned.setdefault(key,{k:None for k in OUTLOOK_SERIES})
                row[series]=Decimal(source['budget']) if source['budget'] is not None else None
                if source['actual'] is not None:
                    row['actual']=Decimal(source['actual'])
        rows=[]
        observed={k:0 for k in OUTLOOK_SERIES}
        sums={k:Decimal(0) for k in OUTLOOK_SERIES}
        paired={k:[0,Decimal(0),Decimal(0)] for k in OUTLOOK_PAIRS}
        common_count=0
        common={k:Decimal(0) for k in OUTLOOK_SERIES}
        # Null axis values sort before text; do not merge null and empty.
        for key,values in sorted(aligned.items(),key=lambda item:tuple((v is not None,v or '') for v in item[0])):
            for name,value in values.items():
                if value is not None:
                    observed[name]+=1;sums[name]+=value
            if all(v is not None for v in values.values()):
                common_count+=1
                for name,value in values.items():common[name]+=value
            deltas={}
            for name,(target,base) in OUTLOOK_PAIRS.items():
                left,right=values[target],values[base]
                deltas[name]=difference(left,right)
                if left is not None and right is not None:
                    entry=paired[name];entry[0]+=1;entry[1]+=left;entry[2]+=right
            rows.append({'account_code':key[0],'project_code':key[1],'cost_center_code':key[2],
                         **{name:money(value) for name,value in values.items()},'deltas':deltas})
        pair_totals={}
        for name,(n,left,right) in paired.items():
            a,b=(left,right) if n else (None,None)
            pair_totals[name]={'matched_grains':n,'target':money(a),'base':money(b),**difference(a,b)}
        original=reports[0]
        payload={'company_id':original['company_id'],'period':body.period,'currency':'MAD',
                 'signed_convention':'debit_minus_credit','percent_denominator':'absolute_base',
                 'source_revision':result['revisions']['source_revision'],'revision':result['revisions']['revision'],
                 'scenario_ids':[r['scenario_id'] for r in reports],
                 'cycles':[r['cycle'] for r in reports],
                 'approved_fingerprints':[r['approved_fingerprint'] for r in reports],
                 'source_fingerprint':result['fingerprint'],'ledger_fingerprint':original['ledger_fingerprint'],
                 'actual_completeness_confirmed':False,'production_authorized':False,
                 'grain_count':len(rows),'rows':rows,
                 'observed_totals':{name:{'grains':observed[name],'amount':money(sums[name]) if observed[name] else None}
                                    for name in OUTLOOK_SERIES},
                 'pair_totals':pair_totals,
                 'common_totals':{'matched_grains':common_count,
                                  **{name:money(common[name]) if common_count else None for name in OUTLOOK_SERIES}}}
    payload['fingerprint']=hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False,
                                                    separators=(',',':')).encode('utf-8')).hexdigest()
    return payload


def check_result(kind, body, result, *, base_only=False):
    if kind in ('workbook_append','workbook_adjust'):
        append=kind=='workbook_append'
        require(isinstance(body,WorkbookAppend if append else WorkbookAdjust) and isinstance(result,dict))
        evidence=result.get('workbook')
        require(isinstance(evidence,dict) and set(evidence)=={'sha256','bytes','operation','format','storage_verified'}
                and evidence['sha256']==body.source_sha256 and type(evidence['bytes']) is int
                and evidence['bytes']==body.source_bytes and evidence['operation']==('append' if append else 'adjust')
                and evidence['format']=='xlsx' and evidence['storage_verified'] is False)
        if not base_only and body.source_raw is not None:
            archive=result.get('archive')
            require(isinstance(archive,dict) and set(archive)=={'scope','encryption','readback_verified','sha256','bytes','cloud_verified'}
                    and archive['scope']=='normalized_recipe_sql' and archive['encryption']=='AES-256-GCM'
                    and archive['readback_verified'] is True and type(archive['cloud_verified']) is bool
                    and archive['sha256']==body.source_sha256 and type(archive['bytes']) is int
                    and archive['bytes']==body.source_bytes)
        else:
            require('archive' not in result)
        check_result('append_idempotent' if append else 'adjust',body,{k:v for k,v in result.items() if k not in ('workbook','archive')})
        return result
    if kind=='outlook':
        return check_outlook(body,result)
    if kind=='revision_comparison':
        return check_revision_comparison(body,result)
    if kind=='adjust':
        require(isinstance(body,AdjustDraft) and isinstance(result,dict) and set(result)=={
            'version','updated_count','line_count','fingerprint','status','production_authorized','replayed'})
        require(is_int(result['version']) and result['version']>body.version
            and is_int(result['updated_count'],1200) and result['updated_count']==len(body.rows)
            and is_int(result['line_count'],2000) and result['line_count']>=result['updated_count']
            and is_hash(result['fingerprint']) and result['fingerprint']!=body.fingerprint
            and result['status']=='draft' and result['production_authorized'] is False
            and type(result['replayed']) is bool)
        return result
    if kind=='revise':
        require(isinstance(body,ReviseScenario) and isinstance(result,dict) and set(result)=={
            'company_id','source_scenario_id','scenario_id','source_revision','revision','source_cycle',
            'source_fingerprint','label','version','line_count','fingerprint','status','production_authorized','replayed'})
        require(result['company_id']==str(body.company_id) and result['source_scenario_id']==str(body.scenario_id)
            and isinstance(result['scenario_id'],str) and re.fullmatch(r'[1-9][0-9]{0,17}',result['scenario_id']) is not None
            and result['scenario_id']!=result['source_scenario_id'])
        require(is_int(result['source_revision']) and is_int(result['revision']) and result['revision']==result['source_revision']+1
            and is_int(result['source_cycle']) and result['source_cycle']==body.cycle and result['source_fingerprint']==body.fingerprint
            and result['label']==body.label and is_int(result['version']) and is_int(result['line_count'],2000)
            and is_hash(result['fingerprint']) and result['fingerprint']!=body.fingerprint
            and result['status']=='draft' and result['production_authorized'] is False and type(result['replayed']) is bool)
        return result
    if kind=='create_idempotent':
        require(isinstance(body,IdempotentCreateScenario) and isinstance(result,dict) and type(result.get('replayed')) is bool)
        check_result('create',body,{k:v for k,v in result.items() if k!='replayed'})
        return result
    if kind=='create':
        require(isinstance(body,CreateScenario) and isinstance(result,dict) and set(result)=={
            'company_id','scenario_id','code','label','scenario_type','start_date','end_date',
            'version','revision','status','line_count','production_authorized'})
        require(result['company_id']==str(body.company_id) and isinstance(result['scenario_id'],str)
            and re.fullmatch(r'[1-9][0-9]{0,17}',result['scenario_id']) is not None)
        require(all(result[k]==getattr(body,k) for k in ('code','label','scenario_type','start_date','end_date')))
        require(is_int(result['version']) and type(result['revision']) is int and result['revision']==1
            and type(result['line_count']) is int and result['line_count']==0 and result['status']=='draft'
            and result['production_authorized'] is False)
        return result
    if kind=='append_idempotent':
        require(isinstance(body,IdempotentAppend) and isinstance(result,dict) and type(result.get('replayed')) is bool)
        check_result('append',body,{k:v for k,v in result.items() if k!='replayed'})
        return result
    require(isinstance(result, dict) and result.get('production_authorized') is False)
    if kind == 'preview':
        require(set(result) == {'version','status','line_count','fingerprint','cycle','cycle_state','submitted_fingerprint','dossier','production_authorized'})
        check_dossier(result['dossier'],result['line_count'])
        require(is_int(result['version']) and is_int(result['line_count'], 2000) and is_hash(result['fingerprint']))
        status, state, cycle, old = (result[k] for k in ('status','cycle_state','cycle','submitted_fingerprint'))
        if cycle is None:
            require(status == 'draft' and state is None and old is None)
        else:
            require(is_int(cycle) and is_hash(old) and (status,state) in set(ACTIONS.values()))
    elif kind == 'transition':
        require(set(result) == {'version','status','cycle','cycle_state','submitted_fingerprint','production_authorized'})
        require(is_int(result['version']) and result['version'] >= body.version and is_int(result['cycle']))
        require((result['status'],result['cycle_state']) == ACTIONS[body.action])
        require(result['submitted_fingerprint'] == body.fingerprint)
        if body.action != 'review':
            require(result['version'] > body.version)
    elif kind == 'append':
        require(isinstance(body,AppendDraft))
        require(set(result)=={'inserted_count','line_count','version','fingerprint','status','production_authorized'})
        require(is_int(result['inserted_count'],1200) and result['inserted_count']==len(body.rows))
        require(is_int(result['line_count'],2000) and result['line_count']>=result['inserted_count'])
        require(is_int(result['version']) and result['version']>body.version)
        require(result['status']=='draft' and is_hash(result['fingerprint']))
    elif kind == 'comparison':
        check_comparison(body,result)
    elif kind == 'receipt':
        require(set(result) == {'cycle','state','fingerprint','line_count','events','dossier','production_authorized'})
        check_dossier(result['dossier'],result['line_count'])
        require(type(result['cycle']) is int and result['cycle'] == body.cycle and is_hash(result['fingerprint']) and is_int(result['line_count'],2000))
        state, events = result['state'],result['events']
        require(isinstance(events,list) and 1 <= len(events) <= 3)
        previous = None; actors = []; actions = []
        for event in events:
            require(isinstance(event,dict) and set(event) == {'action','actor_id','event_at'})
            a = event['actor_id']; ts = event['event_at']
            require(isinstance(a,str) and re.fullmatch(r'[1-9][0-9]{0,18}',a) is not None and int(a) < 2**63)
            require(isinstance(ts,str) and len(ts) <= 64)
            try:
                current = datetime.fromisoformat(ts.replace('Z','+00:00'))
            except ValueError:
                raise RecipeFailure() from None
            require(current.tzinfo is not None and (previous is None or previous <= current))
            previous=current; actors.append(a); actions.append(event['action'])
        allowed={'submitted': [['submit']], 'reviewed': [['submit','review']],
                 'approved': [['submit','review','approve']], 'returned': [['submit','return'],['submit','review','return']]}
        require(isinstance(state,str) and actions in allowed.get(state, []))
        require(all(a!=actors[0] for a in actors[1:]))
        if state=='approved':
            require(len(set(actors))==3)
    else:
        raise RecipeFailure()
    return result

