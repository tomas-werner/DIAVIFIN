"""Opt-in FastAPI adapter for the disposable normalized budget recipe only."""
from dataclasses import dataclass, field
from datetime import date, datetime
from calendar import monthrange
from decimal import Decimal, localcontext
import os
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.routing import APIRoute
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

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

@dataclass(frozen=True)
class Binding:
    """Trusted server-side binding, never created from request credentials."""
    company_id: int
    scenario_id: int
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
    require(isinstance(body,MonthlyComparison))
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
                # SQL is authoritative for the rounded percentage; never invent one at zero.
                require((pct is None)==(b==0))
                budget_total+=b;actual_total+=a
            else:
                state='budget_only' if b is not None else 'actual_only'
                require(delta is None and pct is None and row['assessment'] is None)
            require(row['state']==state);counts[state]+=1
        reported=result['counts'];require(isinstance(reported,dict) and set(reported)==set(counts)
            and all(type(reported[k]) is int and reported[k]==v for k,v in counts.items()))
        totals=result['comparable_totals'];require(isinstance(totals,dict) and set(totals)=={'budget','actual','delta'})
        expected=(budget_total,actual_total,actual_total-budget_total) if counts['comparable'] else (None,None,None)
        require(tuple(amount(totals[k]) for k in ('budget','actual','delta'))==expected)
    return result


def check_result(kind, body, result):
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

def sql_status(code):
    return {'42501':403,'P0002':404,'PBA01':409,'PBL01':409,'40001':409,'40P01':409,
            '23514':422,'22023':422,'55P03':503,'57014':503}.get(code,503)

def execute(binding, kind, body, *, env=None):
    """Use the actual individual login. No shared privileged pool or SET ROLE."""
    check_binding(binding,body)
    check_environment(os.environ if env is None else env)
    try:
        import psycopg
    except ImportError:
        raise RecipeFailure() from None
    queries={
        'preview':('SELECT budget_v5_recipe.preview(%s,%s)', (body.company_id,body.scenario_id)),
        'transition':('SELECT budget_v5_recipe.transition(%s,%s,%s,%s,%s)',
                      (body.company_id,body.scenario_id,getattr(body,'version',None),getattr(body,'action',None),getattr(body,'fingerprint',None))),
        'receipt':('SELECT budget_v5_recipe.receipt(%s,%s,%s)',(body.company_id,body.scenario_id,getattr(body,'cycle',None))),
    }
    if kind=='comparison':
        require(isinstance(body,MonthlyComparison))
        queries['comparison']=('SELECT budget_v5_recipe.compare_month(%s,%s,%s,%s,%s)',
            (body.company_id,body.scenario_id,body.cycle,date.fromisoformat(body.period),body.plan_type))
    if kind=='append':
        require(isinstance(body,AppendDraft))
        from psycopg.types.json import Jsonb
        queries['append']=('SELECT budget_v5_recipe.append_draft(%s,%s,%s,%s)',
                           (body.company_id,body.scenario_id,body.version,Jsonb([r.model_dump() for r in body.rows])))
    require(kind in queries)
    try:
        with psycopg.connect(host='127.0.0.1',hostaddr='127.0.0.1',port=binding.port,dbname=DB,
                user=binding.login,password=binding.password,sslmode='disable',options='',connect_timeout=5) as conn:
            conn.execute("SET LOCAL statement_timeout='15s'")
            conn.execute("SET LOCAL lock_timeout='5s'")
            conn.execute("SET LOCAL search_path=pg_catalog")
            conn.execute("SET LOCAL TimeZone='UTC'")
            identity=conn.execute("""SELECT current_database(),session_user,current_user,
                inet_server_addr()='127.0.0.1'::inet,current_setting('server_version_num')::int>=150000,
                rolcanlogin AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls)
                FROM pg_roles WHERE rolname=session_user""").fetchone()
            require(identity==(DB,binding.login,binding.login,True,True,True))
            parents=conn.execute("SELECT rolname FROM pg_roles WHERE rolname<>session_user AND pg_has_role(session_user,oid,'MEMBER') ORDER BY rolname").fetchall()
            require(parents==[(GROUP,)])
            # Inspect catalog metadata, not inaccessible business schemas.
            require(conn.execute("""SELECT NOT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public' AND left(c.relname,6)='pilot_')
                AND EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='pilot_bridge' AND c.relname='projection_manifest' AND c.relkind='r')
                AND NOT pg_has_role(session_user,datdba,'MEMBER')
                FROM pg_database WHERE datname=current_database()""").fetchone()==(True,))
            row=conn.execute(*queries[kind]).fetchone()
            require(row is not None and len(row)==1)
            result=check_result(kind,body,row[0])
        return result
    except psycopg.Error as exc:
        raise RecipeFailure(sql_status(exc.sqlstate)) from None
    except RecipeFailure:
        raise
    except Exception:
        raise RecipeFailure() from None

class PrivateValidationRoute(APIRoute):
    """Do not echo rejected field values or giant invalid batches in errors."""
    def get_route_handler(self):
        handler=super().get_route_handler()
        async def route(request):
            try:
                return await handler(request)
            except RequestValidationError:
                return JSONResponse(status_code=422,content={'detail':'Invalid recipe input'},headers={'Cache-Control':'no-store'})
        return route

def create_router(*, authenticate, write_guard, resolve_binding, service=execute):
    """Unregistered by default. Host must supply trusted auth and scope binding."""
    require(all(callable(x) for x in (authenticate,write_guard,resolve_binding,service)))
    router=APIRouter(prefix='/api/recipe/normalized-budget',dependencies=[Depends(write_guard)],route_class=PrivateValidationRoute)

    def run(kind,body,response,user):
        try:
            binding=resolve_binding(user,body.company_id,body.scenario_id)
            check_binding(binding,body)
            result=check_result(kind,body,service(binding,kind,body))
        except RecipeFailure as exc:
            raise HTTPException(exc.status,'Recette budgetaire indisponible ou operation refusee.') from None
        except Exception:
            raise HTTPException(503,'Recette budgetaire indisponible.') from None
        response.headers['Cache-Control']='no-store'
        return {'company_id':body.company_id,'scenario_id':body.scenario_id,'recipe_only':True,'result':result}

    @router.post('/preview')
    def preview(body:Selection,response:Response,user=Depends(authenticate)):
        return run('preview',body,response,user)

    @router.post('/transition')
    def transition(body:Decision,response:Response,user=Depends(authenticate)):
        return run('transition',body,response,user)

    @router.post('/receipt')
    def receipt(body:Receipt,response:Response,user=Depends(authenticate)):
        return run('receipt',body,response,user)

    @router.post('/comparison')
    def comparison(body:MonthlyComparison,response:Response,user=Depends(authenticate)):
        return run('comparison',body,response,user)

    @router.post('/comparison/export')
    def comparison_export(body:ComparisonExport,response:Response,user=Depends(authenticate)):
        from .normalized_budget_export_recipe import ExportValueError, export_comparison

        current=MonthlyComparison(**body.model_dump(exclude={'file_format','expected_fingerprint'}))
        result=run('comparison',current,response,user)['result']
        if result['fingerprint']!=body.expected_fingerprint:
            raise HTTPException(409,'Rapport modifié : rechargez le rapprochement avant export.',
                                headers={'Cache-Control':'no-store'})
        try:
            media,data=export_comparison(result,body.file_format)
        except ExportValueError as exc:
            raise HTTPException(422,str(exc),headers={'Cache-Control':'no-store'}) from None
        suffix='xlsx' if body.file_format=='xlsx' else 'zip'
        return Response(data,media_type=media,headers={
            'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
            'Content-Disposition':f'attachment; filename="diavifin-rapprochement.{suffix}"'})

    @router.post('/append')
    def append(body:AppendDraft,response:Response,user=Depends(authenticate)):
        return run('append',body,response,user)

    return router
