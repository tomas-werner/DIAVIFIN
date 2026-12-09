"""Read-only HTML rendered from the guarded RC03.1 calculation."""
from tools.v5_financial_view import CSS,esc,section
from tools.v5_project_cost_view import table
from backend import normalized_cost_price as cost


def render(c,company,login,scenario,periods,account_rules,**kwargs):
    report=cost.calculate(c,company,login,scenario,periods,account_rules,**kwargs)
    t=report['totals'];cards=''.join('<div class="metric">'+esc(label)+'<b>'+esc(t[k])+(' MAD' if t[k] is not None else '')+'</b></div>' for k,label in [('selected','Coûts sélectionnés'),('distributed','Coûts répartis'),('unassigned','Coûts non affectés')])
    sections=[]
    for pr in report['projects']:
        body='<p><strong>Coût retenu : '+esc(pr['total_selected_cost'])+' MAD</strong></p>'+table([dict(category=k,amount=v) for k,v in pr['categories'].items()],[('category','Nature du coût'),('amount','Montant MAD')])
        u=pr['unit_result']
        if u:
            body+='<h3>Ventilation unitaire</h3><p>Base : '+esc(u['basis'])+' · Dénominateur : '+esc(u['denominator'])+' · Coût par base : '+esc(u['cost_per_basis'])+' MAD · Source : '+esc(u['origin'])+'</p>'+table(u['units'],[('label','Bien / unité'),('weight','Poids'),('allocated_cost','Coût affecté MAD')])+('<p class="muted">Points à contrôler : '+esc(u['issues'])+'</p>' if u['issues'] else '')
        else:body+='<p class="muted">Base unitaire non renseignée.</p>'
        sections.append(('projet-'+str(pr['project_id']),'Projet '+str(pr['project_id']),body))
    sections.append(('sources','Traçabilité des coûts',table(report['allocations'],[('entry_id','Écriture'),('line_id','Ligne'),('account_code','Compte'),('category','Nature'),('project_id','Projet'),('cost_center_id','Centre'),('allocation_basis','Mode'),('amount','MAD')])))
    fields=[('line_id','Ligne'),('entry_id','Écriture'),('account_id','Compte ID'),('project_id','Projet'),('amount','Montant MAD')]
    sections.append(('controles','Montants à contrôler / non retenus',table(report['unassigned'],[('line_id','Ligne'),('category','Nature'),('amount','MAD')])+''.join('<h3>'+esc(k)+'</h3>'+table(rows,fields) for k,rows in report['excluded'].items())+'<p>Les montants des groupes d’exclusion ne sont pas un total de coût à ajouter : certains constituent des transferts ou des écritures de régularisation.</p>'))
    sections.append(('trace','Empreintes et limites','<p>Sources : '+esc(report['source_sha256'])+'</p><p>Paramétrage : '+esc(report['policy_sha256'])+'</p><p>Rapport : '+esc(report['sha256'])+'</p><p>Lecture seule. Registre immobilier courant, non historique. Valorisation des stocks non certifiée ; contrôles PostgreSQL et production non autorisés.</p>'))
    nav=''.join('<a href="#'+i+'">'+esc(label)+'</a>' for i,label,_ in sections)
    return '<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'"><title>DIAVIFIN RC03.1 | Coût analytique</title><style>'+CSS+'section,header,.metric{min-width:0;overflow-wrap:anywhere}.scroll{max-width:100%}.metrics{grid-template-columns:repeat(auto-fit,minmax(min(170px,100%),1fr))}</style></head><body><main><header><small>DIAVIFIN V5.0 RC03.1 · RECETTE LOCALE</small><h1>Coût de revient analytique</h1><p>Société '+esc(report['company_id'])+' · '+esc(report['start_date'])+' au '+esc(report['end_date'])+'</p></header><div class="notice">Simulation locale : coûts sélectionnés, non coût de revient exhaustif ni valorisation comptable certifiée. Aucune écriture générée.</div><div class="metrics">'+cards+'</div><nav aria-label="Rubriques">'+nav+'</nav>'+''.join(section(*s) for s in sections)+'<footer>Lecture seule · Sans réseau · Données de recette fictives.</footer></main></body></html>'
