# Dossier annuel versionné — recette locale uniquement

Ce lot compose les moteurs de V5 Alpha sans modifier les calculs historiques. Il n'a aucune route HTTP, connexion DB ou permission de publication. Les fichiers de démonstration sont synthétiques. Ne pas placer les données réelles ou exports de preuves dans Git ou un ZIP public.

Le contrat comprend une demande CAF/financement et une demande ETIC, ainsi que l'archive annuelle courante obtenue dans le contexte autorisé de recette. Un exercice précédent et ses flux sont optionnels. Les trois rapports courants réutilisent la même archive du résultat avant clôture. Les états, CAF et annexes sont recalculés plutôt que fournis arbitrairement par le client. Les écarts, annexes et notes manquantes, absence de comparatif et validation réglementaire sont signalés. L'empreinte couvre l'ensemble du paquet; une révision suivante référence l'empreinte du précédent, vérifiée localement. Une empreinte seule ne prouve ni l'identité, ni l'approbation, ni l'exhaustivité, ni l'origine DB. Le dossier parent doit être conservé et rejoué avec ses propres sources pour une vérification complète de la chaîne. Aucun registre durable ni publication authentifiée n'est encore fourni.

Depuis la racine (choisir un dossier local privé et un nom de sortie nouveau; exemple Linux) :

```sh
python -m backend.normalized_financial_package --recipe-only --request integrations/neutral/v5_financial_package/01_REQUETE_FICTIVE.json --sources integrations/neutral/v5_financial_package/02_SOURCES_FICTIVES.json --output /tmp/diavifin-revue-1.json
python -m backend.normalized_financial_package --recipe-only --request integrations/neutral/v5_financial_package/01_REQUETE_FICTIVE.json --sources integrations/neutral/v5_financial_package/02_SOURCES_FICTIVES.json --verify /tmp/diavifin-revue-1.json
```

Pour une nouvelle révision, ajouter `--parent /tmp/diavifin-revue-1.json` et changer la sortie. Le statut reste `draft_blocked_for_publication`, même si tous les calculs se rapprochent. Le fichier `03_DOSSIER_FICTIF.json` est le résultat de la simulation locale; aucune preuve physique ou de conformité CGNC. Aucune nouvelle migration SQL nécessaire pour ce lot.
