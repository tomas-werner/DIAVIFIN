"""Generate the V5 acceptance checklist, not an automatic production authorization.
The task descriptions and proposed owners are planning decisions, not evidence.
The reference counts are obtained from the current source, not historical reports.
"""
import argparse
import html
import json
from pathlib import Path
from run_recipe import JS, PY, UI
from tools.recipe_postgres_rc301 import PROFILES
from tools.v5_preflight import inventory

ROOT = Path(__file__).resolve().parents[1]
# IDs remain stable across revisions. All items are mandatory unless the scope
# committee formally changes and versions the specification before acceptance.
PHASES = [
 ('A', 'Cadrage et version de référence', [
  ('01','Figer le périmètre V5.0','Direction + Finance','Liste validée des modules, 115 formulaires standards, profils, langues et intégrations; distinguer consultation, saisie et validation.'),
  ('02','Figer le dépôt et la configuration','IT','Commit Git complet, manifeste SHA256 vérifié, dépendances verrouillées; aucun secret ni donnée privée dans Git.'),
  ('03','Définir les critères de réception','Direction + IT','Seuils de performance, RPO/RTO, volumétrie, matrice des rôles et scénarios positifs/négatifs approuvés.'),
  ('04','Créer les environnements isolés','IT','Développement, recette, préproduction et production séparés; accès, sauvegardes et données synthétiques de recette vérifiés.')]),
 ('B', 'Neon et intégrité SQL', [
  ('01','Diagnostiquer la branche Neon','IT/DBA','Identifier le modèle réellement installé; enregistrer version PostgreSQL, branche et rôle sans secrets.'),
  ('02','Installer le schéma normalisé complet en recette','IT/DBA','Ordre des migrations officielles respecté sur une cible isolée; aucune base pilote écrasée.'),
  ('03','Comparer le schéma physique au contrat','IT/DBA','Diagnostic V5 : toutes les tables, colonnes, types, clés et vues attendues présentes; zéro différence bloquante et revue des extras.'),
  ('04','Aligner les métadonnées et vues SQL','IT/DBA','Les 115 définitions et 1 645 champs correspondent au catalogue; les 8 définitions ajoutées restent protégées tant que les services ne sont pas validés.'),
  ('05','Vérifier contraintes et performances SQL','IT/DBA','FK validées, unicité, contraintes CHECK et domaines, fonctions, triggers, règles de suppression et plans EXPLAIN sous charge; écarts résolus.'),
  ('06','Vérifier les droits physiques et RLS','IT/Sécurité','Tests avec les véritables rôles de service, y compris tentatives intersociétés et accès interdit; aucun droit excessif.')]),
 ('C', 'Identités, accès et préférences', [
  ('01','Remapper les sociétés et utilisateurs','IT + RH/Finance','Correspondances explicites et signées; zéro compte actif non traité; identités, rôles et sociétés vérifiés sans recopier de mots de passe.'),
  ('02','Appliquer les droits fins','IT/Sécurité','Matrice société, exercice, module, formulaire, action et champs; tests de refus et comptes désactivés.'),
  ('03','Persister les vues dans PostgreSQL','Développement','Utiliser configuration.form_preference avec identité authentifiée, audit et contrôle de concurrence; restauration après reconnexion et sur deux appareils.'),
  ('04','Finaliser authentification et workflows','IT + Finance','MFA, sessions, révocation, délégations, séparation des tâches, circuits de validation et refus de l’auto-approbation testés.')]),
 ('D', 'Moteur normalisé et interfaces', [
  ('01','Définir le contrat de chaque formulaire','Développement + Finance','Matrice des 115 formulaires renseignée : API, table, opérations permises, règles et preuve de recette; aucune route générique ne contourne un service spécialisé.'),
  ('02','Connecter les lectures aux tables normalisées','Développement','Chaque formulaire standard affiche les données PostgreSQL autorisées avec pagination, tri, filtres et relations correctes.'),
  ('03','Connecter les opérations de saisie autorisées','Développement','Créations, modifications, archivages et opérations en lot transactionnels; champs non modifiables protégés.'),
  ('04','Finaliser le moteur comptable normalisé','Développement + Comptabilité','Écritures équilibrées, contreparties, numérotation, corrections, contrepassations, arrêtés et validations; montants exacts, audit et droits.'),
  ('05','Contrôler concurrence et idempotence','Développement','Versions périmées, doublons, reprises après erreur et rollback testés; aucune écriture partielle ni écrasement silencieux.'),
  ('06','Uniformiser les interfaces et exports','Développement + Utilisateurs','Grilles, maître-détail, rapprochements, tableaux croisés et exports cohérents; FR/EN/AR, modes clair/sombre et responsive testés.')]),
 ('E', 'Migration et source de vérité', [
  ('01','Inventorier et geler les sources','IT + Finance','Copie autorisée, chiffrée, restaurable et scellée; inventaire par dossier, formulaire, statut, pièce et historique.'),
  ('02','Reprendre les données et relations','Développement + DBA','Migration dans l’ordre des dépendances; remappage explicite; reprise idempotente et liste des exclusions justifiées.'),
  ('03','Reprendre preuves, documents et historiques','IT + Finance','Conservation des fichiers, empreintes, historiques, droits et validations historiques justifiés; aucune approbation synthétique transférée.'),
  ('04','Rapprocher les données migrées','Finance + DBA','Comptages, clés, montants, soldes, statuts et pièces concordants; zéro écart inexpliqué; exclusions conservées et acceptées.'),
  ('05','Répéter la migration en préproduction','IT + Finance','Répétition intégrale chronométrée sur copie autorisée; résultats réconciliés, plan de gel et reprise des deltas.'),
  ('06','Préparer la bascule à source unique','IT','PostgreSQL normalisé devient maître après accord; empêcher les doubles écritures; retour arrière avec traitement des écritures post-bascule testé.')]),
 ('F', 'Intégrations réelles', [
  ('01','Valider Neon','IT/DBA','TLS vérifié, pool, rôle minimal, branche de recette, quotas, sauvegarde/restauration et supervision contrôlés.'),
  ('02','Valider Cloudinary','IT','Stockage privé/chiffré selon le contrat, contrôle des empreintes, lecture autorisée, retrait et récupération testés.'),
  ('03','Valider la synchronisation Sage','Comptabilité + IT','Édition et interface supportées, aller-retour sur bac à sable, idempotence, conflits et rapprochement comptable validés.'),
  ('04','Valider Power BI Desktop et Service','Finance/BI','Actualisation réelle, modèle, RLS, concordance des chiffres, absence de fuite intersociétés.'),
  ('05','Valider Avialux et autres interfaces retenues','Direction + IT','Périmètre contractuel confirmé; échanges, erreurs, correspondances et sécurité validés; si hors périmètre, décision écrite et versionnée.')]),
 ('G', 'Recette métier et utilisateurs', [
  ('01','Valider CGNC et états financiers','Comptabilité + Finance','Grand livre, balance, bilan, CPC, états complémentaires, clôture et contreparties rapprochés avec preuves approuvées.'),
  ('02','Valider achats, ventes et trésorerie','Finance + Opérations','Cycle facture, échéance, règlement, avances, banque et rapprochement vérifié de bout en bout.'),
  ('03','Valider fiscalité et conformité','Responsable fiscal/juridique','Règles marocaines applicables à la date et au secteur, contrôles et échéances vérifiés; déclarations autorisées par les responsables.'),
  ('04','Valider les analyses et le pilotage','Contrôle de gestion + Finance','Budgets, coûts, FP&A, risques, stratégie, valorisation et reporting concordants; scénarios et formules validés.'),
  ('05','Recetter sur plusieurs secteurs','Finance + Utilisateurs','Dossier MPI autorisé et au moins un dossier d’un autre secteur; 115 formulaires couverts par des tests applicables, y compris refus et erreurs.'),
  ('06','Former et obtenir l’acceptation','Responsables métier','Parcours réels des analystes, responsables, comptables et direction; guides, support et PV de recette signés.')]),
 ('H', 'Recette technique, sécurité et exploitation', [
  ('01','Exécuter toute la chaîne de réception','IT/QA','Tous les scripts locaux, parcours navigateur réseau et profils PostgreSQL physiques sur le même commit/manifeste; rapport final_reception fusionné sans omission non justifiée.'),
  ('02','Auditer la sécurité','Sécurité/IT','Audit indépendant, dépendances, chiffrement, secrets, contrôle des accès et protection des données; zéro vulnérabilité critique ou élevée non résolue.'),
  ('03','Tester la charge et la robustesse','IT/QA','Volumes et utilisateurs simultanés approuvés; temps de réponse et erreurs sous les seuils validés, pertes de connexion et reprise testées.'),
  ('04','Tester sauvegarde et restauration','IT/DBA','Restauration complète PostgreSQL + pièces sur environnement isolé; RPO/RTO et contrôle d’intégrité démontrés.'),
  ('05','Préparer l’exploitation','IT','HTTPS, domaine, supervision, alertes, sauvegardes, runbook, renouvellement secrets et responsables d’astreinte/support documentés.')]),
 ('I', 'Autorisation et mise en service V5.0', [
  ('01','Clôturer les écarts','Direction + QA','Toutes les exigences obligatoires et 115 formulaires applicables validés; zéro anomalie critique ou majeure ouverte; preuves rattachées au candidat final.'),
  ('02','Signer le GO de mise en production','Direction + IT + Finance','PV signé, commit/manifeste exact, migration et fenêtre de bascule autorisées; pas de GO automatique par la checklist.'),
  ('03','Exécuter la bascule contrôlée','IT/DBA','Gel des écritures, sauvegarde vérifiée, migration et contrôle d’accès; aucun double maître.'),
  ('04','Vérifier après mise en service','IT + Finance','Rapprochement post-bascule, tests de parcours essentiels, supervision et critères de retour arrière validés.'),
  ('05','Clôturer et maintenir la V5.0','Direction + IT','PV post-bascule, archive finale correspondant au commit validé, transfert au support et plan de correctifs.')])]


def plan():
    ref = inventory()['reference']
    phases = []
    for key, title, tasks in PHASES:
        phases.append({'id': key, 'name': title, 'tasks': [
            {'id': 'V5-'+key+n, 'task': t, 'owner_proposed': owner, 'criterion': proof,
             'status': 'remaining', 'evidence': '', 'mandatory': True} for n,t,owner,proof in tasks]})
    return {'contract': 'diavifin.v5.acceptance-plan.v1', 'current_build': '4.0-rc22', 'target': '5.0',
            'reference': ref, 'planned_recipes': {'local_linux':len(JS+PY), 'browser_including_network':len(UI)+1,'postgresql_profiles':len(PROFILES)},
            'tasks_total': sum(len(p['tasks']) for p in phases), 'phases': phases,
            'production_authorized': False,
            'note':'Plan de réception proposé, pas une attestation. 100 % signifie exigences du périmètre validées, pas absence garantie de tout bug. Les validations manuelles ne remplacent ni les preuves ni le PV de GO.'}


def markdown(p):
    lines=['# DIAVIFIN — Checklist de clôture V5.0', '', '**Candidat actuel : V4.0 RC22. NO-GO.**', '', p['note'], '',
           f"Référence structurelle : {p['reference']['forms']} formulaires, {p['reference']['form_fields']} champs, {p['reference']['tables']} tables, {p['reference']['foreign_keys']} relations.",
           f"Plan de recette au moment de la génération (Linux) : {p['planned_recipes']['local_linux']} scripts locaux, {p['planned_recipes']['browser_including_network']} parcours navigateur, {p['planned_recipes']['postgresql_profiles']} profils PostgreSQL. Recalculer sur le candidat final.", '',
           'Chaque case nécessite une preuve vérifiable et un responsable identifié. Les responsables ci-dessous sont proposés et les seuils restent à approuver.', '']
    for ph in p['phases']:
        lines += ['## '+ph['id']+' — '+ph['name'], '']
        for t in ph['tasks']:
            lines += [f"- [ ] **{t['id']} — {t['task']}** ({t['owner_proposed']})", '  - Critère : '+t['criterion']]
        lines.append('')
    lines += ['## Règle de décision', '', 'Aucun passage en production avec une porte non validée. Le moteur `tools.final_reception` reste la preuve technique de référence. Les tests synthétiques ne certifient pas Neon ni les données métier. Le GO et la clôture post-bascule doivent être signés indépendamment. Les validations antérieures doivent être réexaminées si le code, la configuration ou le périmètre changent.', '']
    return '\n'.join(lines)


def page(p):
    # Static checklist usable even if JavaScript/storage is blocked. Local checks
    # are progress notes, not signed proof. No network or data collection.
    sections = []
    for phase in p['phases']:
        tasks = []
        for t in phase['tasks']:
            e = html.escape
            tid = e(t['id'])
            tasks.append(f'<article><label class="item"><input type="checkbox" data-id="{tid}"><span><small>{tid} · {e(t["owner_proposed"])}</small><strong>{e(t["task"])}</strong><span class="criterion">{e(t["criterion"])}</span></span></label><label class="proof">Référence de preuve (rapport, PV, commit)<input type="text" data-proof="{tid}" maxlength="300" placeholder="À renseigner sans secret ni donnée métier"></label></article>')
        sections.append(f'<section><h2>{html.escape(phase["id"])} — {html.escape(phase["name"])}</h2><p class="muted">{len(phase["tasks"])} critères</p>'+''.join(tasks)+'</section>')
    return '''<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>DIAVIFIN | Checklist V5.0</title><style>
:root{color-scheme:light dark;--bg:#f4f7f9;--panel:#fff;--text:#152a38;--muted:#526779;--line:#dce5eb;--accent:#087f75}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 system-ui,sans-serif}main{max-width:980px;margin:auto;padding:24px}header{padding:24px;background:#103546;color:#fff;border-radius:14px}h1{font-size:clamp(23px,4vw,36px);line-height:1.15;margin:0 0 12px}h2{font-size:21px;margin:0 0 4px}p{margin:6px 0 12px}.muted,small{color:var(--muted)}header small{color:#d5e9ef}section{padding:20px;margin-top:16px;border:1px solid var(--line);border-radius:12px;background:var(--panel)}article{border-top:1px solid var(--line);padding:16px 0}.item{display:flex;gap:12px;align-items:flex-start;cursor:pointer}.item input{margin-top:5px;width:19px;height:19px;accent-color:var(--accent);flex:none}.item strong,.criterion,small{display:block}.criterion{margin-top:4px}.proof{margin:10px 0 0 31px;display:block;font-size:12px;color:var(--muted)}.proof input{width:100%;margin-top:5px;border:1px solid var(--line);border-radius:6px;padding:9px;color:var(--text);background:var(--bg);font:inherit}.toolbar{background:var(--panel);border:1px solid var(--line);padding:14px;border-radius:12px;margin:16px 0;display:grid;gap:10px;position:sticky;top:0;z-index:2}progress{width:100%;height:12px;accent-color:var(--accent)}button{border:1px solid var(--line);border-radius:7px;background:var(--panel);color:var(--text);padding:9px 13px;cursor:pointer;font:inherit}button.primary{background:var(--accent);color:white;border-color:var(--accent)}.actions{display:flex;flex-wrap:wrap;gap:8px}.warning{font-weight:600}footer{margin:24px 0;color:var(--muted)}@media(prefers-color-scheme:dark){:root{--bg:#101820;--panel:#1b2832;--text:#e8f1f5;--muted:#b1c2ce;--line:#3a4a56;--accent:#0f8278}}@media print{main{padding:0}.toolbar{position:static}.actions{display:none}section{break-inside:avoid}header{background:white;color:black;border:1px solid #bbb}.proof input{border:0;border-bottom:1px solid #aaa}}
</style></head><body><main><header><small>DIAVIFIN • PLAN DE RECEPTION</small><h1>Objectif V5.0 : prêt à utiliser</h1><p>Candidat actuel : RC22 • NO-GO tant que la recette et les autorisations sont incomplètes.</p><p>''' + str(p['tasks_total']) + ''' critères de clôture, 115 formulaires standards.</p></header><div class="toolbar"><strong id="progressText">0 / '''+str(p['tasks_total'])+''' tâches cochées</strong><progress id="progress" value="0" max="'''+str(p['tasks_total'])+'''"></progress><p id="status" class="muted" aria-live="polite">Suivi local uniquement. Les cases ne constituent pas une autorisation.</p><div class="actions"><button class="primary" id="export" type="button">Exporter le suivi JSON</button><button type="button" id="print">Imprimer</button><button type="button" id="reset">Réinitialiser</button></div></div>'''+''.join(sections)+'''<footer>Les responsabilités et seuils doivent être confirmés. Un rapport et une validation indépendante sont requis pour chaque tâche. La progression manuelle ne certifie pas la disponibilité en production.</footer></main><script>
(()=>{'use strict';const key='diavifin-v5-acceptance-checklist-v1';const checks=Array.from(document.querySelectorAll('[data-id]')),proofs=Array.from(document.querySelectorAll('[data-proof]'));const status=document.getElementById('status');let storage=true;let saved={};try{saved=JSON.parse(localStorage.getItem(key)||'{}')||{}}catch(e){storage=false}for(const c of checks)c.checked=saved[c.dataset.id]?.checked===true;for(const p of proofs){const s=saved[p.dataset.proof]?.evidence;if(typeof s==='string')p.value=s.slice(0,300)}function snapshot(){return Object.fromEntries(checks.map((c,i)=>[c.dataset.id,{checked:c.checked,evidence:proofs[i].value.trim()}]))}function refresh(save){const s=snapshot(),rows=Object.values(s),n=rows.filter(x=>x.checked).length,withEvidence=rows.filter(x=>x.checked&&x.evidence).length;document.getElementById('progress').value=n;document.getElementById('progressText').textContent=`${n} / ${checks.length} tâches cochées · ${withEvidence} avec référence`;if(save&&storage){try{localStorage.setItem(key,JSON.stringify(s))}catch(e){storage=false}}status.textContent=(storage?'Suivi enregistré dans ce navigateur.':'Stockage local indisponible : exporter avant de fermer.')+' Aucun GO automatique.'}for(const x of [...checks,...proofs])x.addEventListener('change',()=>refresh(true));document.getElementById('print').addEventListener('click',()=>window.print());document.getElementById('reset').addEventListener('click',()=>{if(confirm('Effacer uniquement le suivi local de cette checklist ?')){checks.forEach(c=>c.checked=false);proofs.forEach(p=>p.value='');refresh(true)}});document.getElementById('export').addEventListener('click',()=>{const blob=new Blob([JSON.stringify({contract:'diavifin.v5.manual-progress.v1',production_authorized:false,items:snapshot()},null,2)],{type:'application/json'});const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='DIAVIFIN_V5_suivi.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),2000)});refresh(false)})();</script></body></html>'''


def generate(out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    p = plan()
    (out/'V5.0_PLAN.json').write_text(json.dumps(p, ensure_ascii=False, indent=2)+'\n',encoding='utf-8')
    (out/'V5.0_CHECKLIST.md').write_text(markdown(p),encoding='utf-8')
    (out/'V5.0_CHECKLIST.html').write_text(page(p),encoding='utf-8')
    return p


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    result=generate(parser.parse_args().output)
    print(json.dumps({'tasks':result['tasks_total'],'planned_recipes':result['planned_recipes']},indent=2))
