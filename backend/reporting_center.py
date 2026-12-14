"""V5.1 documentary reporting, consolidation preparation and collaboration.
No inferred cross-company access, elimination, calculation or mutation.
"""
import json
from fastapi import APIRouter, Depends, Response
from . import collaboration as c, grid_query as g, register_cockpit as cockpit

router=APIRouter(prefix='/api/collab', tags=['reporting-center'])
GROUPS = (
    ('Stratégie et simulations', ('strategy.market_observation', 'strategy.objective', 'strategy.action_plan', 'planning.simulation_run',)),
    ('Reporting et indicateurs', ('reporting.analysis_note', 'reporting.kpi_definition', 'reporting.kpi_result', 'reporting.dashboard_template', 'reporting.report_snapshot',)),
    ('Préparation de la consolidation', ('sector.intercompany_transaction', 'local.group_package', 'local.group_elimination',)),
    ('Historique collaboratif', ('workflow.review_event',)),
)
# Strict same-company links only. Intercompany counterparties and polymorphic
# review events require separate business/scope validation, not this checker.
REFERENCES = {
    'strategy.market_observation': {'period_id':'core.period'},
    'strategy.objective': {'period_id':'core.period'},
    'strategy.action_plan': {'objective_id':'strategy.objective'},
    'planning.simulation_run': {'scenario_id':'planning.scenario'},
    'reporting.analysis_note': {'period_id':'core.period'},
    'reporting.kpi_result': {'period_id':'core.period', 'kpi_definition_id':'reporting.kpi_definition'},
    'sector.intercompany_transaction': {'period_id':'core.period'},
    'local.group_package': {'period_id':'core.period'},
    'local.group_elimination': {'period_id':'core.period'},
}


def inventory(state, company_id, catalogue):
    groups = cockpit.inventory(state, company_id, catalogue, GROUPS)
    checks = cockpit.relation_checks(state, company_id, REFERENCES)
    for group in groups:
        for register in group['registers']:
            if register['form'] in checks:
                register['relations'] = checks[register['form']]
    return groups


@router.get('/workspaces/{wid}/reporting-center')
def center(wid: str, response: Response, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space, role = c.indexed_read(conn, wid, user)
        state=json.loads(space['state']);company_id=space['company_id']
        response.headers['Cache-Control']='no-store'
        return {'scope':'authenticated_pilot_reporting_register','label':space['label'],'role':role,
                'revision':space['revision'],'years':cockpit.years(state,company_id),
                'groups':inventory(state,company_id,g.catalog()),'all_years':True,
                'normalized_v5_connected':False,'production_authorized':False,
                'kpi_recalculated':False,'consolidation_certified':False,
                'review_history_verified':False}
