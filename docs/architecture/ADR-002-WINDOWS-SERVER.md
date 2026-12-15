# DIAVIFIN V5.1 - Distribution hybride Web et Windows

Statut : candidat de recette, NO-GO production. Le 15 decembre 2026, ajout du mode Windows complementaire au mode serveur. Un seul moteur FastAPI, un seul frontend et une seule source operationnelle autorisee. Le client Windows est un conteneur WebView2, pas un second ERP ni un serveur de donnees.

## Architecture retenue

- Navigateur ou DIAVIFIN.exe -> meme origine HTTPS privee -> backend/API existants -> source transactionnelle et stockage documentaire.
- Le serveur seul detient les identifiants PostgreSQL/Neon, Cloudinary et Backblaze. Les sessions, MFA, droits par societe, validation, audit et calculs restent ceux du serveur.
- Windows 11 x64, .NET 10 auto-contenu, Microsoft Edge WebView2 Evergreen, Inno Setup. Aucun navigateur embarque fige ni service Python duplique sur les postes.
- L'administrateur installe le client dans Program Files et provisionne une origine HTTPS unique, sans mot de passe, dans server-origin.txt. Aucun serveur fictif actif par defaut. Pas de mode hors ligne, de synchronisation concurrente ni de modification des certificats.
- Navigation principale et popups limites a l'origine; cadres vides et blob du meme serveur autorises. Refus des certificats invalides, schemas externes et permissions navigateur; pas de pont natif, stockage automatique de mots de passe ni devtools. Profil WebView2 InPrivate distinct par utilisateur Windows et origine. Ce n'est pas un pare-feu de sous-ressources; CSP, controles API et protection du poste restent requis. Les fichiers explicitement telecharges demeurent sur le poste.
- L'ouverture du navigateur standard est une action utilisateur limitee a l'origine configuree, notamment pour les impressions, exports ou fenetres non encore recettés dans WebView2.

## Construction et essai

Le workflow windows-desktop.yml execute les tests de politique d'origine, compile DIAVIFIN.exe avec ses dependances, genere DIAVIFIN_SETUP.exe, teste l'installation, la configuration refusee/valide sans reseau et la desinstallation. Les artefacts de recette sont non signes, SHA-256 et SHA Git inclus; ils n'autorisent aucune exploitation. Pas d'appel a Neon ou a un serveur reel. Les dependances .NET sont incluses; le runtime WebView2 Evergreen reste un prerequis IT.

Construction Windows dans le checkout autorise :

    dotnet run --project desktop/windows/tests/OriginTests.csproj -c Release
    dotnet publish desktop/windows/app/DIAVIFIN.csproj -c Release -r win-x64 --self-contained true -o desktop/windows/publish
    ISCC.exe desktop/windows/installer.iss

L'installateur se trouve dans desktop/windows/artifacts. Le fichier exe seul ne suffit pas : conserver toutes les dependances publiees ou utiliser l'installateur.

## Installation de recette sur un poste autorise

1. Recuperer uniquement les artefacts CI du SHA retenu et verifier leurs empreintes. Ne pas redistribuer un candidat non signe comme une version de production.
2. Installer WebView2 Evergreen par le canal Microsoft approuve par l'IT, puis executer l'installateur en administrateur sur un poste de test Windows 11 x64.
3. Dans C:\Program Files\DIAVIFIN, copier server-origin.example vers server-origin.txt en administrateur et remplacer l'exemple par l'origine HTTPS exacte d'un serveur de recette autorise (port inclus si non standard). Pas de chemin, parametre, identifiant ni secret. Garder les permissions Program Files.
4. Si le serveur de recette est prive, etablir la connexion VPN ou le tunnel SSH approuve avant lancement. Utiliser uniquement une chaine de certificats approuvee par l'IT; aucun bypass. Le serveur historique local HTTP n'est pas compatible avec le client Windows.
5. Ouvrir DIAVIFIN depuis le menu Demarrer. Se connecter avec son compte de recette habituel. Le controle hors ligne DIAVIFIN.exe --check-config verifie uniquement la syntaxe du fichier; code 0 valide, 2 absent ou invalide, 64 argument non supporte.
6. Se deconnecter dans l'application avant de fermer; tester le parcours de deconnexion et revocation. Les fichiers exportes sont sous la responsabilite de l'utilisateur et de l'IT.
7. Le fichier server-origin.txt provisionne par l'IT n'est pas ecrase par l'installation. A la desinstallation definitive, retirer cette configuration et, apres deconnexion et selon la retention approuvee, les donnees locales DIAVIFIN/WebView2. Ne pas effacer de preuves metier.

## Mise a jour et portes de production supplementaires

Le frontend et le backend sont actualises centralement; le binaire Windows est mis a jour par distribution IT d'un installateur signe, puis par un canal automatique signe et authentifie a concevoir/recetter. Aucun telechargement automatique ni execution d'un binaire non signe n'est implemente. Un checksum seul ne remplace pas Authenticode.

Voir [politique de distribution Windows signée (W04)](WINDOWS_SIGNED_CHANNEL_V51.md) pour le contrôle hors ligne du package et les exigences du canal futur, non activé.

- W01 : recette CI Windows sur le SHA exact, verification des artefacts et de leurs dependances.
- W02 : parcours WebView2 sur Windows 11 reel avec serveur prive de recette : login/MFA, droits, changement de societe, navigation, telechargements, impressions, exports, sessions, deconnexion/revocation, panne et reconnexion; comparer au navigateur.
- W03 : tests adverses TLS, redirections, popups, fichiers locaux, permissions, sessions, proxy/VPN, absence de secrets et audit du client; aucune regression des gardes serveur.
- W04 : signature Authenticode de DIAVIFIN.exe et DIAVIFIN_SETUP.exe avec horodatage de confiance; verification du certificat et du manifeste, distribution privee et rollback teste. Prouver le canal de mises a jour automatiques signe avant activation de celui-ci.
- W05 : valider installation, mise a niveau, desinstallation, accessibilite et politique de conservation des exports; guide utilisateur/support et PV IT.
- W06 : tous les criteres de reception metier et serveur existants, source unique, profil de production, GO explicite. Une recette Windows reussie ne leve pas le NO-GO serveur.

References : https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/security ; https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.4402.50 ; https://github.com/actions/runner-images/blob/main/images/windows/Windows2025-Readme.md
