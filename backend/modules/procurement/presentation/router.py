"""RC07.3 opt-in HTTP router for the disposable local PostgreSQL recipe.

NOT mounted in server.py. There is deliberately no default identity resolver,
credential configuration, or production switch. The operator must supply an
explicit server-side binding for each authenticated pilot workspace/user,
including the mapped normalized company, individual actor, and restricted
engine. The pilot and normalized data sources are not synchronized here.
No client-provided actor/company/role, arbitrary SQL, or calculated totals.
"""
import json
import os
from dataclasses import dataclass
from typing import Annotated, Callable, Literal
from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from backend import collaboration as c
from ..infrastructure import postgres_transactions as service
from backend import write_access

MAX_BODY=1048576
MAX_SAFE_ID=9007199254740991
ACTIONS=frozenset(('preview_submit','preview_decide','create','edit','submit','approve','reject'))
Id=Annotated[StrictInt,Field(gt=0,le=MAX_SAFE_ID)]
MarketPath=Annotated[int,Path(gt=0,le=MAX_SAFE_ID)]
CertificatePath=Annotated[int,Path(ge=1,le=100)]
WorkspacePath=Annotated[str,Path(min_length=1,max_length=128)]
Proof=Annotated[StrictStr,Field(pattern=r'^[0-9a-f]{64}$')]
ExactDecimal=Annotated[StrictStr,Field(min_length=1,max_length=40,pattern=r'^[0-9]+(\.[0-9]+)?$')]
ShortText=Annotated[StrictStr,Field(min_length=1,max_length=500)]


class StrictModel(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)


class MeasuredLine(StrictModel):
    item_code: Annotated[StrictStr,Field(min_length=1,max_length=80)]
    period_quantity: ExactDecimal


class Adjustment(StrictModel):
    line_no: Annotated[StrictInt,Field(ge=1,le=1000000)]
    kind: Literal['price_increase','price_decrease','retention_withheld','retention_released',
                  'advance_recovery','penalty','other_deduction','other_addition']
    advance_no: Id | None
    amount_ht: ExactDecimal | None
    amount_tax: ExactDecimal | None
    settlement_ttc: ExactDecimal | None
    reason: ShortText
    document_id: Id


class DraftPayload(StrictModel):
    period_id: Id
    measured_on: Annotated[StrictStr,Field(pattern=r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$')]
    reference: Annotated[StrictStr,Field(min_length=1,max_length=120)]
    document_id: Id
    physical_fraction: ExactDecimal | None
    lines: Annotated[list[MeasuredLine],Field(max_length=1000)]
    adjustments: Annotated[list[Adjustment],Field(max_length=1000)]


class SaveBody(StrictModel):
    expected_sha256: Proof | None
    payload: DraftPayload


class TransitionBody(StrictModel):
    expected_sha256: Proof
    reason: ShortText


@dataclass(frozen=True)
class RecipeBinding:
    # Construct ONLY from an operator-controlled identity mapping, not from
    # a request body, cookie value, client headers or query parameters.
    workspace_id: str
    pilot_user_id: str
    company_id: int
    actor_id: int
    engine: Engine
    allowed_actions: frozenset[str]


def _gate():
    if os.getenv('DIAVIFIN_ENABLE_MARKET_HTTP_RECIPE')!='1' or \
       os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1':
        raise HTTPException(503,'Service de recette non activé.')


def _unique_pairs(pairs):
    result={}
    for k,v in pairs:
        if k in result:
            raise ValueError('Duplicate JSON field')
        result[k]=v
    return result


def _invalid_constant(_):
    raise ValueError('Invalid JSON constant')


async def _json_body(request: Request,model):
    # Bound incoming bytes before parsing, including chunked requests.
    _gate()
    if request.headers.get('content-type','').split(';',1)[0].strip().lower()!='application/json':
        raise HTTPException(415,'JSON requis.')
    if request.headers.get('content-encoding','identity').lower()!='identity':
        raise HTTPException(415,'Encodage non pris en charge.')
    raw=bytearray()
    async for chunk in request.stream():
        if len(raw)+len(chunk)>MAX_BODY:
            raise HTTPException(413,'Requête trop volumineuse.')
        raw.extend(chunk)
    try:
        value=json.loads(raw.decode('utf-8'),object_pairs_hook=_unique_pairs,parse_constant=_invalid_constant)
        return model.model_validate(value)
    except (ValueError,TypeError,UnicodeError,RecursionError,ValidationError):
        # Never echo financial payloads, private identifiers or credentials.
        raise HTTPException(422,'Structure de requête invalide.') from None


async def _save_body(request: Request):
    return await _json_body(request,SaveBody)


async def _transition_body(request: Request):
    return await _json_body(request,TransitionBody)


def _safe_wire(value):
    # BIGINT identifiers outside the JavaScript safe integer range must
    # not be rounded in the browser. Financial amounts are decimal strings.
    if type(value) is int and abs(value)>MAX_SAFE_ID:
        return str(value)
    if type(value) is dict:
        return {k:_safe_wire(v) for k,v in value.items()}
    if type(value) is list:
        return [_safe_wire(v) for v in value]
    return value


def _db_error(exc):
    code=getattr(exc.orig,'sqlstate',None)
    if code=='42501':
        return HTTPException(403,'Opération non autorisée.')
    if code in ('40001','40P01','55P03','55000','23505'):
        return HTTPException(409,'Conflit de données. Actualiser le décompte.')
    if isinstance(code,str) and code.startswith(('22','23')):
        return HTTPException(422,'Données financières ou références non conformes.')
    return HTTPException(503,'Service transactionnel de recette indisponible.')


def _check_binding(binding,wid,user,action):
    if not isinstance(binding,RecipeBinding) or binding.workspace_id!=wid \
       or binding.pilot_user_id!=user['id'] or type(binding.allowed_actions) is not frozenset \
       or not binding.allowed_actions<=ACTIONS or action not in binding.allowed_actions:
        raise HTTPException(403,'Affectation de recette non autorisée.')
    for key in ('company_id','actor_id'):
        value=getattr(binding,key)
        if type(value) is not int or not 1<=value<10**18:
            raise HTTPException(503,'Correspondance relationnelle indisponible.')
    if not isinstance(binding.engine,Engine):
        raise HTTPException(503,'Connexion de recette indisponible.')
    url=binding.engine.url
    # Reject remote targets BEFORE even opening a connection.
    if url.drivername!='postgresql+psycopg' or url.host!='127.0.0.1' \
       or url.database!='diavifin_test_normalized_cloud4' or url.query or not url.username \
       or any(os.getenv(k) and not os.getenv(k).startswith('sqlite:') for k in service.ENV_KEYS):
        raise HTTPException(503,'Cible isolée de recette requise.')


def _pilot_policy(conn,wid,user,role,action):
    if action in ('preview_submit','preview_decide'):
        return
    if action in ('create','edit','submit') and role not in ('editor','reviewer'):
        raise HTTPException(403,'Modification non autorisée.')
    if action in ('approve','reject') and role!='reviewer':
        raise HTTPException(403,'Validation non autorisée.')
    policy=write_access.get_policy(conn,wid,user['id'])
    if policy is not None:
        families,_=write_access.catalog()
        family=families.get('sector.project_progress')
        needed={'create':'create','edit':'edit','submit':'submit',
                'approve':'approve','reject':'approve'}[action]
        if family is None or needed not in policy['families'].get(family,[]):
            raise HTTPException(403,'Action hors habilitation métier.')


def make_recipe_router(resolve_binding: Callable[[str,dict],RecipeBinding]):
    """Return a router; do not include it in the production application.

    Resolver is a trusted, explicit per-user/workspace mapping. No default
    is supplied. The caller must enforce the existing application's
    same-origin policy and provision isolated, individually mapped logins.
    Database privileges and actor scope are rechecked by the Python service.
    """
    if not callable(resolve_binding):
        raise TypeError('Explicit server-side recipe identity resolver required')
    router=APIRouter(prefix='/api/collab/workspaces/{wid}/market-recipe',tags=['market-recipe-rc073'])

    def execute(wid,market,number,request,user,response,action,fn,*args):
        _gate()
        try:
            # Pilot access is checked first and retained through the isolated
            # DB transaction. It is not a second business-data write.
            with c.engine().begin() as pilot:
                _,role=c.lock_workspace(pilot,wid,user)
                c.lock_accounts(pilot,user['id'])
                c.live_session(pilot,request,user)
                _pilot_policy(pilot,wid,user,role,action)
                binding=resolve_binding(wid,user)
                _check_binding(binding,wid,user,action)
                scope=dict(company_id=binding.company_id,contract_id=market,
                           certificate_no=number,actor_id=binding.actor_id)
                with binding.engine.connect() as conn:
                    with conn.begin():
                        result=fn(conn,scope,*args)
                        if result.get('production_authorized') is not False:
                            raise ValueError('Recipe result required')
                        # Previews never commit even an accidental mutation.
                        if action.startswith('preview_'):
                            conn.rollback()
                response.headers['Cache-Control']='no-store'
                return _safe_wire(result)
        except HTTPException:
            raise
        except DBAPIError as exc:
            raise _db_error(exc) from None
        except (ValueError,TypeError):
            raise HTTPException(422,'Contrôle du décompte refusé.') from None
        except SQLAlchemyError:
            raise HTTPException(503,'Service de recette indisponible.') from None

    @router.get('/markets/{market}/certificates/{number}/preview')
    def preview(wid: WorkspacePath,market: MarketPath,number: CertificatePath,
                request: Request,response: Response,stage: Literal['submit','decide']='submit',
                user=Depends(c.require_user)):
        return execute(wid,market,number,request,user,response,'preview_'+stage,service.preview,stage)

    @router.post('/markets/{market}/certificates/{number}',status_code=201,
                 dependencies=[Depends(c.write_guard)])
    def create(wid: WorkspacePath,market: MarketPath,number: CertificatePath,
               request: Request,response: Response,user=Depends(c.require_user),
               body=Depends(_save_body)):
        if body.expected_sha256 is not None:
            raise HTTPException(422,'La création exige une empreinte nulle.')
        return execute(wid,market,number,request,user,response,'create',service.save_draft,
                       None,body.payload.model_dump())

    @router.put('/markets/{market}/certificates/{number}',dependencies=[Depends(c.write_guard)])
    def edit(wid: WorkspacePath,market: MarketPath,number: CertificatePath,
             request: Request,response: Response,user=Depends(c.require_user),
             body=Depends(_save_body)):
        if body.expected_sha256 is None:
            raise HTTPException(422,'Empreinte du brouillon obligatoire.')
        return execute(wid,market,number,request,user,response,'edit',service.save_draft,
                       body.expected_sha256,body.payload.model_dump())

    @router.post('/markets/{market}/certificates/{number}/{action}',
                 dependencies=[Depends(c.write_guard)])
    def transition(wid: WorkspacePath,market: MarketPath,number: CertificatePath,
                   action: Literal['submit','approve','reject'],request: Request,response: Response,
                   user=Depends(c.require_user),body=Depends(_transition_body)):
        return execute(wid,market,number,request,user,response,action,service.transition,
                       body.expected_sha256,action,body.reason)

    return router
