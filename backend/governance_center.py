"""V5.1: documentary governance cockpit, read-only pilot registry.
Counts are workflow metadata, not risk measurements or legal compliance.
"""
import json
from collections import Counter
from fastapi import APIRouter, Depends, Response
from . import collaboration as c, grid_query as g

router = APIRouter(prefix='/api/collab', tags=['governance-center'])
GROUPS = (
    ('Administration et actionnariat', ('core.shareholder', 'core.director', 'core.participation',)),
    ('Juridique et conformité', ('legal.agreement', 'legal.compliance_obligation', 'legal.assembly', 'legal.litigation',)),
    ('Risques et contrôle interne', ('risk.register', 'risk.control', 'risk.control_test', 'risk.incident', 'risk.mitigation', 'risk.scorecard', 'risk.score_criterion',)),
)
STATUSES = ('draft','submitted','reviewed','approved','other')


def inventory(state, company_id, catalogue):
    forms = {f['code']:f for f in catalogue['forms']}
    codes = {code for _,members in GROUPS for code in members}
    counts = {code:Counter() for code in codes}
    for code in codes:
        for row in state['rows'].get(code, ()):
            if not company_id or row.get('company') != company_id or row.get('deleted'):
                continue
            status = row.get('status')
            counts[code][status if status in STATUSES[:-1] else 'other'] += 1
    return [{'label':label,'registers':[
        {'form':code,'label':forms[code]['label'],
         'requires_year':bool(forms[code].get('company')) and code not in c.PERMANENT_FORMS,
         'count':sum(counts[code].values()),
         'statuses':{status:counts[code][status] for status in STATUSES}}
        for code in members]} for label,members in GROUPS]


@router.get('/workspaces/{wid}/governance-center')
def center(wid: str, response: Response, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space, role = c.indexed_read(conn, wid, user)
        state = json.loads(space['state'])
        company_id = space['company_id']
        years = [{'id':r['id'],'label':str(r['values'].get('label') or r['id'])}
                 for r in state['rows'].get('core.fiscal_year', ())
                 if company_id and r.get('company') == company_id and not r.get('deleted')]
        response.headers['Cache-Control'] = 'no-store'
        return {'scope':'authenticated_pilot_governance','label':space['label'],'role':role,
                'revision':space['revision'],'years':years,'groups':inventory(state,company_id,g.catalog()),
                'all_years':True,'normalized_v5_connected':False,'production_authorized':False,
                'legal_compliance_certified':False,'risk_assessment_certified':False}
