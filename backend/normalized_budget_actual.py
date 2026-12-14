"""RC02.9 read-only monthly normalized budget/actual comparison (local recipe).
CGNC classes 6/7, exact account/project/cost centre grain, MAD only. No
implicit allocation, cost-price calculation, source certification or writes.
"""
from calendar import monthrange
from collections import defaultdict, Counter
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from sqlalchemy import text
from . import normalized_auxiliary_reconciliation as r, normalized_commercial_proposals as p, normalized_commercial_drafts as d, normalized_commercial_workflow as w, normalized_commercial_allocations as a


def _one(c,table,co,rid):
    row=c.execute(text(f'SELECT * FROM {table} WHERE company_id=:co AND id=:rid'),dict(co=co,rid=p.ident(rid))).mappings().one_or_none()
    if row is None:p.fail('Reference hors societe ou absente: '+table)
    return dict(row)


def _signed(v):
    if type(v) not in (str,int,Decimal):p.fail('Budget decimal exact requis')
    try:q=Decimal(v)
    except (InvalidOperation,ValueError):p.fail('Budget decimal invalide')
    if not q.is_finite() or abs(q)>=10**16 or q!=q.quantize(p.CENT):p.fail('Budget hors limites ou centimes inexacts')
    return q.quantize(p.CENT) if q else p.ZERO


def _fmt(v):return str(v.quantize(p.CENT)) if v is not None else None


def compare(c,company,login,scenario_id,period_id,plan_type='budget'):
    d._guard(c);co=p.ident(company);sid=p.ident(scenario_id);pid=p.ident(period_id)
    try:d._actor(c,co,login)
    except ValueError:w._reviewer(c,co,login)
    if plan_type not in ('budget','forecast'):p.fail('Type de plan invalide')
    company_row=a._one(c,'core.company',co,co)
    if not p.flag(company_row['active']) or company_row['currency_code']!='MAD' or company_row['accounting_standard']!='CGNC':p.fail('Societe CGNC en MAD requise')
    scenario=a._valid(_one(c,'planning.scenario',co,sid));period=_one(c,'core.period',co,pid);year=_one(c,'core.fiscal_year',co,period['fiscal_year_id']);p.ident(scenario['revision'])
    start,end=p.day(period['start_date']),p.day(period['end_date'])
    if period['period_type']!='month' or not p.day(year['start_date'])<=start<=end<=p.day(year['end_date']) or not p.day(scenario['start_date'])<=start<=end<=p.day(scenario['end_date']):p.fail('Horizon ou periode mensuelle incompatible')
    # Match the SQL recipe: one complete calendar month, unique company-wide,
    # even if a duplicate period belongs to another fiscal year.
    if start.day!=1 or end!=start.replace(day=monthrange(start.year,start.month)[1]):p.fail('Mois civil incomplet')
    if c.execute(text("SELECT count(*) FROM core.period WHERE company_id=:co AND period_type='month' AND start_date<=:end AND end_date>=:start"),dict(co=co,start=start.isoformat(),end=end.isoformat())).scalar_one()!=1:p.fail('Periodes mensuelles chevauchantes')
    cache={};evidence=[];excluded=Counter();budgets={};actual=defaultdict(lambda:[p.ZERO,p.ZERO,[]]);seen=set()
    def ref(table,rid):
        key=(table,rid)
        if key not in cache:cache[key]=a._valid(_one(c,table,co,rid))
        return cache[key]
    def grain(row):
        acc=ref('accounting.account',row['account_id']);code=p.string(acc['code'],80)
        if not re.fullmatch(r'[1-8][0-9]{3,15}',code) or acc['account_class']!=code[0]:p.fail('Compte CGNC divergent')
        for k,t in [('project_id','core.project'),('cost_center_id','core.cost_center')]:
            if row[k] is not None:ref(t,row[k])
        return (acc['id'],row['project_id'],row['cost_center_id']),code
    args=dict(co=co,sid=sid,pid=pid,typ=plan_type,start=start.isoformat(),end=end.isoformat())
    for row in r._rows(c,'SELECT * FROM planning.budget_line WHERE company_id=:co AND scenario_id=:sid AND period_id=:pid AND plan_type=:typ AND deleted_at IS NULL ORDER BY id',args):
        k,code=grain(row)
        if k in seen:p.fail('Grain budgetaire duplique')
        seen.add(k)
        if code[0] not in '67':excluded['budget_outside_classes']+=1;continue
        if row['validation_status']!='validated':excluded['budget_not_validated']+=1;continue
        a._valid(row);a._mad(row);budgets[k]=(row,_signed(row['amount']));evidence.append(['budget',row])
    if c.execute(text('''SELECT count(*) FROM accounting.journal_line l LEFT JOIN accounting.journal_entry e ON e.company_id=l.company_id AND e.id=l.entry_id WHERE l.company_id=:co AND l.validation_status='validated' AND e.id IS NULL'''),args).scalar_one():p.fail('Ligne validee sans entete dans la societe')
    headers=r._rows(c,'''SELECT e.* FROM accounting.journal_entry e WHERE e.company_id=:co AND (e.period_id=:pid OR e.accounting_date BETWEEN :start AND :end) ORDER BY e.id''',args)
    all_line_ids=set();posted_count=0;actual_line_count=0
    for h in headers:
        eid=p.ident(h['id']);ls=r._rows(c,'SELECT * FROM accounting.journal_line WHERE company_id=:co AND entry_id=:eid ORDER BY line_number,id',dict(co=co,eid=eid))
        if h['posting_state']=='reversed':p.fail('Ecriture contrepassable: traitement historique a valider')
        is_posted=h['posting_state']=='posted' or h['validation_status']=='validated' or any(z['validation_status']=='validated' for z in ls)
        if not is_posted:excluded['unposted_entries']+=1;continue
        if h['posting_state']!='posted' or h['validation_status']!='validated' or h['deleted_at'] is not None:p.fail('Statut ecriture non concordant')
        if h['period_id']!=pid or not start<=p.day(h['accounting_date'])<=end:p.fail('Ecriture date/periode divergente')
        p.ident(h['row_version']);journal=ref('accounting.journal',h['journal_id']);typ=journal['journal_type']
        if typ not in ('purchase','sale','bank','cash','general','opening','closing','result_closing','year_end_closing','result_transfer','result_allocation'):p.fail('Type de journal non classe')
        # Even excluded year-end/opening entries must balance; do not silently
        # drop corrupted entries. No inferred class 6/7 closing adjustment.
        movements=[];debit=credit=p.ZERO;numbers=set()
        for z in ls:
            lid=p.ident(z['id']);num=p.ident(z['line_number']);p.ident(z['row_version'])
            if lid in all_line_ids or num in numbers or z['validation_status']!='validated' or z['deleted_at'] is not None:p.fail('Identite ou statut ligne divergent')
            all_line_ids.add(lid);numbers.add(num);k,code=grain(z);db=p.money(z['debit']);cr=p.money(z['credit'])
            if (db>p.ZERO)==(cr>p.ZERO):p.fail('Ligne non unilaterale')
            debit+=db;credit+=cr;movements.append((k,code,db,cr,lid))
        if numbers!=set(range(1,len(ls)+1)):p.fail('Numerotation des lignes non continue')
        if len(ls)<2 or debit!=credit or debit<=p.ZERO or len({x[0][0] for x in movements})<2:p.fail('Ecriture non equilibree')
        evidence.append(['entry',h,ls,journal])
        if typ in ('opening','closing','result_closing','year_end_closing','result_transfer','result_allocation'):excluded['opening_closing_entries']+=1;continue
        posted_count+=1
        for k,code,db,cr,lid in movements:
            if code[0] not in '67':excluded['actual_outside_classes']+=1;continue
            v=actual[k];v[0]+=db;v[1]+=cr;v[2].append(lid);actual_line_count+=1
    rows=[]
    for k in sorted(set(budgets)|set(actual),key=lambda q:(cache['accounting.account',q[0]]['code'],q[0],q[1] or 0,q[2] or 0)):
        acc=cache['accounting.account',k[0]];b=budgets.get(k);av=actual.get(k);bv=b[1] if b else None;net=av[0]-av[1] if av else None
        delta=net-bv if net is not None and bv is not None else None
        rows.append(dict(account_id=k[0],account_code=acc['code'],project_id=k[1],cost_center_id=k[2],budget_id=b[0]['id'] if b else None,budget=_fmt(bv),actual=_fmt(net),actual_debit=_fmt(av[0] if av else None),actual_credit=_fmt(av[1] if av else None),delta=_fmt(delta),delta_pct=_fmt((delta/abs(bv)*100).quantize(p.CENT,rounding=ROUND_HALF_UP)) if delta is not None and bv else None,assessment=('favorable' if delta<0 else 'unfavorable' if delta>0 else 'on_budget') if delta is not None else None,state='comparable' if delta is not None else 'budget_only' if b else 'actual_only',actual_line_ids=sorted(av[2]) if av else []))
    counts=Counter(z['state'] for z in rows);comparable=[z for z in rows if z['state']=='comparable'];total_budget=sum((Decimal(z['budget']) for z in comparable),p.ZERO);total_actual=sum((Decimal(z['actual']) for z in comparable),p.ZERO)
    result=dict(schema='diavifin.v5.rc029.normalized-budget-actual.v1',company_id=co,scenario_id=sid,scenario_revision=scenario['revision'],period_id=pid,fiscal_year_id=year['id'],start_date=start.isoformat(),end_date=end.isoformat(),plan_type=plan_type,currency='MAD',rows=rows,counts={k:counts[k] for k in ('comparable','budget_only','actual_only')},excluded=dict(excluded),posted_entry_count=posted_count,actual_line_count=actual_line_count,comparable_totals=dict(budget=_fmt(total_budget) if comparable else None,actual=_fmt(total_actual) if comparable else None,delta=_fmt(total_actual-total_budget) if comparable else None),source_sha256=p.digest([company_row,scenario,period,year,evidence,sorted(cache.items(),key=lambda x:x[0])]),scope='validated ledger status, exact CGNC class 6/7 dimensions; no closing/opening journals; no implicit allocation or zero for missing counterpart',actual_completeness_confirmed=False,source_workflow_certified=False,production_authorized=False,postgresql_runtime_verified=False)
    result['sha256']=p.digest(result);return result
