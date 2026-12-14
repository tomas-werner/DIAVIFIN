"""V5.1 documentary quality checks of remaining company-scoped registers.
No recalculation, accounting posting, tax filing or normalized runtime.
"""
import json
from fastapi import APIRouter, Depends, Response
from . import collaboration as c, grid_query as g, register_cockpit as cockpit

router=APIRouter(prefix='/api/collab', tags=['analysis-data-center'])
GROUPS = (
    ('Administration de la société', ('core.establishment',)),
    ('Ajustements et dossiers fiscaux', ('accounting.adjustment', 'tax.vat_detail', 'tax.tax_audit',)),
    ('Données analytiques', ('operations.sales_detail', 'operations.cost_detail', 'operations.hr_metric',)),
    ('Indicateurs sectoriels', ('sector.production_metric', 'sector.service_metric',)),
)
REFERENCES = {
    'accounting.adjustment': {'period_id':'core.period', 'account_id':'accounting.account'},
    'operations.sales_detail': {'period_id':'core.period'},
    'operations.cost_detail': {'period_id':'core.period'},
    'operations.hr_metric': {'period_id':'core.period'},
    'tax.vat_detail': {'period_id':'core.period'},
    'tax.tax_audit': {'period_id':'core.period'},
    'sector.production_metric': {'period_id':'core.period', 'item_id':'operations.item'},
    'sector.service_metric': {'project_id':'core.project', 'period_id':'core.period'},
}


def inventory(state, company_id, catalogue):
    groups = cockpit.inventory(state, company_id, catalogue, GROUPS)
    checks = cockpit.relation_checks(state, company_id, REFERENCES)
    for group in groups:
        for register in group['registers']:
            if register['form'] in checks:
                register['relations'] = checks[register['form']]
    return groups


@router.get('/workspaces/{wid}/analysis-data-center')
def center(wid: str, response: Response, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space, role = c.indexed_read(conn, wid, user)
        state=json.loads(space['state']);company_id=space['company_id']
        response.headers['Cache-Control']='no-store'
        return {'scope':'authenticated_pilot_analysis_data_register','label':space['label'],'role':role,
                'revision':space['revision'],'years':cockpit.years(state,company_id),
                'groups':inventory(state,company_id,g.catalog()),'all_years':True,
                'normalized_v5_connected':False,'production_authorized':False,
                'adjustments_posted':False,'tax_filing_certified':False,
                'operational_metrics_recalculated':False}
