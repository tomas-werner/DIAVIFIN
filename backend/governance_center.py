"""V5.1: documentary governance cockpit, read-only pilot registry.
Counts are workflow metadata, not risk measurements or legal compliance.
"""
import json
from fastapi import APIRouter, Depends, Response
from . import collaboration as c, grid_query as g, register_cockpit as cockpit

router = APIRouter(prefix='/api/collab', tags=['governance-center'])
GROUPS = (
    ('Administration et actionnariat', ('core.shareholder', 'core.director', 'core.participation',)),
    ('Juridique et conformité', ('legal.agreement', 'legal.compliance_obligation', 'legal.assembly', 'legal.litigation',)),
    ('Risques et contrôle interne', ('risk.register', 'risk.control', 'risk.control_test', 'risk.incident', 'risk.mitigation', 'risk.scorecard', 'risk.score_criterion',)),
)
STATUSES = cockpit.STATUSES


def inventory(state, company_id, catalogue):
    return cockpit.inventory(state, company_id, catalogue, GROUPS)


@router.get('/workspaces/{wid}/governance-center')
def center(wid: str, response: Response, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space, role = c.indexed_read(conn, wid, user)
        state = json.loads(space['state'])
        company_id = space['company_id']
        years = cockpit.years(state, company_id)
        response.headers['Cache-Control'] = 'no-store'
        return {'scope':'authenticated_pilot_governance','label':space['label'],'role':role,
                'revision':space['revision'],'years':years,'groups':inventory(state,company_id,g.catalog()),
                'all_years':True,'normalized_v5_connected':False,'production_authorized':False,
                'legal_compliance_certified':False,'risk_assessment_certified':False}
