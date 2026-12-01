# DIAVIFIN V3.0 RC32.5A-cloud2 — continuité et reprise

**Recette synthétique uniquement. NO-GO production.** Basé sur RC32.5A-cloud1. Ne pas remplacer le fichier `.env`, les clés ni les données existantes.

## 1. Diagnostic

Depuis le projet et le venv installé (`INSTALL_WINDOWS.bat` ou `bash INSTALL_LINUX.sh`) :

```powershell
.venv\Scripts\python.exe -m backend.cloud_start --check
```

Linux : `.venv/bin/python -m backend.cloud_start --check`.
Le résultat JSON distingue la connexion PostgreSQL, l'état du schéma pilote (`empty`, `compatible`, `incompatible` ou `not_checked`), le ping Admin API Cloudinary et l'autorisation de production (toujours `false`). Un résultat `empty` signifie seulement qu'une initialisation est nécessaire et n'est pas une preuve de disponibilité opérationnelle. Le ping ne vérifie pas les droits de dépôt et de livraison ; tester avec un PDF fictif puis `python -m backend.cloud_sync --apply`. Le diagnostic ne crée pas de tables et n'envoie aucun fichier.

`/api/health` expose le champ additionnel `release` sans changer le champ contractuel `version`.

## 2. Préparer les sauvegardes

- Utiliser une base de recette Neon isolée, sans données réelles, avec l'URL directe déjà configurée dans `DIAVIFIN_DATABASE_URL`.
- Créer deux répertoires privés absolus, distincts, hors dépôt : un volume de sauvegarde et un volume de travail chiffré. Linux : `chmod 700` et propriétaire opérateur ; Windows : volume BitLocker ou équivalent et ACL réservées à l'opérateur. Le volume de sauvegarde doit supporter les liens physiques (p. ex. NTFS, ext4), utilisés pour publier le fichier complet sans écraser une archive existante.
- Conserver les clés existantes de coffre et de sauvegarde dans un troisième emplacement privé. Si aucune clé de sauvegarde n'existe, la créer avec `python -m backend.cloud_cli encrypted_backup init-key` et en conserver une copie séparée protégée. Ne jamais recréer une clé existante. Les clés doivent être distinctes et hors des deux volumes. La clé du coffre protège aussi les secrets MFA.
- Réserver assez de place : les copies intermédiaires SQLite et leurs journaux contiennent des données en clair hors du coffre documentaire, et peuvent occuper plusieurs fois la taille logique de la base. Le répertoire temporaire du système ne doit pas être utilisé pour ces opérations. Un incident peut laisser des fichiers de travail : traiter le volume de façon confidentielle.

## 3. Créer une sauvegarde du pilote PostgreSQL

Exemple PowerShell, chemins à adapter (les répertoires doivent exister) :

```powershell
.venv\Scripts\python.exe -m backend.cloud_backup create --archive "D:\DIAVIFIN-backups\recette-001.dfb" --scratch "E:\DIAVIFIN-scratch" --recipe-only
```

Linux : remplacer le lanceur par `.venv/bin/python` et utiliser des chemins absolus. La source est en lecture seule dans une transaction PostgreSQL `REPEATABLE READ`. Le module contrôle les 19 tables, les types, clés et empreintes des données ; les sessions actives sont exclues de la sauvegarde sans être supprimées de la source. L'archive est chiffrée AES-256-GCM. Avant publication, le module la déchiffre localement, exécute les contrôles existants de restauration (coffre, preuves, historiques, habilitations, etc.) et compare les empreintes des 19 tables. Une archive ne sera jamais écrasée. `local_decrypt_readback_verified=true` n'est **pas** une preuve de restauration PostgreSQL réelle.

## 4. Tester une restauration PostgreSQL

Dans Neon, créer une nouvelle base vide dédiée à la restauration, distincte de la source, avec un nom de type `diavifin_test_restore_cloud`. Ne pas lancer DIAVIFIN dessus avant la restauration. Ne connecter aucun autre utilisateur ou service à cette cible pendant l'opération. Renseigner localement dans `.env` :

```dotenv
DIAVIFIN_RESTORE_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST/diavifin_test_restore_cloud?sslmode=verify-full&sslrootcert=system&channel_binding=require
```

Adapter TLS, CA et paramètres au client libpq installé. L'URL doit être explicite ; aucun repli sur la base source. Utiliser les mêmes clés de chiffrement que pour la sauvegarde. Exécuter :

```powershell
.venv\Scripts\python.exe -m backend.cloud_backup restore --archive "D:\DIAVIFIN-backups\recette-001.dfb" --scratch "E:\DIAVIFIN-scratch" --recipe-only
```

La restauration authentifie l'archive, vérifie ses données, refuse une cible non vide, recrée les tables et vérifie les empreintes avant validation de la transaction. Les sessions ne sont pas réactivées. L'application ne bascule jamais automatiquement sur la cible. Vérifier les accès, saisies et téléchargements avec des données fictives dans une instance isolée. Un résultat `postgresql_restore_verified=true` valide seulement ce transfert pilote, pas le modèle comptable normalisé ni la production.

## 5. Recette automatique sur GitHub

Le workflow `.github/workflows/cloud2-recipe.yml` exécute les tests hors ligne puis un aller-retour de sauvegarde/restauration sur PostgreSQL 16 avec deux bases temporaires sur le runner GitHub. Ce workflow n'utilise aucun secret Neon ou Cloudinary et n'accède à aucun dossier privé. Après intégration du correctif, vérifier son résultat dans **Actions > DIAVIFIN cloud infrastructure recipe**. La recette réelle sur les comptes Neon et Cloudinary reste distincte.

## 6. Limites et continuité

Cette sauvegarde logique est spécifique aux 19 tables pilotes. Elle ne sauvegarde pas les rôles PostgreSQL, privilèges, extensions, autres schémas ou configuration d'infrastructure ; elle ne remplace pas `pg_dump`/`pg_restore`, les sauvegardes natives Neon/PITR ni les tests RPO/RTO. Le miroir Cloudinary reste secondaire ; ne pas y déposer de données réelles avant validation des exigences de confidentialité et de la localisation des données. Prévoir une copie indépendante et protégée des archives et des clés. La mise en production est bloquée tant que les recettes cloud, PostgreSQL, normalisation comptable et sécurité ne sont pas terminées.
