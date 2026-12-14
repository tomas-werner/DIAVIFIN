"""Opt-in FastAPI routes. Never mounted automatically."""
from fastapi import APIRouter, Depends, HTTPException, Response, Request
from fastapi.routing import APIRoute
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, FileResponse
from pathlib import Path
from typing import Literal
from hashlib import sha256
from starlette.concurrency import run_in_threadpool
from ..application.recipe_contract import (
    DB, GROUP, Hash, Ident, Version, ACTIONS, Selection, Decision, Receipt,
    Code, Period, Account, Amount, MonthlyComparison, RevisionComparison, OutlookComparison, ComparisonExport, DraftLine,
    AppendDraft, IdempotentAppend, CreateScenario, IdempotentCreateScenario, ReviseScenario, AdjustDraft, WorkbookSelection, WorkbookAppend, WorkbookAdjust, Binding, RecipeFailure, require, is_int, is_hash,
    check_binding, check_environment, check_dossier, check_comparison, check_result, outlook_summary,
)
from ..infrastructure.postgres_recipe import execute, sql_status

class OutlookExport(OutlookComparison):
    file_format: Literal['xlsx','csv']
    expected_fingerprint: Hash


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

def create_router(*, authenticate, write_guard, resolve_binding, service=execute, resolve_creation_binding=None, enable_outlook_dashboard=False, enable_workbook_archive=False):
    """Unregistered by default. Host must supply trusted auth and scope binding."""
    require(all(callable(x) for x in (authenticate,write_guard,resolve_binding,service)))
    require(resolve_creation_binding is None or callable(resolve_creation_binding))
    require(type(enable_outlook_dashboard) is bool and type(enable_workbook_archive) is bool)
    router=APIRouter(prefix='/api/recipe/normalized-budget',dependencies=[Depends(write_guard)],route_class=PrivateValidationRoute)

    def run(kind,body,response,user):
        try:
            binding=(resolve_creation_binding(user,body.company_id) if kind in ('create','create_idempotent')
                     else resolve_binding(user,body.company_id,body.scenario_id))
            check_binding(binding,body)
            if kind in ('revision_comparison','outlook'):
                ids=[body.revised_scenario_id]
                if kind=='outlook':ids.append(body.forecast_scenario_id)
                for sid in ids:
                    other=Selection(company_id=body.company_id,scenario_id=sid)
                    second=resolve_binding(user,other.company_id,other.scenario_id)
                    check_binding(second,other)
                    if (binding.login,binding.password,binding.port)!=(second.login,second.password,second.port):
                        raise RecipeFailure(403)
            result=check_result(kind,body,service(binding,kind,body))
        except RecipeFailure as exc:
            raise HTTPException(exc.status,'Recette budgetaire indisponible ou operation refusee.') from None
        except Exception:
            raise HTTPException(503,'Recette budgetaire indisponible.') from None
        response.headers['Cache-Control']='no-store'
        return {'company_id':body.company_id,'scenario_id':result['scenario_id'] if kind in ('create','create_idempotent') else body.scenario_id,
                'recipe_only':True,'result':result}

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

    @router.post('/revision-comparison')
    def revision_comparison(body:RevisionComparison,response:Response,user=Depends(authenticate)):
        return run('revision_comparison',body,response,user)

    @router.post('/outlook')
    def outlook(body:OutlookComparison,response:Response,user=Depends(authenticate)):
        return run('outlook',body,response,user)

    @router.post('/outlook/summary')
    def outlook_report(body:OutlookComparison,response:Response,user=Depends(authenticate)):
        envelope=run('outlook',body,response,user)
        try:
            envelope['result']=outlook_summary(body,envelope['result'])
        except Exception:
            raise HTTPException(503,'Synthese budgetaire indisponible.') from None
        return envelope

    @router.post('/outlook/export')
    def outlook_export(body:OutlookExport,response:Response,user=Depends(authenticate)):
        from ..infrastructure.report_export import ExportValueError, export_outlook
        current=OutlookComparison(**body.model_dump(exclude={'file_format','expected_fingerprint'}))
        source=run('outlook',current,response,user)['result']
        try:
            summary=outlook_summary(current,source)
        except Exception:
            raise HTTPException(503,'Synthese budgetaire indisponible.') from None
        if summary['fingerprint']!=body.expected_fingerprint:
            raise HTTPException(409,'Rapport modifie : actualiser avant export.',headers={'Cache-Control':'no-store'})
        try:
            media,data=export_outlook(summary,source,body.file_format)
        except ExportValueError as exc:
            raise HTTPException(422,str(exc),headers={'Cache-Control':'no-store'}) from None
        suffix='xlsx' if body.file_format=='xlsx' else 'zip'
        return Response(data,media_type=media,headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
                'Content-Disposition':f'attachment; filename="diavifin-outlook.{suffix}"'})

    if enable_outlook_dashboard:
        # Only an explicitly mounted recipe host may expose these assets.
        asset_router=APIRouter(prefix=router.prefix,route_class=PrivateValidationRoute)
        assets=Path(__file__).resolve().parents[4]/'frontend'/'recipe'
        headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
                 'Content-Security-Policy':"default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
                 'Referrer-Policy':'no-referrer'}
        @asset_router.get('/outlook/dashboard',include_in_schema=False)
        def outlook_dashboard(user=Depends(authenticate)):
            return FileResponse(assets/'budget_outlook.html',media_type='text/html',headers=headers)

        @asset_router.get('/outlook/dashboard.js',include_in_schema=False)
        def outlook_dashboard_script(user=Depends(authenticate)):
            return FileResponse(assets/'budget_outlook.js',media_type='text/javascript',headers=headers)

    @router.post('/comparison/export')
    def comparison_export(body:ComparisonExport,response:Response,user=Depends(authenticate)):
        from ..infrastructure.report_export import ExportValueError, export_comparison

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

    @router.post('/workbook')
    async def workbook(request:Request,response:Response,user=Depends(authenticate)):
        from backend import budget_excel_recipe as excel
        from pydantic import ValidationError
        import json
        try:
            if request.headers.get('content-type','').split(';',1)[0].lower()!='application/octet-stream':
                raise HTTPException(415,'Classeur XLSX brut requis.')
            header=request.headers.get('X-DIAVIFIN-Workbook','')
            if not header or len(header)>4096:raise HTTPException(422,'Selection invalide.')
            selection=WorkbookSelection.model_validate_json(header)
            # Refuse the scope before reading any potentially large input.
            check_binding(resolve_binding(user,selection.company_id,selection.scenario_id),selection)
            raw=bytearray()
            async for chunk in request.stream():
                if len(raw)+len(chunk)>excel.MAX_FILE:raise HTTPException(413,'Classeur trop volumineux.')
                raw.extend(chunk)
            data=bytes(raw)
            def prepare():
                params=dict(company_id=selection.company_id,scenario_id=selection.scenario_id,version=selection.version)
                if selection.operation=='append':
                    payload=excel.prepare(data,**params)
                    payload['request_key']=selection.request_key
                    model=WorkbookAppend
                else:
                    payload=excel.prepare_adjustment(data,**params,fingerprint=selection.fingerprint,request_key=selection.request_key)
                    model=WorkbookAdjust
                prepared=model(**payload,source_sha256=sha256(data).hexdigest(),source_bytes=len(data))
                if enable_workbook_archive:
                    prepared._source_raw=data
                return prepared
            body=await run_in_threadpool(prepare)
        except RecipeFailure as exc:
            raise HTTPException(exc.status,'Recette budgetaire indisponible ou operation refusee.') from None
        except (ValidationError,excel.WorkbookRefused):
            raise HTTPException(422,'Classeur ou selection invalide.') from None
        return await run_in_threadpool(run,'workbook_'+selection.operation,body,response,user)

    @router.post('/append')
    def append(body:AppendDraft,response:Response,user=Depends(authenticate)):
        return run('append',body,response,user)

    @router.post('/append-idempotent')
    def append_idempotent(body:IdempotentAppend,response:Response,user=Depends(authenticate)):
        return run('append_idempotent',body,response,user)

    @router.post('/adjust')
    def adjust(body:AdjustDraft,response:Response,user=Depends(authenticate)):
        return run('adjust',body,response,user)

    @router.post('/revise')
    def revise(body:ReviseScenario,response:Response,user=Depends(authenticate)):
        return run('revise',body,response,user)

    if resolve_creation_binding is not None:
        @router.post('/create')
        def create(body:CreateScenario,response:Response,user=Depends(authenticate)):
            return run('create',body,response,user)

        @router.post('/create-idempotent')
        def create_idempotent(body:IdempotentCreateScenario,response:Response,user=Depends(authenticate)):
            return run('create_idempotent',body,response,user)

    if enable_outlook_dashboard:
        combined=APIRouter()
        combined.include_router(router)
        combined.include_router(asset_router)
        return combined
    return router
