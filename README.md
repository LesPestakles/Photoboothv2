# Photobooth

Logiciel de photobooth pour écran tactile : prise de photo (Nikon D5300 ou
webcam de test), cadre/template personnalisable, effets, impression, envoi par
e-mail et QR code de téléchargement. Windows 11 (et Linux).

## Installation

```
pip install -r requirements.txt
python main.py
```

## Nikon D5300 (Windows) avec digiCamControl

1. Installez **« digiCamControl Stable Version »** (digicamcontrol.com/download, v2.1.7).
   *« Virtual Webcam » est un autre outil (webcam pour Zoom/Skype) : inutile ici.*
2. Branchez le Nikon **directement** au PC (sans hub) et allumez-le. Réglez la qualité d'image
   sur **JPEG** (pas RAW seul). Fermez les autres logiciels Nikon (Nikon Transfer, ViewNX…).
3. **Ouvrez digiCamControl et laissez-le ouvert** (vous pouvez le réduire) : le Nikon doit y apparaître.
   Dans digiCamControl, le transfert doit être sur « PC » (pas « appareil seulement »).
4. *Recommandé (plus rapide et plus fiable)* : dans digiCamControl, menu en haut à droite >
   **Settings > Webserver** : cochez **« Use web server »** et **« Allow interaction via web server »**
   (port 5513), puis **redémarrez digiCamControl**.
5. Dans l'administration > **Général** : choisissez « Nikon via digiCamControl » puis cliquez sur
   **« Tester l'appareil photo »** : une photo de test est prise et, en cas de problème, le diagnostic
   dit précisément quoi corriger.

Vous n'avez **jamais** à ouvrir « Live View » vous-même : le logiciel le pilote tout seul si vous
activez l'aperçu en direct (voir plus bas). Il choisit aussi tout seul le mode de pilotage :
**serveur web** (digiCamControl ouvert + serveur web activé : le meilleur), **télécommande**
(ouvert sans serveur web), ou **autonome** (digiCamControl fermé : fonctionne mais lent). Si
l'appareil refuse de déclencher faute de mise au point, décochez l'autofocus (Général) ou passez
l'objectif en MF.

### Aperçu en direct du Nikon (optionnel)

Administration > **Général** > « Aperçu en direct du Nikon » (désactivé par défaut) : l'invité se voit à
l'écran pendant le compte à rebours, avec le cadrage final en surimpression. Exige le serveur web de
digiCamControl (étape 4 ci-dessus). S'il ne démarre pas, la photo se prend normalement : il ne bloque jamais la borne.

**Les « clacs » de l'appareil** : le bruit que l'on entend à l'ouverture et à la fermeture de l'aperçu n'est
**pas une photo**, c'est le **miroir** du reflex qui se relève pour le Live View puis retombe. Pour que ces bruits
ne prêtent pas à confusion :

- **« Prendre la photo sans quitter l'aperçu »** (activé par défaut) : la photo est prise avec le Live View
  allumé (commande `LiveView_Capture` de digiCamControl). Le miroir ne bouge qu'à l'ouverture de l'aperçu
  (début de session) et à sa fermeture (après la dernière photo, pendant le « développement »), et la vraie
  photo est le bruit entre les deux. Si l'appareil ne sait pas photographier en Live View, le logiciel le
  détecte tout seul et revient à l'ancienne méthode (aperçu coupé avant la photo), sans réessayer à chaque photo.
- **« Garder l'aperçu allumé entre deux invités »** (désactivé par défaut) : supprime aussi ces deux bruits
  et le démarrage de l'aperçu pour chaque invité ; l'aperçu ne s'éteint qu'après N minutes sans invité.
  À utiliser avec modération : l'appareil chauffe et consomme davantage.

**Qualité et carré vert** :

- **« Masquer le carré vert de mise au point et les incrustations »** (activé) : le carré vert est l'option
  « Show focus rectangle » du Live View de digiCamControl. Le logiciel la désactive tout seul (et active
  « No processing ») avec les commandes `set liveview.…`. Si le carré reste visible, faites-le une fois à la main :
  dans la fenêtre Live View de digiCamControl, décochez « Show focus rectangle » et cochez « No processing ».
- **« Améliorer la netteté de l'aperçu »** (activé) : l'image du Live View d'un reflex est petite (souvent
  ~640 px) ; elle est agrandie proprement (Lanczos) et légèrement affinée. La résolution de l'appareil reste la limite.
- **Rotation** : si l'appareil est monté à la verticale, réglez la rotation de l'aperçu (90°, 180°, 270°).
- La fenêtre « Live View » de digiCamControl s'ouvre derrière la borne, qui repasse au premier plan.
  Si elle gêne, cochez « Réduire la fenêtre Live View ».

Le bouton **« Tester l'aperçu en direct »** affiche l'aperçu quelques secondes, puis prend une photo de test
pendant l'aperçu et rend compte : délai de la première image, images par seconde, taille, état du carré vert,
et si la photo a pu être prise sans quitter l'aperçu.

## Administration

Le bouton **⛶ Plein écran** en bas de la fenêtre d'administration (ou la touche **F11**) remet la borne en plein écran après l'avoir quittée.

Touchez le **cadenas 🔒** (discret, en haut à droite de l'accueil) et tapez le
code PIN, au toucher ou avec le clavier de l'ordinateur (`1234` par défaut, à
changer dans l'onglet *Général*, 4 à 8 chiffres). **Échap** bascule entre plein
écran et fenêtré. Les réglages sont enregistrés à la fermeture de la fenêtre.

| Onglet | Contenu |
|---|---|
| **Événements** | Créer, dupliquer, renommer, supprimer, ouvrir un événement |
| **Interface** | Textes de l'accueil et des autres pages, fond (dégradé, couleur unie ou photo), couleurs, logo, avec aperçu |
| **Template et cadrage** | Import du cadre PNG/SVG, formats photo classiques ou personnalisé, zone de la caméra déplaçable/redimensionnable à la souris |
| **Prise de vue** | Compte à rebours, nombre de photos, assemblage, effets proposés |
| **Stickers** | Activer la page, importer/supprimer des stickers, ouvrir le dossier `stickers/` |
| **Partage** | Impression, e-mail, QR code (local, cloud ou les deux ; barre de décompte réglable ou désactivable), partage de la version sans cadre, écrans, bouton « Revenir à l'accueil » |
| **Cloud** | Nextcloud ou Google Drive / Dropbox / OneDrive… (via rclone), test de connexion, lien du dossier complet pour l'organisateur |
| **E-mail** | Nom d'expéditeur, objet, message, mentions légales, publicité, serveur SMTP, e-mail de test |
| **Général** | Code PIN, appareil photo, démarrage en plein écran, serveur web du QR code (communs à tous les événements) |
| **Statistiques** | Photos, e-mails, impressions par événement ; accès au dossier des photos |

## Événements

Chaque événement a **ses propres réglages** (tout sauf l'onglet *Général*) et son
**dossier de photos** : `gallery/<nom de l'événement>/` (photos brutes dans
`originals/<nom de l'événement>/`, jamais exposées sur le réseau). Dupliquer un
événement copie tous ses réglages et fichiers (template, logo, fond), pas ses
photos. Le dernier événement ouvert se rouvre au démarrage. Supprimer un
événement ne supprime pas ses photos.

## Parcours des invités

Accueil → prise de vue → choix de l'effet (+ *Suivant*) → stickers (+ *Suivant*) →
partage (imprimer / e-mail / QR code) → merci (+ bouton « Revenir à l'accueil »
optionnel) → accueil. Le QR code s'ouvre sur sa
propre page ; la croix ramène au partage. Sans activité, la borne revient seule
à l'accueil (délai réglable).

## Version avec et sans cadre

**Les deux versions sont toujours enregistrées** dans le dossier de l'événement
(`photo_xxx.jpg` et `photo_xxx_sans_cadre.jpg`), même format, la photo occupant
toute l'image pour la version sans cadre. L'option *Partage → Partager aussi la
photo sans le template* décide seulement si la version sans cadre est aussi
offerte à l'invité (jointe au mail, proposée sur la page du QR code local).
**Jamais utilisée pour l'impression.** Sans template, les deux versions seraient
identiques : une seule est créée.

## Installer Photobooth sur n'importe quel PC (.exe)

L'installeur Windows (`Photobooth-Setup-x.y.z.exe`) installe le logiciel et, en option, **digiCamControl** (nécessaire
pour piloter un Nikon / Canon par USB). Il crée un raccourci, et peut lancer Photobooth au démarrage de Windows.
Les données (réglages, événements, photos, bibliothèque) vivent dans **Documents\\Photobooth** et ne sont
jamais effacées par la désinstallation. Photobooth lance digiCamControl tout seul s'il est fermé.

**Construire l'installeur** (une seule fois, ou à chaque nouvelle version) — l'installeur est un fichier Windows, il
se fabrique donc sur Windows ou sur GitHub :

- *Sans rien installer :* mettez le projet sur GitHub, onglet **Actions > Build Windows installer > Run workflow** ;
  téléchargez ensuite `Photobooth-Setup` dans « Artifacts » (`.github/workflows/build-windows.yml`).
- *Sur un PC Windows 10/11* (Python 3.12 et Inno Setup 6.3+) :
  `powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1`
  (`-NoDigiCam` pour ne pas embarquer digiCamControl). Le script télécharge digiCamControl (licence MIT),
  construit le logiciel (PyInstaller), le teste (`Photobooth.exe --selftest`) puis fabrique l'installeur.

**Erreur 403 sur GitHub ?** SourceForge (seul hébergeur des binaires de digiCamControl) refuse les serveurs GitHub.
Ce n'est plus bloquant : si le téléchargement échoue, l'installeur est construit **sans** digiCamControl, et
Photobooth sait le télécharger et l'installer lui-même sur le PC de la borne (*Administration > Général > « Télécharger
et installer digiCamControl »* ; repli : ouverture de la page officielle). Pour l'embarquer quand même : téléchargez-le
une fois sur votre PC, déposez-le dans une « Release » de votre dépôt GitHub, puis collez son adresse dans le champ
`digicam_url` de « Run workflow » (ou `-DigiCamUrl <adresse>` en local ; `-RequireDigiCam` pour exiger l'embarquement).

`Photobooth.exe --selftest` vérifie qu'une version installée est complète (code retour 0 = tout va bien).
Variable `PHOTOBOOTH_DATA` : place les données ailleurs (clé USB, autre disque).

## Format multiphotos (bandelette, grille)

*Template et cadrage > Nombre de photos > « Plusieurs photos sous le même template »* : un template, N zones
numérotées (2 à 8). Placez les zones à la souris (touchez-en une pour la sélectionner), ou utilisez la
disposition automatique (bande verticale, ligne horizontale, grille). La photo n° 1 va dans la zone 1, etc. ; le cadrage
affiché à l'écran suit la zone de chaque photo. La version **sans cadre** garde le plein format : une cellule par
photo, jointives, sans bandes.

## Export / import d'événements, bibliothèque partagée

*Événements > Exporter / Importer* : un fichier **`.photobooth`** contient les réglages ET les fichiers de
l'événement (**template, logo, image de fond, stickers**), pas les photos. Les mots de passe (e-mail, cloud) ne sont
inclus que si vous le demandez. Pratique pour préparer un événement sur un PC personnel puis le copier sur la borne
avec une clé USB. L'import crée toujours un NOUVEL événement et refuse les fichiers piégés.

La **bibliothèque partagée** (`Documents\\Photobooth\\library\\stickers` et `\\templates`) garde vos stickers et templates
personnalisés accessibles d'un événement à l'autre : on les y envoie ou on les y prend depuis les onglets
« Stickers » et « Template et cadrage ». Ce qui est pris dans la bibliothèque est **copié** dans l'événement, qui
emporte donc ses propres fichiers.

## Stickers

Page après le choix des effets (désactivable par événement). Les stickers (PNG à fond transparent, ou SVG) sont
**propres à chaque événement** : un nouvel événement reçoit les 15 stickers par défaut, un événement dupliqué
copie les siens, et un export les emporte. Importez les vôtres depuis l'onglet *Stickers* ou ajoutez-en depuis la
bibliothèque partagée. Sur l'écran tactile : toucher une vignette pour ajouter, glisser pour déplacer, poignée ronde
en bas à droite pour agrandir et tourner, en haut à droite pour retourner, en haut à gauche pour supprimer. Les
stickers sont incrustés dans les deux versions, recalés dans la version sans cadre pour rester sur la personne.

## Cloud

Option par événement (onglet *Cloud*). Chaque photo est envoyée en arrière-plan dans
un dossier au nom de l'événement ; sans Internet, l'envoi est repris
automatiquement (aussi au redémarrage). Le QR code peut mener au **local**
(même Wi-Fi), au **cloud** (partout) ou aux **deux**. Le lien du cloud mène à la
version avec cadre ; les versions sans cadre sont envoyées dans le sous-dossier
« Sans cadre ». Le bouton *Lien du dossier complet de l'événement* donne un lien
à envoyer à l'organisateur.

- **Nextcloud** (connexion directe) : adresse du serveur, utilisateur et *mot de
  passe d'application* (Paramètres > Sécurité). Le partage par lien public doit
  être autorisé.
- **Google Drive, Dropbox, OneDrive, Box, pCloud, Mega…** via **rclone**
  (rclone.org) : installez rclone, lancez `rclone config` pour créer un remote
  (ex. `gdrive`), puis indiquez `gdrive:Photobooth` dans l'onglet *Cloud*.

## E-mail

Le mode de chiffrement doit correspondre au port : **587 → STARTTLS**, **465 →
SSL** (sinon « Connection unexpectedly closed: timed out »). Le mode
« Automatique » choisit selon le port. Gmail : `smtp.gmail.com`, port 587 ou 465,
avec un *mot de passe d'application*. Le bouton « Envoyer un e-mail de test »
vérifie la configuration. `{evenement}` dans l'objet ou le message est remplacé
par le nom de l'événement.

## QR code

Le QR **local** exige que les téléphones soient sur le **même réseau** que la borne
(Wi-Fi) ; sa page web reprend les couleurs de l'événement et ne donne accès qu'à la
photo scannée. Le QR **cloud** fonctionne depuis n'importe où (voir *Cloud*).

## Structure

```
main.py                 point d'entrée
config.py               réglages communs + événements (events/<id>.json)
camera/                 digiCamControl, gphoto2, webcam
imaging/                traitement d'image (cadre, effets, version sans cadre)
mailer/  printing/      e-mail SMTP, impression
cloud/                  envoi dans le cloud (Nextcloud, rclone) avec reprise automatique
stickers/               bibliothèque de stickers PNG/SVG
data/                   base SQLite (statistiques par événement)
gallery_server.py       page web du QR code
ui/                     interface : kiosk_window, admin_window, template_editor,
                        stickers, theme (couleurs/styles), widgets, workers (tâches de fond)
gallery/  originals/    photos par événement (dans Documents/Photobooth une fois installé)
paths.py                emplacements des fichiers (programme / données)
eventio.py              export / import d'événements (.photobooth)
stickers_default/       stickers livrés ; library/ : bibliothèque partagée
packaging/              installeur Windows (PyInstaller, Inno Setup, script de build)
assets/events/<id>/     template, logo, fond de chaque événement
```

Les anciennes installations sont migrées automatiquement (réglages, photos et
base de données) vers un premier événement.
