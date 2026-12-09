"""Standalone static HTML rendering of a synthetic RC03.4 report."""
import json,sys
from html import escape
from pathlib import Path
from decimal import Decimal

def render(report):
    def e(x):return escape('Non calculable' if x is None else str(x),quote=True)
    def amt(x):return e(f'{Decimal(x):,.2f}'.replace(',',' ').replace('.',',')) if x is not None else e(None)
    names={'base':'Central','favorable':'Favorable','adverse':'Defavorable'}
    cards=[];details=[]
    for case in report['cases']:
        s=case['summary'];inv=case['investment'] or {}
        cards.append(f'<article><h2>{e(names[case["case"]])}</h2><p class="muted">Tresorerie finale</p><div class="big">{amt(s["cash_end"])} DH</div><dl><dt>CA</dt><dd>{amt(s["sales"])}</dd><dt>Resultat net</dt><dd>{amt(s["net"])}</dd><dt>Besoin maximal</dt><dd>{amt(s["peak_need"])}</dd><dt>VAN</dt><dd>{amt(inv.get("npv"))}</dd><dt>TRI mensuel (%)</dt><dd>{amt(inv.get("monthly_irr_pct"))}</dd><dt>Recuperation (mois)</dt><dd>{e(inv.get("payback_month_end"))}</dd></dl></article>')
        rows=[]
        for r in case['periods']:
            rows.append('<tr><td>'+e(r['end'])+'</td>'+''.join('<td>'+amt(r[k])+'</td>' for k in ('sales','net','bfr','cfo','cfi','cff','cash','debt','break_even_revenue_cash'))+'</tr>')
        details.append(f'<section><h2>{e(names[case["case"]])} - Detail mensuel</h2><div class="scroll"><table><thead><tr><th>Mois</th><th>CA</th><th>Resultat net</th><th>BFR</th><th>Flux exploitation</th><th>Investissement</th><th>Financement</th><th>Tresorerie</th><th>Dette</th><th>Seuil cash</th></tr></thead><tbody>'+''.join(rows)+'</tbody></table></div></section>')
    comps=[]
    for c in report['actual_budget_comparisons']:
        comps.append('<section><h2>Budget / realise (classes 6/7) - '+e(c['end_date'])+'</h2><p>Convention debit moins credit. Comparatif separe du modele de tresorerie.</p><div class="scroll"><table><thead><tr><th>Compte</th><th>Projet</th><th>Budget</th><th>Realise</th><th>Ecart</th></tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+e(x)+'</td>' for x in (r['account_code'],r['project_id'],r['budget'],r['actual'],r['delta']))+'</tr>' for r in c['rows'])+'</tbody></table></div></section>')
    return '''<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>DIAVIFIN | FP&amp;A RC03.4</title><style>*{box-sizing:border-box}body{margin:0;background:#f4f7fb;color:#172b45;font:15px system-ui,sans-serif}header{background:#173456;color:white;padding:24px}main{max-width:1200px;margin:auto;padding:20px}.muted{color:#55687b}h1{margin:0;font-size:24px}h2{font-size:17px;margin:0 0 12px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,240px),1fr));gap:14px}article,section{background:white;border:1px solid #dce5ef;border-radius:12px;padding:16px;min-width:0}section{margin-top:14px}.big{font-size:26px;font-weight:700;color:#173456}dl{display:grid;grid-template-columns:1fr auto;gap:8px;margin-bottom:0}dd{margin:0;text-align:right;font-variant-numeric:tabular-nums}.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:13px}td,th{padding:10px;border-bottom:1px solid #e4e9f0;text-align:right;white-space:nowrap}th{background:#e9f0f7}td:first-child,th:first-child{text-align:left}footer{color:#52677d;overflow-wrap:anywhere;padding:18px 0}p{line-height:1.5}@media(max-width:500px){main{padding:12px}header{padding:18px}}</style></head><body><header><h1>DIAVIFIN | FP&amp;A</h1><p>V5.0 RC03.4 - Recette fictive, lecture seule</p></header><main><p class="muted">Tous les montants sont en DH. Les donnees et les chocs sont fictifs. Aucun rapport certifie ni autorisation de production.</p><div class="grid">'''+''.join(cards)+'</div>'+''.join(details)+''.join(comps)+'<section><h2>Conventions</h2><p>Le seuil couvre les charges decaissables, hors impots, amortissements et interets. VAN sur flux FCFF a horizon fini, sans valeur terminale. TRI mensuel sur deux mois fictifs, non representatif d’un rendement annuel durable. Les projections n’integrent pas automatiquement les realisations.</p></section><footer>Empreinte du rapport : '+e(report['sha256'])+'</footer></main></body></html>'

if __name__=='__main__':
    report=json.loads(Path(sys.argv[1]).read_text(encoding='utf8'))
    Path(sys.argv[2]).write_text(render(report),encoding='utf8')
