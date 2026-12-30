SMW STREAM TRACKER - GUIDE COMPLET DE CONFIGURATION
Version 3.1.1 (Windows)

LANGUES
English : README.en.txt
Australian : README.au.txt
Español : README.es.txt
Français : README.fr.txt
Deutsch : README.de.txt
Português (Brasil) : README.pt-BR.txt

NOUVEAUTÉS DE LA VERSION 3.1.1

* Le tracker lance les jeux RetroArch avec bsnes-mercury Performance par
  défaut. Pour utiliser un autre cœur, désactivez l’option Performance
  dans Paramètres > Plateforme > RetroArch.
* Sous Windows, le tracker lance automatiquement SNI s’il est installé.
  Si SNI ne détecte pas le jeu en cours dans RetroArch lors de deux
  vérifications consécutives, le tracker redémarre SNI une seule fois
  sans fermer le jeu. Il évite ce redémarrage si une autre application
  utilise SNI.

NOUVEAUTÉS DE LA VERSION 3.1.0

* Dans la bibliothèque, ouvrez Test de ROM et importez un fichier .smc ou
  .sfc jouable. Regroupez les tests par créateur. Pendant un test, appuyez
  sur Ctrl+Shift+F9 pour signaler un problème.
* Recherchez des morceaux depuis le tableau de bord, enregistrez des
  playlists et activez la lecture aléatoire ou en boucle. La lecture
  nécessite une connexion Internet.
* Dans Paramètres, ouvrez OBS et copiez le chemin de now_playing.txt.
  Utilisez ce fichier comme source de texte dans OBS pour afficher le titre.
* Au démarrage du tableau de bord, l’application prépare la bibliothèque,
  Mon Tracker et les paramètres pour accélérer leur première ouverture.

NOUVEAUTÉS DE LA VERSION 2.0.0

* La refonte Stream Desk couvre maintenant le tableau de bord, les réglages,
  les bibliothèques, les modes de jeu, les outils, les fenêtres et l’installateur.
* Hot Potato et Mario Kaizo Challenge ajoutent des listes personnalisées, une
  file automatique, des filtres et des commandes sur le tableau de bord.
* La configuration guidée de RetroAchievements, le lancement avec un cœur
  compatible et les trophées identifient les hacks pris en charge sans gêner le tracker.
* Les filtres avancés incluent titre, créateur, difficulté, type, publication,
  Hall of Fame, modération en attente et RetroAchievements dans toute l’application.
* Le catalogue, My Tracker, les réglages, les correctifs et la configuration ont
  été accélérés pour garder une interface fluide sans flash des anciennes couleurs.
* Le lancement RetroArch, l’installateur, le programme de mise à jour,
  QUsb2Snes et toutes les traductions incluses ont également été peaufinés.

NOUVEAUTÉS DE LA VERSION 1.1.1

* SMW Central propose désormais un accueil intégré avec des cartes de contenu
  en direct, des détails enrichis sur les hacks, la recherche par étiquette,
  des captures d’écran et des outils de compte et de commentaires.
* SMW Central Radio et la lecture SPC disposent d’un lecteur compact que vous
  pouvez déplacer, redimensionner, réduire et garder ouvert avec le tracker.
* Le mode facultatif de capture OBS conserve les fenêtres bleues du tracker dans
  la fenêtre principale afin qu’une seule capture de fenêtre OBS les inclue.
* La version Windows normale ajoute les états MiSTer 5 à 11 avec contrôle de
  compatibilité et sauvegarde exacte restaurable. Les emplacements natifs 1 à 4
  restent intacts et F12 ouvre toujours le menu MiSTer.
* Les menus de configuration, d’application, OBS et LiveSplit sont réorganisés
  sans perturber le guide. Modes de jeu revient au tableau de bord après le lancement.
* Les anciennes données de connexion MiSTer n’affectent plus RetroArch ; le
  redimensionnement et la fermeture des paramètres Google Sheets sont fiabilisés.
* Chaque nouveau texte est traduit dans les six langues et vérifié par un audit
  automatique de traduction plus approfondi.

NOUVEAUTÉS DE LA VERSION 1.1.0

* MiSTer FPGA est maintenant une plateforme de jeu complète. La configuration
  en un clic détecte la console sur le réseau local, prépare le lancement à
  distance et le suivi en direct, et fonctionne avec MiSTer et MiSTer
  Multisystem².
* Modes de jeu propose Hack aléatoire, Draft de hacks, Échelle de difficulté,
  Focus créateur, Capsule temporelle et Tournée du Panthéon, avec des fenêtres
  bleues traduites et une description au survol.
* Paramètres des feuilles de calcul permet l'importation intelligente de fichiers
  Excel. Google Sheets se synchronise dans les deux sens et une nouvelle copie
  de récupération du tracker et de la base est créée à chaque fermeture normale.
* Mon tracker propose des commandes compactes d'ajout/suppression, la suppression
  de plusieurs lignes, la renumérotation automatique de Hack # et des sous-menus
  de feuilles de calcul plus clairs.
* Les menus et réglages masquent les options qui ne concernent pas la plateforme
  FXPAK Pro, RetroArch ou MiSTer sélectionnée.
* L'installation facultative de RetroArch sous Windows est plus rapide et
  RetroArch reste fermé jusqu'au lancement d'un jeu.
* La sortie d'événements de niveau Streamer.bot et les guides traduits permettent
  l'automatisation facultative des prédictions Twitch.
* Tous les nouveaux menus, boutons, états, messages et écrans de configuration
  sont traduits dans les six langues prises en charge.

* Le fonctionnement natif sous Windows et macOS comprend des versions
  reproductibles pour Apple Silicon et Intel ainsi que la configuration SNI,
  QUsb2Snes et RetroArch adaptée à chaque plateforme.
* Le déplacement de la fenêtre et le défilement de Mon Tracker sont plus
  fluides ; la bannière est mise en cache, les bordures des tableaux restent
  alignées et une fenêtre principale réduite peut défiler jusqu’en bas.
* Un formulaire bleu et traduit Ajouter au tracker accepte tous les détails du
  hack et de la progression. Les hacks personnalisés non modérés restent avec
  le catalogue et peuvent être patchés puis envoyés vers le FXPAK Pro.
* Actualiser peut réinitialiser en toute sécurité une session FXPAK Pro active
  avant la reconnexion, et Retirer de Mon Tracker utilise la boîte bleue.
* Un nouveau guide de premier démarrage fait clignoter dans l’ordre chaque
  étape requise : téléchargements, connexion, catalogue, actualisation,
  application des correctifs, FXPAK et OBS.
* Après avoir choisi SNI ou RetroArch, QUsb2Snes et l’option choisie cessent de
  clignoter ; seule l’autre option SNI/RetroArch requise reste mise en évidence.
* Le catalogue SMW Central et le téléchargeur utilisent des flèches bleues,
  des barres de défilement jaunes, des champs de type plus larges et des
  bordures de cellule bleu clair.
* Les transferts vers FXPAK Pro remplacent chaque emoji par son nom Unicode
  lisible dans le fichier ROM, y compris pour les futurs hacks. Le catalogue,
  le tracker et l’affichage du jeu conservent le titre original, et le mappage
  enregistré rappelle la ROM renommée lorsqu’elle est sélectionnée.
* Lorsque l’envoi USB est activé, les ROM locales existantes dont le titre
  contient des emojis sont aussi transférées et associées automatiquement. Les
  anciens téléchargements sont ainsi corrigés sans nouveau patch ni téléchargement.
* Au lancement d’un hack avec emojis, le tracker retrouve son alias lisible sur
  le FXPAK ou l’envoie automatiquement s’il manque. Le lien permanent utilise
  l’identifiant SMW Central afin de toujours rétablir et afficher le titre original.
* Pendant un transfert FXPAK, la connexion active du tracker à SNI/QUsb2Snes
  est suspendue puis rétablie automatiquement, afin qu’elle ne puisse pas
  bloquer l’envoi avec le nom sécurisé sans emoji.
* La page OBS explique comment réutiliser les sources de texte existantes. Deux
  boutons téléchargent et configurent des copies LiveSplit distinctes pour la
  partie et le niveau sur les ports 16834 et 16835.
* Les statistiques adoptent la nouvelle disposition à deux colonnes, des
  graphiques plus grands et un tableau compact de progression par difficulté.
* Tous les messages, menus, commandes, états, sélecteurs et écrans de
  configuration sont traduits dans toutes les langues disponibles.
* À propos et mises à jour contient un bouton Rejoindre Discord pour obtenir de
  l’aide ou contacter FredDOGG23 : https://discord.gg/fHkTRgqjcr

TABLE DES MATIÈRES
1. Prérequis
2. Installer le programme
3. Choisir les logiciels facultatifs
4. Configurer FXPAK Pro
5. Configurer RetroArch
6. Choisir les dossiers et fichiers
7. Actualiser le catalogue
8. Télécharger et créer des hacks
9. Copier les ROMs sur une carte SD
10. Jouer et suivre un hack
11. Minuteurs, Mon Tracker et statistiques
12. LiveSplit, OBS Studio et Streamlabs Desktop
13. Mises à jour, sauvegarde et restauration
14. Dépannage et confidentialité

1. PRÉREQUIS

* Un PC 64 bits sous Windows 10/11 ou un Mac Intel/Apple Silicon compatible.
* Un dossier destiné aux ROMs corrigées.
* Internet pour le catalogue et les téléchargements facultatifs.
* Un FXPAK Pro/SD2SNES, RetroArch ou un MiSTer FPGA connecté au réseau local.
* Votre propre ROM propre de Super Mario World obtenue légalement pour créer
  des ROMs jouables à partir de correctifs modérés.

SMW Stream Tracker n'inclut et ne télécharge aucune ROM commerciale de base.

2. INSTALLER LE PROGRAMME

1. Lancez SMWStreamTracker_Setup_2.0.0.exe.
2. Choisissez une langue sur le premier écran.
3. Lisez l'avis sur les logiciels facultatifs et les ROMs.
4. Choisissez FXPAK Pro, RetroArch ou MiSTer comme plateforme initiale.
5. Cochez les outils facultatifs à installer.
6. Choisissez les dossiers des ROMs et de sortie OBS, ou laissez-les vides pour
   les configurer ultérieurement.
7. Terminez l'installation et ouvrez ce guide.

Les réglages existants sont conservés pendant l'installation et les mises à jour.
Une désinstallation complète supprime les réglages et données du tracker, les
copies LiveSplit et les fichiers texte OBS créés par le tracker. Elle conserve
RetroArch, SNI, QUsb2Snes ainsi que tous les fichiers et dossiers de ROM. Une
installation propre ultérieure affiche de nouveau l'écran d'accueil configuré.
Une seule copie peut être installée pour le compte Windows actuel. Si vous
relancez l'installateur complet, il propose de supprimer la copie actuelle et
de poursuivre avec une installation propre, ou de désinstaller complètement le
tracker et de quitter. Les deux choix conservent RetroArch, SNI, QUsb2Snes et les ROM.
Vous pouvez changer la langue à tout moment dans Fichier > Langue. L’interface
principale se reconstruit immédiatement sans conserver de texte de l’ancienne
langue.

3. CHOISIR LES LOGICIELS FACULTATIFS

La configuration FXPAK Pro ou SD2SNES nécessite uniquement QUsb2Snes. SNI
n'est pas requis pour FXPAK Pro. La configuration RetroArch nécessite à la
fois RetroArch et SNI ; SNI fournit la connexion mémoire en direct. Dans le
guide aux boutons clignotants, QUsb2Snes peut avancer seul. Si SNI ou RetroArch
est sélectionné, l'étape de connexion reste active jusqu'à ce que les deux
soient terminés. Si vous
sélectionnez RetroArch, l'installateur bleu télécharge et extrait la version
portable officielle dans son dossier Tools, installe le cœur bsnes-mercury
Performance, active les commandes réseau sur le port 55355 et mémorise les
deux chemins. Aucun autre assistant d'installation RetroArch ne s'ouvre.

Si vous ignorez un outil pendant l'installation, ouvrez plus tard
Téléchargements > Configuration de la connexion et de l’émulateur. L’application
peut retrouver une installation existante de SNI, QUsb2Snes ou RetroArch, ou
l’installer dans votre profil utilisateur. Pour RetroArch, elle installe aussi
le cœur recommandé, active les commandes réseau sur le port 55355 et mémorise
les deux chemins dans les paramètres du tracker.
Lorsqu'une copie est trouvée, une boîte de confirmation bleue traduite permet
de l'utiliser automatiquement ou de choisir un nouveau téléchargement.

4. CONFIGURER FXPAK PRO

1. Branchez le port USB du FXPAK Pro au PC et allumez la console.
2. Lancez SNI ou QUsb2Snes et attendez que l'appareil apparaisse.
3. Ouvrez SMW Stream Tracker et choisissez Fichier > FXPAK Pro.
4. Cliquez sur Actualiser si l'état ne change pas automatiquement.
5. Dans Paramètres, vérifiez l'exécutable du service et l'adresse WebSocket.
   L'adresse habituelle est ws://localhost:23074.

Si l'appareil manque, vérifiez le câble USB, le micrologiciel compatible, le
pilote Windows et qu'aucune autre application n'utilise la connexion.

5. CONFIGURER RETROARCH

1. Installez RetroArch ou sélectionnez retroarch.exe dans Paramètres.
2. Si nécessaire, installez SNI dans Paramètres > Plateforme > RetroArch.
3. Ouvrez Paramètres > Réseau dans RetroArch.
4. Activez les commandes réseau et conservez le port 55355.
5. Dans SMW Stream Tracker, choisissez RetroArch dans Paramètres > Plateforme.
6. Sélectionnez retroarch.exe et sni.exe si le tracker ne les a pas détectés.
7. Cliquez sur Jouer. Si le cœur Performance manque, le tracker vous demande
   votre accord avant de le télécharger.

6. CHOISIR LES DOSSIERS ET FICHIERS

Ouvrez Fichier > Paramètres et vérifiez :

* Bibliothèque de ROMs corrigées.
* Dossier de sortie texte OBS.
* ROM propre de base pour appliquer les correctifs modérés.
* Exécutable SNI/QUsb2Snes pour FXPAK Pro.
* Exécutable RetroArch et cœur bsnes-mercury Performance.

Exécutez le contrôle d'intégrité après toute modification de chemin.

7. ACTUALISER LE CATALOGUE

1. Ouvrez Téléchargements.
2. Choisissez Actualiser les hacks modérés depuis SMW Central.
3. Attendez la fin; les requêtes sont espacées pour éviter les limitations.
4. Ouvrez Afficher le catalogue complet pour rechercher, filtrer et trier.
5. Cliquez une fois sur Date d'ajout pour le plus récent, puis une seconde fois
   pour le plus ancien.

Utilisez Réinitialiser le catalogue en bas de la page pour supprimer toutes les
entrées modérées et en attente enregistrées localement. Une sauvegarde de
récupération est d'abord créée. La progression, les notes, les commentaires,
les hacks personnalisés, les associations de ROM et les fichiers ROM sont
conservés.

Seule la cellule Difficulté utilise la couleur définie pour cette difficulté.

8. TÉLÉCHARGER ET CRÉER DES HACKS

1. Ouvrez Téléchargements > Télécharger les hacks SMW manquants.
2. Sélectionnez votre ROM propre et légale de Super Mario World.
3. Sélectionnez la bibliothèque de ROMs corrigées.
4. Filtrez si nécessaire, vérifiez l'aperçu, puis cliquez sur Télécharger les
   hacks modérés.

L'outil télécharge des correctifs modérés et les applique localement. Il ne
télécharge jamais de ROM de base et ignore les jeux déjà présents.

9. COPIER LES ROMS SUR UNE CARTE SD

Choisissez la destination SD dans Paramètres et activez la copie pendant le
téléchargement. Vérifiez soigneusement le lecteur. Le FXPAK Pro n'expose
généralement pas sa carte SD comme lecteur Windows via son USB de suivi; un
lecteur de cartes reste normalement nécessaire pour une copie permanente.

10. JOUER ET SUIVRE UN HACK

Saisissez du texte dans Rechercher ou sélectionner un hack, choisissez un
résultat et cliquez sur Jouer. Modes de jeu sur l’écran principal ouvre une
page plein écran avec un bouton Accueil. Choisissez Jouer à un hack aléatoire
pour lancer un jeu téléchargé au hasard selon les filtres sélectionnés.
Ajouter à Mon Tracker crée une entrée et Terminer le hack enregistre la fin.
Un clic à l'extérieur ferme la liste.

11. MINUTEURS, MON TRACKER ET STATISTIQUES

Contrôlez les minuteurs de jeu et de niveau depuis l'écran principal. Mon
Tracker offre recherche, filtres, champs modifiables, couleurs de difficulté,
barres de note/progression et export CSV/XLSX. Les statistiques résument la
progression, les notes, le temps, l'activité et les difficultés.

12. LIVESPLIT, OBS STUDIO ET STREAMLABS DESKTOP

Vous pouvez capturer les fenêtres LiveSplit, utiliser les fichiers texte du
tracker, ou combiner les deux. Les fichiers texte sont la méthode la plus
simple et ne nécessitent pas LiveSplit.

CONFIGURATION AUTOMATIQUE DE DEUX COPIES (RECOMMANDÉE)

1. Ouvrez Aide > Configuration > Configurer les chronomètres LiveSplit.
2. Choisissez LiveSplit jeu (16834). Le tracker télécharge la version
   officielle actuelle, crée un dossier séparé, configure le port 16834 et le
   démarrage automatique du serveur TCP, puis ouvre LiveSplit.
3. Choisissez LiveSplit niveau (16835). Le tracker crée une seconde copie,
   configure le port 16835 et le démarrage automatique TCP, puis l'ouvre.
4. Quand les deux boutons sont verts, choisissez Terminé et enregistrez.
5. Gardez les deux fenêtres ouvertes et non réduites avec le tracker ou OBS.
   Les boutons rouvriront ensuite les copies déjà configurées.

CONFIGURATION MANUELLE (SOLUTION DE REPLI)

CONNECTER LE MINUTEUR DE JEU LIVESPLIT

1. Téléchargez et extrayez LiveSplit depuis https://livesplit.org/downloads/.
2. Ouvrez LiveSplit.exe. Le serveur est intégré; n'installez pas l'ancien
   composant LiveSplit Server séparé.
3. Faites un clic droit sur LiveSplit, ouvrez Paramètres et réglez Server Port
   sur 16834.
4. Pour un seul minuteur, le démarrage automatique est facultatif. Avec deux
   fenêtres, démarrez chaque serveur manuellement après avoir vérifié son port
   avec Control > Start TCP/WS Server.
5. Dans SMW Stream Tracker, ouvrez Fichier > Paramètres, réglez Game LiveSplit
   port sur 16834, enregistrez et testez le minuteur de jeu.

CONNECTER UN MINUTEUR DE NIVEAU SÉPARÉ

1. Laissez la première fenêtre ouverte et relancez LiveSplit.exe.
2. Dans la seconde fenêtre, réglez Server Port sur 16835 et démarrez le
   serveur TCP.
3. Laissez Level LiveSplit port sur 16835 dans le tracker.
4. Testez le démarrage, le contrôle simultané et la remise à zéro du
   minuteur de niveau.

Les deux fenêtres doivent utiliser des ports différents. Aux lancements
suivants, vérifiez 16834 dans la première et 16835 dans la seconde avant de
démarrer les serveurs. La connexion reste locale sur 127.0.0.1.

AFFICHER LIVESPLIT DANS OBS STUDIO

1. Gardez les fenêtres LiveSplit ouvertes et non réduites.
2. Dans Sources, choisissez + > Capture de fenêtre.
3. Sélectionnez, placez et redimensionnez le minuteur de jeu.
4. Ajoutez une seconde Capture de fenêtre pour le minuteur de niveau.
5. Effectuez un court enregistrement de test.

AFFICHER LIVESPLIT DANS STREAMLABS DESKTOP

1. Gardez les fenêtres LiveSplit ouvertes et non réduites.
2. Dans Sources, choisissez + > Capture d'écran; si Capture de fenêtre est
   proposée séparément, choisissez-la.
3. Sélectionnez, placez et redimensionnez chaque fenêtre LiveSplit.
4. Effectuez un court enregistrement avant la diffusion.

UTILISER LES FICHIERS DES MINUTEURS DANS OBS OU STREAMLABS

1. Choisissez un dossier de sortie OBS dans Fichier > Paramètres et enregistrez.
2. Sélectionnez ou lancez un hack et utilisez chaque minuteur une fois.
3. Ouvrez le dossier avec Fichier > Ouvrir le dossier texte OBS.
4. Dans OBS ou Streamlabs, ajoutez une source Texte (GDI+).
5. Activez Lire depuis un fichier et choisissez game_timer.txt.
6. Ajoutez une autre source Texte et choisissez level_timer.txt.
7. Réglez police, couleur, contour, alignement et taille.
8. Répétez si besoin avec hack_name.txt, author.txt, exits.txt, now_playing.txt, level_deaths.txt ou total_deaths.txt.

Morts du niveau conserve les tentatives et se réinitialise au début d'un autre
niveau. Total des morts est enregistré séparément pour chaque ROM et sauvegarde
Mario A, B ou C. Modifiez les deux libellés dans Fichier > Paramètres OBS.
death_counter.txt reste un miroir de level_deaths.txt pour les scènes existantes.

SMW Stream Tracker doit rester ouvert pour actualiser les fichiers. Si une
source est vide ou ancienne, vérifiez le dossier et actionnez à nouveau le
minuteur.

Aide officielle :
Serveur LiveSplit : https://github.com/LiveSplit/LiveSplit#the-livesplit-server
Texte OBS : https://obsproject.com/kb/text-sources
Capture Streamlabs : https://streamlabs.com/content-hub/post/how-to-capture-your-screen-in-streamlabs-desktop

IMPORTATION, GOOGLE SHEETS ET SAUVEGARDE EXCEL PERMANENTE

Statistiques > Importer une feuille de calcul existante restaure les exports
actuels de Mon Tracker avec progression, temps de jeu, morts, notes, dates et
commentaires. Pour importer directement, ouvrez Mon Tracker > Synchroniser
depuis Google Sheets, collez le lien de partage normal et choisissez Importer
maintenant. Partagez la feuille en tant que Lecteur avec Toute personne disposant
du lien ; elle doit contenir un onglet Tracker ou My Tracker. Apps Script reste
disponible pour la synchronisation automatique. Documents > SMW Stream Tracker Backups >
SMW_Stream_Tracker_Automatic_Backup.xlsx n’est pas supprimé à la désinstallation.

13. MISES À JOUR, SAUVEGARDE ET RESTAURATION

Utilisez SMWStreamTracker_Update_VERSION.exe pour les petites versions après
une installation complète. Le programme conserve l'exécutable précédent pour
une restauration. Sauvegardez la base, la configuration et la bibliothèque
avant toute modification importante du système ou du stockage.

14. DÉPANNAGE ET CONFIDENTIALITÉ

* FXPAK déconnecté : vérifiez SNI/QUsb2Snes, USB, firmware et le port 23074.
* Hack actuel ne détecte plus les jeux après une mise à jour dans
  l’application : ouvrez Téléchargements > Configuration de la connexion et
  de l’émulateur > Installer ou trouver SNI (fortement recommandé). Laissez le
  tracker trouver ou réinstaller SNI, redémarrez SNI, puis choisissez Actualiser.
* RetroArch ne suit pas : activez les commandes réseau sur le port 55355.
* Le jeu ne démarre pas : vérifiez ROM, exécutable, cœur et chemins.
* Catalogue lent : laissez les nouvelles tentatives espacées se terminer.

Les chemins et données du tracker sont traités localement. Les fonctions de
catalogue, dépendances, mise à jour et synchronisation se connectent uniquement
lorsqu'elles sont utilisées. Consultez PRIVACY.txt et THIRD_PARTY_NOTICE.txt.

CONFIGURATION RAPIDE DE MISTER

Lors d'une nouvelle installation Windows, choisissez MiSTer FPGA et conservez
l'option Configurer MiSTer au premier lancement. Le guide clignotant vous mènera
au bouton de configuration automatique.

Connectez le MiSTer et cet ordinateur au même routeur, puis ouvrez
Téléchargements > Configuration de la connexion et de l'émulateur > Configurer
MiSTer, puis choisissez Rechercher et configurer le MiSTer. Le tracker trouve et
vérifie l'appareil, installe ou répare le suivi en direct, crée les dossiers de
jeux, sélectionne MiSTer, configure une connexion automatique propre à
l'application et teste la connexion finale. Si demandé, l'accès SSH d'usine est
root, port 22, mot de passe 1 ; le mot de passe n'est jamais enregistré. Les
hacks sont copiés avec des noms sûrs sans modifier leur vrai titre du catalogue.

La version Windows normale installe automatiquement les états MiSTer 5 à 11
lorsque Rechercher et configurer le MiSTer ou Installer les emplacements d’état
virtuels est exécuté. Alt+F5 à Alt+F11 enregistrent ; F5 à F11 chargent les états
5 à 11 ; F12 ouvre toujours le menu MiSTer ;
les emplacements natifs 1 à 4 restent intacts. Les mises à jour du tracker conservent
cette fonction et peuvent remplacer sans risque une version installée auparavant
par le tracker. Si MiSTer Main est mis à jour séparément, le tracker refuse de
l'écraser ou de revenir à une ancienne version. Utilisez Restaurer la version
précédente de MiSTer avant la mise à jour de Main, puis un tracker compatible.
