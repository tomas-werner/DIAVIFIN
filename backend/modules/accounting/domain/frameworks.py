"""Catalogue of documented accounting frameworks, not a legal applicability engine.
Only general CGNC and the existing PCSI profiles share the current analytical engine.
Specialised profiles are recorded without claiming to implement their charts or statements.
"""
CNC_URL = 'https://www.finances.gov.ma/fr/Nos-metiers/Pages/cnc-normes.aspx'
FRAMEWORKS = (
    ('CGNC', 'CGNC - modele general', 'general', True, 'CGNC, tomes I et II'),
    ('CGNC_SIMPLIFIED', 'CGNC - modele simplifie', 'general', True, 'CGNC; conditions d eligibilite a documenter'),
    ('PCSI_LEGACY', 'Immobilier - PCSI anterieur', 'sectoral', True, 'Avis CNC 3 et versions anterieures'),
    ('PCSI_2025', 'Immobilier - PCSI actualise', 'sectoral', True, 'Avis CNC 20 et 21'),
    ('PCEC', 'Etablissements de credit - PCEC', 'sectoral', False, 'Avis CNC 18'),
    ('PCA', 'Assurances - PCA', 'sectoral', False, 'Avis CNC 17'),
    ('OPCI', 'Organismes de placement collectif immobilier', 'sectoral', False, 'Avis CNC 16'),
    ('OPCVM', 'Organismes de placement collectif en valeurs mobilieres', 'sectoral', False, 'Plan comptable OPCVM'),
    ('OPCC', 'Organismes de placement collectif en capital', 'sectoral', False, 'Plan comptable OPCC'),
    ('FPCT', 'Titrisation et certificats de sukuk', 'sectoral', False, 'Avis CNC 22'),
    ('COOPERATIVE', 'Cooperatives', 'sectoral', False, 'Plan comptable des cooperatives'),
    ('ASSOCIATION', 'Associations et organismes sans but lucratif', 'sectoral', False, 'Avis CNC 23'),
    ('AGRICULTURE', 'Secteur agricole', 'sectoral', False, 'Avis CNC 7'),
    ('MICROCREDIT', 'Micro-credit', 'sectoral', False, 'Plan comptable des associations de micro-credit'),
    ('FOOTBALL', 'Societes sportives de football', 'sectoral', False, 'Avis CNC 19'),
    ('COPROPRIETE', 'Syndicats de coproprietaires', 'sectoral', False, 'Avis CNC 25'),
    ('OTHER', 'Autre referentiel documente', 'custom', False, 'Source officielle a renseigner'),
)
BY_CODE={code: {'code':code,'label':label,'family':family,'analytical_compatible':compatible,'reference':ref,'url':CNC_URL} for code,label,family,compatible,ref in FRAMEWORKS}
DEFAULT='CGNC'

def catalogue():
    return list(BY_CODE.values())

def compatible(code):
    return bool(BY_CODE.get(code,{}).get('analytical_compatible'))
