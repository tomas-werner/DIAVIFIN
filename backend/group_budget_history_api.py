"""Staged history API for the migrated 20-table recipe.

Not imported or mounted by the operational server. Mount explicitly in the
isolated recipe only; the schema/backup/runtime cutover remains separate.
"""
from typing import Literal
from fastapi import APIRouter, Depends, Request, Response, HTTPException
from pydantic import Field, StrictInt, StrictStr
from . import collaboration as c, budget_builder as b
from . import group_budget_history as h, group_budget_adjustments as ga
from . import group_budget_schema as gs
from .pilot_transfer import exact_schema

class ScopeMember(b.StrictBody):
    workspace_id:b.ID
    company_id:b.ID
    budget_scenario_id:b.ID
    forecast_scenario_id:b.ID
    actual_through_period_id:b.ID
    budget_scope:Literal['working','approved']

class Scope(b.StrictBody):
    members:list[ScopeMember]=Field(min_length=2,max_length=6)

class Load(Scope):
    version_no:StrictInt=Field(ge=1,le=h.MAX_VERSIONS)

class Compare(Scope):
    base_version:StrictInt=Field(ge=1,le=h.MAX_VERSIONS)
    target_version:StrictInt=Field(ge=1,le=h.MAX_VERSIONS)

class CompareExport(Compare):
    base_digest:StrictStr=Field(pattern=ga.HASH)
    target_digest:StrictStr=Field(pattern=ga.HASH)
    format:Literal['xlsx','csv']

class Save(b.StrictBody):
    adjustment:ga.Request
    reference:StrictStr=Field(min_length=1,max_length=200)
    expected_version:StrictInt=Field(ge=0,le=h.MAX_VERSIONS)
    preview_digest:StrictStr=Field(pattern=ga.HASH)

def scope_of(body):
    scope=sorted((m.model_dump() for m in body.members),key=lambda x:x['workspace_id'])
    h.key_of(scope)
    return scope

def verify_journal(conn,table,scope):
    try:h.verify_audit(conn,table,scope)
    except ValueError:b.fail('Journal historique intragroupe incoherent.',503)

def make_router(table):
    if table.name!=h.TABLE or gs.expected_count(table.metadata)!=20:
        raise ValueError('Candidate metadata required')
    router=APIRouter(prefix='/api/collab/group-budget/intercompany',tags=['group-budget-history-recipe'])
    def schema(conn):
        try:exact_schema(conn,metadata=table.metadata)
        except (ValueError,RuntimeError):b.fail('Schema historique non disponible.',503)
    def read_context(conn,body,user,request):
        scope=scope_of(body)
        h.authorize(conn,scope,user,request)
        return scope

    @router.post('/save',dependencies=[Depends(c.write_guard)])
    def save(body:Save,request:Request,response:Response,user=Depends(c.require_user)):
        response.headers['Cache-Control']='no-store'
        members=sorted(body.adjustment.portfolio.members,key=lambda m:m.workspace_id)
        if len({m.workspace_id for m in members})!=len(members):b.fail('Dossier en double.')
        with c.engine().begin() as conn:
            schema(conn)
            scope=[]
            for m in members:
                sp,_=c.lock_workspace(conn,m.workspace_id,user)
                if not sp['company_id']:b.fail('Societe non renseignee.')
                scope.append({k:sp['company_id'] if k=='company_id' else getattr(m,k) for k in h.MEMBER_KEYS})
            h.authorize(conn,scope,user,request,write=True)
            verify_journal(conn,table,scope)
            report=ga.dataset(body.adjustment,user,conn=conn)
            assumptions=body.adjustment.model_dump()
            if h.report_scope(assumptions,report)!=scope:b.fail('Perimetre source divergent.',503)
            receipt=h.append_audited(conn,table,assumptions,report,body.reference,
                body.expected_version,body.preview_digest,user['id'])
            return dict(receipt=receipt,scope=scope,production_authorized=False)

    @router.post('/history',dependencies=[Depends(c.write_guard)])
    def history(body:Scope,request:Request,response:Response,user=Depends(c.require_user)):
        response.headers['Cache-Control']='no-store'
        with c.engine().begin() as conn:
            schema(conn);scope=read_context(conn,body,user,request)
            rows,_=h.read_versions(conn,table,scope)
            try:
                h.authorize(conn,scope,user,request,write=True)
                can_save=True
            except HTTPException as exc:
                if exc.status_code!=403:raise
                can_save=False
            return dict(head_version=len(rows),versions=rows[::-1],can_save=can_save,
                        scope=scope,source_freshness_verified=False,production_authorized=False)

    @router.post('/load',dependencies=[Depends(c.write_guard)])
    def load(body:Load,request:Request,response:Response,user=Depends(c.require_user)):
        response.headers['Cache-Control']='no-store'
        with c.engine().begin() as conn:
            schema(conn);scope=read_context(conn,body,user,request)
            _,selected=h.read_versions(conn,table,scope,(body.version_no,))
            r,v=selected[body.version_no]
            return dict(receipt=h.metadata(r,v),scope=scope,assumptions=v['assumptions'],
                        report=v['report'],source_freshness_verified=False,production_authorized=False)

    def comparison(body,user,request):
        with c.engine().begin() as conn:
            schema(conn)
            scope=read_context(conn,body,user,request)
            a,z=body.base_version,body.target_version
            if a==z:b.fail('Choisir deux versions distinctes.')
            _,selected=h.read_versions(conn,table,scope,(a,z))
        return h.compare_versions(selected[a],selected[z])

    @router.post('/compare',dependencies=[Depends(c.write_guard)])
    def compare(body:Compare,request:Request,response:Response,user=Depends(c.require_user)):
        response.headers['Cache-Control']='no-store'
        return comparison(body,user,request)

    @router.post('/compare-export',dependencies=[Depends(c.write_guard)])
    def export(body:CompareExport,request:Request,user=Depends(c.require_user)):
        from . import pilot_budget_exports as ex
        data=comparison(body,user,request)
        if (data['base']['receipt_digest']!=body.base_digest or
                data['target']['receipt_digest']!=body.target_digest):
            b.fail('Versions modifiées. Recharger la comparaison.',409)
        versions=[dict(side=side,**ex.pick(data[side],(
            'scope_key','receipt_digest','report_digest','created_at','version_no',
            'source_freshness_verified','production_authorized'))) for side in ('base','target')]
        schemas=dict(Versions=ex.fields('side scope_key receipt_digest report_digest created_at',
            integer='version_no',boolean='source_freshness_verified production_authorized'),
            Differences=ex.fields('table horizon category metric',money='base target delta'))
        bundle=ex.finish('GroupBudgetComparison',schemas,
            dict(Versions=versions,Differences=data['rows']),[],
            'Historique en DH. Écart = cible moins base. Une cellule vide représente une donnée inconnue. '
            'Les hypothèses peuvent différer. Les sources actuelles ne sont pas contrôlées.')
        return ex.download(bundle,body.format)
    return router
