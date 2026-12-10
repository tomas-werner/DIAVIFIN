# Cloudinary — transport compatible avec les limites raw

Le mode historique reste inchangé : `DIAVIFIN_CLOUD_TRANSPORT=binary-v1`.
Pour un compte qui accepte les fichiers raw authentifiés .txt mais refuse .bin
ou limite les fichiers à 10 Mio, utiliser explicitement :

```dotenv
DIAVIFIN_CLOUD_MIRROR=1
DIAVIFIN_CLOUD_NAMESPACE=diavifin-v5-recette
DIAVIFIN_CLOUD_TRANSPORT=base64-parts-v1
```

Configurer les identifiants Cloudinary uniquement côté serveur. Ne pas publier
de .env ni de lien signé. Ne pas activer un upload public.

Le transport encode uniquement les enveloppes AES-GCM déjà chiffrées, les
parties de sauvegarde chiffrées et leurs manifestes authentifiés. Une partie
de 6 Mio avant Base64 produit environ 8 Mio après encodage, sous le plafond
raw de 10 Mio. Chaque partie est téléchargée avec authentification, vérifiée
par SHA-256, puis le manifeste déterministe est publié. La récupération
reconstitue le contenu exact et vérifie l'empreinte globale. Aucun écrasement,
aucune suppression distante, aucune modification SQL. Une interruption
peut laisser des parties orphelines ; réessayer la même opération.

Les identifiants historiques SHA-256 ne changent pas. Les anciens objets
.bin restent accessibles en replaçant le mode binary-v1 et le namespace
d'origine. Le nouveau mode ne prétend pas avoir migré ces objets ; un audit
explicite est requis. Pour répliquer des documents existants, utiliser la
recette document depuis une copie figée vérifiée, dans le namespace dédié.

La limite d'entrée du coffre documentaire reste 20 Mio par défaut. Pour
un justificatif de 22 037 583 octets, une option bornée permet de conserver
les octets d'origine :

```dotenv
DIAVIFIN_VAULT_MAX_MIB=24
```

Le proxy de recette limite déjà la requête à 32 Mio. Le serveur et le
navigateur partagent la limite effective. Le quota total de 250 Mio et
500 documents reste inchangé. Le mode fractionné est requis pour la copie
distante sur un compte avec plafond raw de 10 Mio. Après retour à 20 Mio,
la lecture, la restauration et l'inventaire des documents déjà acceptés
restent compatibles. Le contrôle de format ne remplace pas un antivirus.
Cette adaptation concerne l'archivage, pas la conversion/OCR ni
l'extraction des transactions : leurs plafonds restent distincts.

Les essais simulés vérifient l'encodage, les parties multiples, les refus,
l'intégrité, le rejeu et les formats de sauvegarde. Un essai réel du SDK
avec lecture signée et restauration sur le compte Cloudinary de recette
reste obligatoire. Ce changement n'autorise pas la production.
