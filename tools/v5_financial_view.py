"""Local HTML presentation of a replay-verified V5 annual draft. No DB or HTTP.
The output may contain confidential information; use only an authorized local path.
"""
import argparse
import html
import json
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import normalized_financial_package as pkg

LABELS = {'fixed_assets_net':'Immobilisations nettes','current_assets_ex_cash':'Actif circulant hors trésorerie','cash_assets':'Trésorerie actif','total_assets':'Total actif','equity_including_result':'Capitaux propres, résultat inclus','permanent_funding':'Financement permanent','current_liabilities_ex_cash':'Passif circulant hors trésorerie','cash_liabilities':'Trésorerie passif','total_liabilities':'Total passif','balance_gap':'Écart bilan','operating_income':'Produits d’exploitation','operating_expenses':'Charges d’exploitation','operating_result':'Résultat d’exploitation','financial_income':'Produits financiers','financial_expenses':'Charges financières','financial_result':'Résultat financier','current_result':'Résultat courant','noncurrent_income':'Produits non courants','noncurrent_expenses':'Charges non courantes','noncurrent_result':'Résultat non courant','pretax_result':'Résultat avant impôts','income_tax':'Impôt sur le résultat','net_result':'Résultat net','sales':'Chiffre d’affaires','trade_margin':'Marge commerciale','production':'Production','consumption':'Consommation','value_added':'Valeur ajoutée','gross_operating_surplus':'Excédent brut d’exploitation','caf':'Capacité d’autofinancement','autofinancement':'Autofinancement','distributions':'Distributions','operating_dotations':'Dotations d’exploitation','financial_dotations':'Dotations financières','noncurrent_dotations':'Dotations non courantes','operating_reversals':'Reprises d’exploitation','financial_reversals':'Reprises financières','noncurrent_reversals':'Reprises non courantes','disposal_nbv':'VNC des cessions','disposal_proceeds':'Produits de cession','account_code':'Compte','account_name':'Intitulé','opening':'Ouverture','closing':'Clôture','movement_in':'Entrées','movement_out':'Sorties','status':'Statut','section':'Rubrique','closing_gap':'Écart de clôture','movement_in_gap':'Écart entrées','movement_out_gap':'Écart sorties','document_id':'Pièce','opening_debit':'Débit ouverture','opening_credit':'Crédit ouverture','movement_debit':'Débit mouvements','movement_credit':'Crédit mouvements','closing_debit':'Débit clôture','closing_credit':'Crédit clôture','amount':'Montant','accounts':'Comptes','reconciled':'Rapprochés','code':'Code','detail':'Motif','text':'Note','FP':'Financement permanent','AI':'Actif immobilisé','FRF':'Fonds de roulement fonctionnel','AC':'Actif circulant','PC':'Passif circulant','BFG':'Besoin de financement global','TA':'Trésorerie actif','TP':'Trésorerie passif','TN':'Trésorerie nette'}

def esc(value):
    if value is None: return '—'
    if isinstance(value, (list, dict)): value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    if isinstance(value, bool): value = 'Oui' if value else 'Non'
    return html.escape(str(value), quote=True)

def label(key): return esc(LABELS.get(key,key.replace('_',' ').capitalize()))

def pairs(data):
    return '<table class="pairs"><tbody>'+''.join('<tr><th scope="row">'+label(k)+'</th><td>'+esc(v)+'</td></tr>' for k,v in data.items())+'</tbody></table>'

def grid(rows, keys=None):
    if not rows:return '<p class="muted">Aucune ligne fournie.</p>'
    keys=keys or list(dict.fromkeys(k for r in rows for k in r))
    return '<div class="scroll"><table><thead><tr>'+''.join('<th scope="col">'+label(k)+'</th>' for k in keys)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+esc(r.get(k))+'</td>' for k in keys)+'</tr>' for r in rows)+'</tbody></table></div>'

def funding_view(fund):
    if fund is None:return '<p class="notice">Comparatif et flux documentés absents : tableau non calculé.</p>'
    return pairs({k:v for k,v in fund.items() if k not in ('flows','net_variations')})+'<h3>Flux documentés</h3>'+grid(fund['flows'])+'<h3>Variations nettes</h3>'+grid(fund['net_variations']['rows'])+'<details><summary>Provenance du comparatif</summary>'+pairs({k:v for k,v in fund['net_variations'].items() if k!='rows'})+'</details>'

def section(ident,title,body):return '<section id="'+ident+'"><h2>'+esc(title)+'</h2>'+body+'</section>'

CSS='''*{box-sizing:border-box}html{scroll-behavior:smooth;color-scheme:light dark}body{margin:0;background:#f2f5f8;color:#182b3b;font:15px/1.5 system-ui,sans-serif}main{max-width:1180px;margin:auto;padding:20px}header{background:#163b50;color:white;padding:25px;border-radius:12px}h1{font-size:clamp(23px,4vw,36px);margin:7px 0}h2{font-size:21px;margin:0 0 15px}h3{font-size:16px;margin:19px 0 8px}p{margin:8px 0}.notice{font-weight:650;color:#9b3414;background:#fff2df;padding:14px;border:1px solid #edc69f;border-radius:8px;margin:14px 0}nav{display:flex;flex-wrap:wrap;gap:10px;padding:12px 0}nav a{color:#087b79;text-decoration:none;padding:7px 10px;border:1px solid #b9d1d4;border-radius:6px}section{border:1px solid #d5e0e8;background:white;padding:19px;border-radius:10px;margin:12px 0;scroll-margin:10px}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:12px 0}.metric{border:1px solid #d5e0e8;background:white;padding:15px;border-radius:8px}.metric b{font-size:21px;display:block;font-variant-numeric:tabular-nums}.muted{color:#566a79}.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}th,td{border-bottom:1px solid #d5e0e8;padding:8px;text-align:left;overflow-wrap:anywhere;vertical-align:top}thead th{background:#e8eff4}table.pairs th{width:53%}table.pairs td{text-align:right}details{margin-top:12px}summary{cursor:pointer;font-weight:600}footer{font-size:12px;color:#566a79;margin:20px 0}@media(prefers-color-scheme:dark){body{background:#10202c;color:#e5edf3}section,.metric{background:#192d3d;border-color:#435563}th,td{border-color:#435563}thead th{background:#243d50}.muted,footer{color:#afc0cf}nav a{color:#6ed4ce}.notice{background:#382a1b;color:#ffc38d;border-color:#805638}}@media print{body{background:white;color:black}header,section,.metric{background:white;color:black;border:1px solid #999}nav{display:none}section{break-inside:avoid}thead{display:table-header-group}.scroll{overflow:visible}}'''

def render(bundle, request, sources, parent=None):
    # Reject even correctly re-sealed forged values; replay all engines.
    pkg.verify(bundle,request,sources,parent)
    r=bundle['reports'];s=r['statements'];e=r['etic'];c=r['caf'];fund=r['funding'];prev=r['previous']
    metrics=[('Chiffre d’affaires',s['cpc']['sales']),('Résultat net',s['cpc']['net_result']),('CAF',c['caf']),('Trésorerie nette',s['financial_masses']['TN'])]
    sections=[('bilan','Bilan',pairs(s['bilan'])),('cpc','Compte de produits et charges (CPC)',pairs(s['cpc'])),('esg','État des soldes de gestion (ESG)',pairs(s['esg'])),('masses','Masses financières',pairs(s['financial_masses'])),('caf','Capacité d’autofinancement',pairs({k:v for k,v in c.items() if k in LABELS})+'<details><summary>Traçabilité des classifications</summary>'+grid(c.get('classification_trace',[]))+'</details>'),('financement','Tableau de financement', funding_view(fund)),('etic','ETIC — annexes de travail','<h3>Sections</h3>'+grid(e['sections'])+'<h3>Comptes et écarts</h3>'+grid(e['rows'],['section','account_code','opening','movement_in','movement_out','closing','closing_gap','movement_in_gap','movement_out_gap','document_id','status'])+'<details><summary>Déclarations détaillées</summary>'+grid(e['rows'])+'</details><h3>Notes</h3>'+grid(e['notes'])+'<h3>Garanties sélectionnées</h3>'+pairs(e['guarantees']['selected_totals'])+grid(e['guarantees']['rows'])+'<h3>Autres engagements déclarés</h3>'+pairs(e['other_commitments']['declared_totals'])+grid(e['other_commitments']['rows'])+'<p class="muted">Exhaustivité et historique non certifiés.</p><h3>Pièces référencées</h3>'+grid(e['documents'])),('comparatif','Exercice comparatif', '<p class="muted">Non fourni.</p>' if prev is None else '<h3>Bilan</h3>'+pairs(prev['statements']['bilan'])+'<h3>CPC</h3>'+pairs(prev['statements']['cpc'])+'<h3>CAF</h3>'+pairs({k:v for k,v in prev['caf'].items() if k in LABELS})),('comptes','Traçabilité par compte',grid(s['account_trace'],['account_code','account_name','bucket','opening_debit','opening_credit','movement_debit','movement_credit','closing_debit','closing_credit','amount','rule_id','rule_version'])),('ecarts','Blocages avant publication',grid(bundle['blockers'],['code','detail'])),('preuve','Provenance et version',pairs({k:bundle[k] for k in ('contract','company_id','fiscal_year_id','cutoff','revision','currency','mapping_version','closure_request_id','result_request_id','annual_source_sha256','request_sha256','source_input_sha256','previous_package_sha256','package_sha256','published','production_authorized','integrity_note')}))]
    nav=''.join('<a href="#'+i+'">'+esc(t)+'</a>' for i,t,_ in sections)
    cards=''.join('<div class="metric">'+esc(k)+'<b>'+esc(v)+' MAD</b></div>' for k,v in metrics)
    return '<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'"><title>DIAVIFIN | Dossier financier V5</title><style>'+CSS+'</style></head><body><main><header><small>DIAVIFIN V5 • ESPACE DE RECETTE LOCAL</small><h1>Dossier financier annuel</h1><p>Société '+esc(bundle['company_id'])+' · Exercice '+esc(bundle['fiscal_year_id'])+' · Révision '+esc(bundle['revision'])+' · Arrêté au '+esc(bundle['cutoff'])+'</p></header><div class="notice">Brouillon de recette — non publié, non certifié CGNC, production non autorisée. Données à traiter comme confidentielles. Recalcul local et empreintes vérifiés ; aucune preuve de stockage ou d’approbation.</div><div class="metrics">'+cards+'</div><nav aria-label="Rubriques">'+nav+'</nav>'+''.join(section(*x) for x in sections)+'<footer>Lecture seule, sans réseau ni appel SQL. Montants en MAD. Références et statuts issus des moteurs V5. Imprimer via le navigateur si nécessaire.</footer></main></body></html>'

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--recipe-only',action='store_true',required=True);p.add_argument('--request',type=Path,required=True);p.add_argument('--sources',type=Path,required=True);p.add_argument('--bundle',type=Path);p.add_argument('--parent',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    try:
        req=pkg.read_json(a.request);src=pkg.read_json(a.sources);parent=pkg.read_json(a.parent) if a.parent else None
        b=pkg.read_json(a.bundle) if a.bundle else pkg.build(req,src,parent)
        content=render(b,req,src,parent)
        # Never overwrite and restrict permissions for confidential local exports.
        import os
        fd=os.open(a.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w',encoding='utf-8') as f:f.write(content)
        print(json.dumps({'status':'draft_html_written','package_sha256':b['package_sha256'],'published':False,'production_authorized':False}));return 0
    except (ValueError,TypeError,KeyError,ArithmeticError,OSError):
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False}));return 2
if __name__=='__main__':raise SystemExit(main())
