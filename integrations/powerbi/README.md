# Connexion BI par fichiers — DIAVIFIN V0.9

1. Dans Reporting & BI > Export BI (ou Rapports figés), choisir les versions financières.
2. Exporter le CSV BI et le CSV sources du même rapport. Pour un résultat immuable, préférer une capture historisée. Remplacer les deux CSV ensemble pour un jeu de données courant ; ne pas concaténer les exports courants successifs. Les captures ont un préfixe Fait_ID propre, mais représentent des versions distinctes et ne doivent pas être sommées.
3. Dans Power BI Desktop > Transformer les données, créer les paramètres texte `KPI_Facts_Path` et `KPI_Sources_Path`. Indiquer les chemins locaux complets. Créer deux requêtes vides nommées `KPI_Facts` et `KPI_Sources`, puis coller le contenu des fichiers `.pq` respectifs dans l'éditeur avancé.
4. Vérifier le type numérique de Valeur et les dates. Le CSV emploie le séparateur point-virgule, l'encodage UTF-8 et des décimales avec point. Une valeur vide représente un résultat non calculable ; un zéro est un résultat calculé. La colonne amount des sources reste texte pour conserver sa représentation originale.
5. Créer une relation `KPI_Facts[Fait_ID]` (1) vers `KPI_Sources[fact_id]` (*) avec filtrage unidirectionnel. Si les faits sont dupliqués ou les sources orphelines, vérifier les fichiers et leurs captures avant de poursuivre.
6. Filtrer sur société, KPI, période et version. Pour Valeur, choisir « Ne pas résumer ». Ne pas sommer les ratios, les instantanés de bilan, les devises, les périodes superposées ou les révisions d'un même état. Contrôler Etat, Statut_version et Couverture. Le statut du workflow n'est pas une certification du calcul.

Exemple de mesure DAX de restitution d'un fait unique (pas un total financier) :

```dax
Valeur KPI sélectionnée =
IF(HASONEVALUE(KPI_Facts[Fait_ID]), SELECTEDVALUE(KPI_Facts[Valeur]), BLANK())
```

Les requêtes M sont des modèles non exécutés dans Power BI Desktop dans cet environnement. Ce n'est pas un connecteur direct, une publication Power BI Service ni une actualisation automatique : droits de fichier, passerelle, authentification et gouvernance des données restent à organiser. Ne pas publier de données confidentielles dans un espace public.
