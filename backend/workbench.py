"""RC04.5: metadata-only workbench. Permissions stay on existing endpoints."""
import hashlib
import json
from fastapi import APIRouter, Depends, Response
from . import collaboration as c, remote_grid as grid, grid_query as g

router = APIRouter(prefix='/api/collab', tags=['workbench'])
# All destinations are explicitly registered workspace routes, never user URLs.
GROUPS = (
    ('general', 'Général', ('01','14','16','20'), (
        ('integration-center','Interconnexion des modules'),('form-center','Centre des formulaires'),('team','Travail collaboratif'),
        ('reporting-center','Reporting, consolidation et collaboration'),
        ('governance-center','Gouvernance, juridique et risques'),
        ('vault','Coffre documentaire'),('import-center','Imports et contrôles'),
        ('sage-intake','Import Sage'),('sage-exchange','Échanges Sage'),('cycle-trace','Traçabilité des cycles'))),
    ('accounting','Comptabilité', ('02','03','09'), (
        ('accounting-center','Poste comptable'),('accounting-ledger','Saisie, journal et grand livre'),
        ('accounting-reference','Référentiels comptables'),('accounting-review','Contrôles comptables'),
        ('accounting-proposals','Propositions comptables'),('statement-builder','États financiers'),
        ('asset-register','Immobilisations'),('closing-review','Contrôles de clôture'),
        ('closing-operations','Opérations de clôture'),('annual-close','Clôture annuelle'),('year-end-operations','Fin d’exercice'))),
    ('commerce','Commerce et trésorerie', ('04','05','07','10'), (
        ('commercial-center','Poste commerce et trésorerie'),('business-cycle','Factures et règlements'),
        ('matching','Lettrage et rapprochements'),('operations-center','Achats, stocks et financements'))),
    ('management','Contrôle de gestion', ('06','11','12','19'), (
        ('management-center','Poste contrôle de gestion'),('analytic-budget','Budget analytique'),('real-estate','Registre immobilier'),
        ('analysis-data-center','Qualité des données métier'))),
    ('finance','Finance et FP&A', ('03','08','15','16','17','18'), (
        ('finance-center','Poste analyse financière et FP&A'),('financial-analysis','Ratios financiers'),
        ('financial-diagnostic','Diagnostic financier'),('financial-scoring','Scoring interne'),
        ('fpa-review','Scénarios FP&A'),('valuation-review','Valorisation DCF'),
        ('funding-table','Tableau de financement'),('financial-automation','Automatisation financière'))),
    ('tax','Fiscalité et conformité', ('13','14','16'), (
        ('tax-calendar','Calendrier fiscal'),('fiscal-risk','Risques fiscaux'),
        ('income-tax','Revue IS'),('withholding-review','Retenues à la source'),('etic-review','ETIC et annexes'))),
)

@router.get('/workspaces/{wid}/workbench')
def workbench(wid: str, response: Response, user=Depends(c.require_user)):
    # schema() uses indexed_read and the current full-read + write-policy guards.
    # Avoid returning full rows, field definitions, identities or secret tokens.
    schema = grid.schema(wid, user)
    response.headers['Cache-Control'] = 'no-store'
    key = hashlib.sha256(json.dumps([user['id'], wid, schema['company_id']], separators=(',', ':')).encode()).hexdigest()
    standard = {f['code'] for f in g.catalog()['forms']}
    return {
        'scope':'authenticated_pilot_workbench','label':schema['label'],'role':schema['role'],
        'revision':schema['workspace_revision'],'preference_scope':key,
        'years':schema['years'],'families':g.catalog()['families'],
        'groups':[{'id':code,'label':label,'families':families} for code,label,families,_ in GROUPS],
        'windows':[{'id':path,'label':title,'group':code} for code,_,_,windows in GROUPS for path,title in windows],
        'forms':[{'code':f['code'],'label':f['label'],'family':f['family'],
                  'standard':f['code'] in standard,'requires_year':f['company'] and not f['permanent'],
                  'can_create':f['can_create'],'can_edit':f['can_edit']} for f in schema['forms']],
        'preferences_storage':'browser_local_only','production_authorized':False,
        'normalized_v5_connected':False,
    }
