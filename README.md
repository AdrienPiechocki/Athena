# Athena

Commande vocale pour Linux, en Python. **Aucun LLM, aucune IA générative.**
Français et anglais, réveil par le mot « Athena ».

## Fonctionnement

```
micro → Vosk (transcription hors ligne, 1 reconnaissance par langue)
      → wakeword « Athena » (comparaison floue, tolère les erreurs de transcription)
      → RAG lexical : BM25 sur les phrases d'exemple du catalogue
        + alignement des mots + extraction des slots (nombres, noms d'app, texte libre)
      → score ≥ seuil ? → exécution (liste d'arguments, jamais de shell)
```

- « Athena, ouvre firefox » : tout dans la même phrase.
- « Athena » seul : Athena répond « Oui ? » et attend la commande 6 s.
- Commandes sensibles (`confirm: true`) : Athena demande « oui / yes ».
- Les deux langues sont décodées en parallèle ; la meilleure correspondance gagne.

Seule la transcription utilise un modèle acoustique (Vosk/Kaldi), indispensable pour
passer de la voix au texte. Le choix de la commande, lui, est du pur lexical déterministe.

## Installation

Avec [uv](https://docs.astral.sh/uv/), depuis le dossier du dépôt : la commande `athena` est posée dans `~/.local/bin`
et marche de n'importe où, sans activer de venv.

```bash
uv tool install --editable '.[voice]'   # éditable : les modifications du code sont prises en compte sans réinstaller
athena browser install                  # si l'extension Firefox était déjà installée depuis un venv
athena models download          # modèles Vosk fr + en (~80 Mo au total)
athena models download fr --large   # facultatif (~1,4 Go) : écoute bien plus juste ; le petit sert toujours à la réécoute
athena run                      # écoute (ajoutez --dry-run pour ne rien exécuter)
```

Après un changement de dépendances dans `pyproject.toml`, ou de version du Python système : ajoutez `--reinstall`.
Pour désinstaller : `uv tool uninstall athena-voice`. Pour développer (tests) :
`python -m venv .venv && .venv/bin/pip install -e '.[voice,dev]'`.

Retour vocal optionnel : `espeak-ng`. Outils utilisés par les commandes livrées :
`pactl`, `brightnessctl`, `playerctl`, `nmcli`, `loginctl`, `gtk-launch`, `xdg-open`.

## Tester sans micro

```bash
athena text "mets le volume à cinquante" --dry-run
athena commands --lang en
pytest
```

## Noms propres et d'entreprises

La reconnaissance remplace souvent « ANFR » ou « Doctolib » par des mots sans rapport. Quand une commande porte sur un
nom, Athena **réécoute la même phrase** en sachant quels noms sont possibles : ceux ajoutés à la main, vos contacts,
les noms affichés dans la page, les onglets, les applications ouvertes, les derniers marque-pages (400 au plus).

```bash
athena word add ANFR                      # un sigle est épelé : « a n f r »
athena word add Doctolib docteur libe     # sinon, écrivez la prononciation avec des mots courants
athena word list
```

Les noms affichés sur la page ouverte sont ajoutés de la même façon, le temps de la phrase : rien n'est écrit dans votre
liste. Un mot que le modèle ignore reçoit une prononciation approchée (« Mynthos » → « min tos »).

Un nom ajouté à la main est prioritaire. La console affiche `nom reconnu : …` quand la seconde écoute l'emporte.
Elle peut se tromper de nom : les actions qui envoient ou suppriment demandent toujours confirmation.

## Quand la langue fourche

Si rien n'est compris, Athena **réécoute la même phrase** en n'acceptant que celles du catalogue, et propose ce qu'elle
a trouvé : « Tu voulais dire « monte le volume » ? ». « Oui » l'exécute, « non » annule, toute autre demande remplace la
question. Rien n'est exécuté sans ce « oui ».

Cela vaut pour les commandes sans valeur ou avec un nombre ou une durée : pas pour les noms, les recherches et la
dictée. Les commandes qui demandent confirmation (éteindre, supprimer…) ne sont jamais proposées. La console affiche
`réécoute (fr) : …` avec la confiance, et `écartée` quand la proposition est trop douteuse.

## Alias de mots (corriger la reconnaissance)

La reconnaissance confond parfois des mots qui se prononcent pareil (« mais le volume » pour « mets le volume »).
Apprenez-lui vos cas, sans toucher au code :

```
athena alias add mais mets       # « mais » sera compris comme « mets »
athena alias list
athena alias remove mais
```

Les alias sont enregistrés dans `~/.config/athena/aliases.yaml` (un mot → un mot, sans accent ni majuscule requis).
Ils se déclarent aussi dans `config.yaml` : `word_aliases: {mais: mets}`. Ils n'agissent que sur la recherche de la
commande ; le texte libre (recherches, pseudos) garde les mots tels que dits.

## Phrases composées

Une phrase peut enchaîner plusieurs commandes avec « et », « puis », « ensuite » (ou `and`, `then`) :
« ferme l'onglet actif de firefox et l'explorateur de fichiers », « monte le volume puis verrouille l'écran ».

- Le « et », court, se perd parfois : un verbe suivi d'un article (« … **ouvre le** mail ») ouvre aussi une nouvelle demande.
- Une partie sans verbe **hérite de celui de la précédente** (« … et l'explorateur de fichiers » = « ferme l'explorateur… »).
- Les commandes s'exécutent dans l'ordre, et le contexte est relevé avant chacune.
- Athena ne découpe pas quand « et » fait partie d'une valeur : recherche (« cherche chats et chiens »), pseudo,
  nombre (« vingt et un »). Dans le YAML, marquez ces slots `joined: true`.
- Une phrase qui contient une commande à confirmation (extinction…) ou une partie incomprise n'est pas découpée :
  rien n'est exécuté à moitié.

## Bureaux pris en charge

Lancez `athena doctor` : il montre le bureau détecté, les fenêtres vues et les outils de saisie disponibles.
La détection est automatique ; forcez-la avec `desktop:` dans `config.yaml` si besoin.

| Bureau | Outil requis | Fenêtres, active, focus, fermer | Statut |
|---|---|---|---|
| Sway | `swaymsg` | oui | testé sur sorties simulées |
| Hyprland | `hyprctl` | oui | testé sur sorties simulées |
| X11 (i3, GNOME/KDE sur X11…) | `wmctrl` (+ `xdotool` pour la fenêtre active) | oui | testé sur sorties simulées |
| KDE Plasma Wayland | `kdotool` (`cargo install kdotool`) | oui | **testé** (kdotool 0.3.0 : liste, fenêtre active, focus ; la fermeture n'a pas été exécutée) |
| GNOME Wayland | extension « Window Calls » | oui | **non testé** : signatures D-Bus d'`Activate`/`Close` non documentées |
| autres wlroots (river, labwc, dwl…) | `window_focus_cmd` (votre script) | focus seulement | contexte vide |

« Testé sur sorties simulées » = le code lit des sorties d'outils conformes à leur documentation, sans avoir été
essayé sur ce bureau. Si un bureau ne marche pas, `athena doctor` dit quel outil ne répond pas.

**Saisie de touches** (nouvel onglet, raccourcis…) : `wtype` (wlroots : Sway, Hyprland…) ; sinon `ydotool`
(KDE/GNOME Wayland : KWin refuse `wtype` ; demande le démon `ydotoold`, vérifié sous KDE) ; `xdotool` sous X11. Athena essaie chaque outil dans l'ordre.
`ydotool` tape en QWERTY : sur un clavier AZERTY, mettez `type_via_clipboard: true` (utilise `wl-copy` + `Ctrl+V`,
au prix d'écraser le presse-papiers).

Sans bureau reconnu, la voix et les commandes système, les recherches et l'ouverture d'applications marchent ;
les commandes de fenêtres répondent par un message clair au lieu d'échouer en silence.

## Contexte

À **chaque demande**, Athena relève l'état courant (via le bureau détecté) : fenêtres ouvertes, fenêtre active (en
mode focus) et onglets des navigateurs. `athena context` affiche ce qu'elle voit ; la ligne `contexte :` apparaît aussi
dans la console à chaque commande. Elle s'en sert pour :

- **Deviner ce que vous désignez** : « va sur dolphin » (fenêtre), « va sur youtube » (onglet), « va sur twitch ».
  Une application s'identifie par son nom ou un alias ; sinon par les mots du titre d'une fenêtre ou d'un onglet.
  « va sur l'onglet flash info » sans onglet de navigateur à ce nom : celui qui est dessiné dans la page.
- **Ne pas relancer ce qui est déjà ouvert** : « ouvre firefox » passe sur la fenêtre existante
  (`open_focuses_existing: false` pour toujours lancer une nouvelle instance).
- **Viser la fenêtre active** : « ferme cette fenêtre », « ferme ça », « épingle / cache cette fenêtre ».
- **Adapter les raccourcis à l'application active** : « onglet suivant » = `Ctrl+Tab` dans un navigateur,
  `Shift+Droite` dans Konsole. Dans le YAML : `by_app: {konsole: [{keys: "shift+Right"}]}`.
- **Refuser proprement** : « ferme l'onglet twitch » sans navigateur ouvert répond « Aucun navigateur n'est ouvert ».
- **Répondre sur l'état** : « qu'est-ce qui est ouvert ? », « quelle est la fenêtre active ? »,
  « quels onglets sont ouverts ? ».

Le contexte vient du bureau détecté (voir ci-dessus) ; s'il n'y en a pas, il est vide.

## La fenêtre devant vous décide

Le contexte est relevé **avant** de choisir la commande. Devant certaines fenêtres, des phrases courtes prennent un
sens ; une demande plus précise garde toujours le dessus (« cherche … sur wikipédia » devant YouTube).

| Devant | Vous dites | Effet |
|---|---|---|
| un navigateur | « retire la recherche » | le bouton « Effacer la recherche », sinon la page précédente |
| YouTube | « cherche … », « suivant » | recherche sur YouTube, vidéo suivante |
| Wikipédia, carte | « cherche … » | recherche sur ce site |
| YouTube, Twitch, Netflix | « mets en pause », « lecture », « plein écran » | la vidéo, pas le lecteur du système |
| un navigateur | « descends », « remonte », « recharge », « ferme » | la page, l'onglet |
| une messagerie web | « ouvre le premier » | le premier mail (sauf juste après une recherche de fichiers) |
| Dolphin, Nautilus… | « crée un dossier X », « liste les fichiers », « copie … ici », « retour » | le dossier affiché |
| toute fenêtre | « tape … » ou « écris … » (sans « à »), « plein écran », « ferme » | la fenêtre active |
| un navigateur | « cherche … sur la page » (ou « sur ce site ») | écrit dans le champ de recherche de la page |
| une vidéo | « ferme la vidéo » | le lecteur, la visionneuse de la page, ou l'onglet YouTube / Twitch |

« copie … ici » et « crée un dossier » ne visent le dossier affiché que si c'est un dossier principal
(Documents, Téléchargements…) : le titre de la fenêtre ne donne pas le chemin.

« ferme toutes les autres fenêtres » et « ferme tout sauf firefox » demandent confirmation ; si un nom à garder ne
correspond à aucune fenêtre, rien n'est fermé.

### Demandes enchaînées

Chaque partie est comprise là où la précédente vous mène :

- « va sur youtube cherche des chats et clique sur la première vidéo »
- « clique sur la première vidéo et mets-la en plein écran »
- « va dans mes mails et ouvre le premier »
- « ouvre le premier mail puis descends »
- « nouvel onglet et tape ls »
- « ouvre la vidéo X puis ferme-la après cinq secondes »

Différer : « … après / dans / au bout de N secondes », « attends N secondes puis … » (une heure au plus). Athena
continue d'écouter ; « Athena, annule » abandonne ce qui attend. Une commande à confirmation n'est jamais différée.

Une phrase à vous s'ajoute à une commande avec `when:` dans `commands.d/` :

```yaml
when:
  youtube: {fr: ["passe la pub"]}   # youtube, wikipedia, maps, mail, video, chat, terminal, files, browser, window
```

## Sélection et presse-papiers

- « copie », « colle », « coupe la sélection », « sélectionne tout », « lis la sélection ».
- « la sélection » vaut le texte sélectionné : « cherche la sélection sur wikipédia » (ou « cherche ça »),
  « écris à Thibaut la sélection », « mets la sélection en objet ».

La sélection n'est lue que si vous la demandez.

## Sélectionner du texte

- « sélectionne le mot liberté », « sélectionne le mot » (sous le curseur)
- « sélectionne la phrase qui contient budget », « sélectionne la phrase qui commence par en résumé »
- « sélectionne le deuxième paragraphe », « sélectionne le dernier paragraphe », « sélectionne le paragraphe »

Dans Firefox (extension) et dans les applications lisibles par l'accessibilité ; ailleurs, seulement le mot ou le
paragraphe sous le curseur. Ensuite : « copie », « lis la sélection »…

## Activité en cours

Athena relève à chaque demande ce que vous faites (ligne `activité=` du journal) :

- **Rédaction** (curseur dans un texte de la page, ou éditeur devant) : « à la ligne », « nouveau paragraphe »,
  « efface le dernier mot », « annule ça ».
- **Visionnage** (grande vidéo affichée, ou lecteur vidéo devant) : « pause », « reprends », « avance », « recule »
  (10 s). Les confirmations sont écrites mais pas dites, pour ne pas couvrir la vidéo.

## Volume de la musique

« baisse la musique », « monte le volume de la musique », « mets la musique à 40 », « coupe le son de la musique » :
par le contrôleur multimédia (MPRIS, `playerctl`), c'est le lecteur qui règle son volume. « baisse le volume » (sans
préciser) reste le volume général.

## Volume d'une vidéo ou d'une application

« mets le volume de la vidéo à 50 », « baisse le volume du stream », « coupe le son de Firefox »,
« mets le volume de Twitch à 30 ». Seul ce flux change ; « mets le volume à 50 » règle toujours le volume général.

- « la vidéo », « le stream », « le live » : ce qui joue dans un navigateur, sinon tout ce qui joue,
  sauf les applications de `audio_ignore`.

## Applications en arrière-plan

« qu'est-ce qui tourne en arrière-plan ? », « ouvre itch » (la fenêtre réapparaît), « quitte itch ».

- Ce sont les applications qui ont une icône dans la barre système ; un processus sans icône n'est pas vu.
- Athena clique l'entrée « Open / Ouvrir » ou « Quit / Quitter » de leur menu : aucun processus n'est tué.
- « ferme X » quitte aussi une application qui n'a plus de fenêtre. « quitte X » la quitte même avec une fenêtre ;
  sans icône, il ferme sa fenêtre.

## Recherches

**Navigateur** : « cherche chats mignons », « cherche … dans le navigateur », « cherche … sur youtube »,
« sur wikipédia », « sur la carte ». Les moteurs se règlent dans `config.yaml` (`search_engines`, `{q}` = la recherche).

**Fichiers** (par nom, dans `search_roots`, `~` par défaut ; les dossiers cachés sont ignorés) :

- « cherche le fichier rapport », « cherche facture dans mes fichiers » : Athena liste jusqu'à 8 résultats
  numérotés (console + notification) et annonce le premier. Tous les mots doivent être dans le nom ; une
  petite erreur de transcription est tolérée. Classement : correspondance exacte, puis fichier le plus récent.
- « ouvre le deuxième », « ouvre le résultat trois » : ouvre ce résultat (valable 10 minutes).
- « ouvre le dossier du premier » : ouvre son dossier.
- « ouvre le fichier rapport » : cherche et ouvre directement le meilleur résultat.

```yaml
search_roots: [~/Documents, ~/Téléchargements]   # plus rapide et moins de bruit
search_timeout: 4
```

## Commandes de base de Linux

| Vous dites | Commande utilisée |
|---|---|
| « copie mon CV du dossier Documents vers Téléchargements », « duplique … » | `cp -a -n` |
| « déplace la facture vers Documents » | `mv -n` (confirmation) |
| « renomme brouillon en rapport final » (l'extension est gardée) | `mv -n` (confirmation) |
| « supprime le fichier brouillon », « mets … à la corbeille » | `gio trash` (confirmation) |
| « crée un dossier vacances dans Documents », « crée un fichier notes » | `mkdir`, `touch` |
| « liste les fichiers de Téléchargements », « ouvre le dossier Documents » | `ls`, `xdg-open` |
| « lis le fichier mémo » (20 premières lignes) | comme `head` |
| « combien pèse le dossier Images » | `du` |
| « espace disque », « mémoire utilisée », « depuis quand l'ordinateur est allumé » | `df`, `free`, `uptime` |
| « quelle est mon adresse IP », « version du noyau », « teste la connexion » | `ip`, `uname`, `ping` (vers 1.1.1.1) |

- **Plusieurs fichiers correspondent** : Athena les liste (les plus récents d'abord) et demande lequel. Répondez
  « le deuxième » (sans redire « Athena », 30 s), ou « annule ». Vous pouvez aussi préciser d'emblée :
  « copie mon CV anglais pdf … ».
- **Rien n'est écrasé** et rien n'est effacé définitivement. Le dossier personnel et les dossiers principaux
  (Documents, Téléchargements…) ne sont ni déplacés ni supprimés.
- Sans dossier source, la recherche porte sur `search_roots`. Les fichiers cachés sont ignorés.
- Les nouveaux noms sont en minuscules (la transcription ne donne pas la casse).
- Volontairement absents : `sudo`, `rm`, `chmod`, `chown`, `kill`, et toute commande dictée librement.

## Mémoire

Athena retient les derniers fichiers qu'il a manipulés (copie, déplacement, création, lecture, recherche…), y compris
après un redémarrage.

- « Athena, copie mon CV anglais pdf vers Téléchargements », puis « maintenant, ouvre-le » : ouvre **la copie**.
- « lis-le », « supprime-le », « renomme-le en … », « copie-le sur le bureau », « ouvre son dossier », « open it ».
- « ouvre le CV que tu as copié », même après d'autres actions.
- En une phrase : « copie … vers Téléchargements et ouvre-le » (la suite attend votre choix s'il y a plusieurs fichiers).

Pendant 60 s après une action (`followup_seconds`, 0 pour désactiver), une phrase qui commence par « maintenant » et
contient un pronom est acceptée sans redire « Athena ». La mémoire est dans `~/.local/share/athena/memory.json` :
supprimez ce fichier pour l'effacer.

## Agir dans les pages web (Firefox)

« clique sur le premier mail », « clique dans le champ message », « écris bonjour dans le champ message », « remplace pokémon par minecraft », « retire minecraft », « vide la barre de recherche », « ouvre le mail de Paul », « clique sur la troisième vidéo », « clique sur le bouton
répondre », « descends la page », « tout en haut de la page », « page précédente ».

```bash
athena browser install   # déclare l'hôte à Firefox et explique comment ajouter l'extension
athena browser status
```

- L'action porte sur l'onglet affiché de la dernière fenêtre Firefox utilisée.
- « le dernier mail » est le dernier reçu (en haut de la liste). « reviens en arrière » revient à la page précédente
  si un navigateur est devant, sinon au morceau précédent.
- Sur une page à lecteur audio (radio, podcasts), « mets la musique » lance ce lecteur ; ailleurs, celui du système.
- « joue la vidéo », « appuie sur play », « mets la vidéo en pause » : la vidéo affichée dans le navigateur.
- « remets la vidéo au début », « mets la vidéo à cinq minutes », « avance de trente secondes », « recule de une minute ».
- « coupe le son du stream » coupe l'onglet, pas le flux du système : celui-ci retiendrait « muet » pour tout Firefox.
- L'extension change aussi d'onglet elle-même (« va dans mes mails »), sans simuler de touches.
- L'extension a accès à toutes les pages (mails compris), mais ne lit rien sans une demande d'Athena et n'envoie rien
  sur le réseau : elle parle à Athena par le « native messaging » de Firefox et un socket réservé à votre utilisateur.
- Un bouton ou un lien qui envoie, supprime, paie… (« Envoyer », « Supprimer ») demande confirmation.
- Listes reconnues : messageries web courantes, résultats de recherche, YouTube, Twitch ;
  ailleurs, la principale série d'éléments semblables. Ces repères dépendent des sites et peuvent changer
  (`athena/webext/page.js`). Testé sur des pages factices, **pas encore sur les vrais sites**.
- Firefox uniquement. Les pages internes (`about:`, addons.mozilla.org) sont interdites aux extensions.

## Sites web

« va sur le site web de Ludodex », « ouvre le site de … » : l'onglet ouvert, sinon le marque-page, dont l'**adresse** porte ce
nom (à défaut, le titre).

### Le contenu de la page fait partie du contexte

Avec l'extension, Athena relève à chaque demande ce que l'onglet affiche (liens, boutons, lignes de liste) et y
rapproche ce qu'elle entend : « libre office » désigne le dossier « LibreOffice ». Quand Firefox est devant, un nom
affiché suffit (devant une liste de fichiers web, ajoutez « de l'ordinateur » pour un dossier local) : « va dans le dossier Vidéos », « va sur … ». `athena context` montre ce qu'elle voit. La console
n'affiche que le nombre d'éléments et celui qui est cliqué.

« lance la vidéo de vacances », « ouvre la photo … » : le fichier de votre ordinateur, cherché dans son dossier habituel
puis partout (« lequel ? » s'il y en a plusieurs). Ce que la page affiche passe d'abord.

## Corriger ou répéter une demande

« encore » (« encore une fois », « recommence ») refait la dernière demande.

Athena garde la dernière demande. « je voulais dire la vidéo, pas le dossier » ou « non, je parlais de Firefox » la
rejoue avec la correction, sans redire le reste. Les formules « je voulais dire / je parlais de » sont acceptées sans
« Athena » pendant `followup_seconds`.

« ouvre le stream de ZeratoR sur Twitch » : la chaîne, dans l'onglet Twitch déjà ouvert s'il y en a un (un pseudo se déclare avec `athena word add ZeratoR zéro tor`).
« mets Firefox en plein écran », « sors du plein écran ».
« ferme Steam complètement » quitte l'application au lieu de seulement fermer sa fenêtre.

## Dans les applications

Devant une application de bureau, « clique sur Succès » ou « va dans l'onglet Succès » agit sur ses boutons, par
l'accessibilité du système (AT-SPI ; `python-gobject` et `at-spi2-core`). Les applications GTK s'y prêtent. Une ligne de liste (une collection de Ludodex) est activée au clavier : Athena
y amène le focus, puis Entrée. Athena
démarre le registre d'accessibilité avec `athena run` : une application ouverte avant doit être fermée puis rouverte.

## Clic droit

« fais un clic droit sur Steam », « clic droit sur le lien … », « ouvre le menu contextuel » : Maj+F10 sur l'élément, dans
les pages web (un bureau pris en charge par une extension peut faire un vrai clic).

## Fenêtres ouvertes

Exemples : « Athena, ouvre un nouvel onglet dans firefox », « va sur dolphin », « onglet suivant ».

Une commande peut enchaîner des `steps` : `focus` (donner le focus), `keys`, `type`, `wait`.
Outils détectés automatiquement :

| Rôle | Wayland | X11 |
|---|---|---|
| Focus | `wlrctl` (wlroots), `swaymsg`, `hyprctl`, ou `window_focus_cmd` | `xdotool`, `wmctrl` |
| Touches / texte | `wtype` (de préférence) ou `ydotool` | `xdotool` |

**Sécurité** : si le focus échoue, Athena s'arrête et ne tape rien (pas de texte envoyé à la mauvaise fenêtre).

Pour un compositeur sans outil de focus, `window_focus_cmd: ["mon-script", "{app}"]`
(`{app}` = app_id de la fenêtre) permet de brancher le vôtre.

## Onglets des navigateurs

« ferme l'onglet twitch », « va sur l'onglet youtube », « va à l'onglet trois », « dernier onglet »,
« coupe le son de la page », « ouvre un nouvel onglet dans brave », « va sur youtube dans chrome ».

| Navigateurs | Liste des onglets | Atteindre un onglet | Son |
|---|---|---|---|
| Firefox, LibreWolf, Zen, Floorp, Waterfox | session `recovery.jsonlz4` (~15 s de retard) | `Alt+n`, puis barre d'adresse `% titre` | `Ctrl+M` |
| Chrome, Chromium, Brave, Edge | session `Sessions/Session_*` | `Ctrl+n`, puis `Ctrl+Maj+A`, puis parcours | non |
| Vivaldi, Opera | session `Sessions/Session_*` | `Ctrl+n`, puis parcours | non |
| Epiphany, Falkon, qutebrowser, autres | aucune | parcours `Ctrl+PageDown` | non |

- Sans précision, le navigateur visé est la fenêtre active, sinon le navigateur par défaut, sinon le premier ouvert.
- **Parcours** : Athena passe d'onglet en onglet et lit le titre de la fenêtre. Il faut que tous les mots dits
  figurent dans le titre. Les raccourcis de ces navigateurs peuvent différer de ceux attendus.
- **Garde-fou** : avant `Ctrl+W`, le titre de la fenêtre doit correspondre à l'onglet visé, sinon rien n'est fermé.
- Un navigateur non reconnu se déclare par son app_id (voir `athena context`) : `browsers: [midori]`.
- Si un Chromium n'écrit plus que ses sessions chiffrées, Athena repasse au parcours.
- Les chiffres dans une combinaison (`alt+3`) désignent la touche physique de la rangée des chiffres.

Recherche ou marque-page : si l'onglet affiché est vide (nouvel onglet), la page s'y charge au lieu d'en ouvrir un
autre.

## Marque-pages

« ouvre youtube » : faute d'application de ce nom, Athena affiche l'onglet, sinon ouvre le marque-page, qui contient
tous les mots dits (« ouvre firefox et youtube » enchaîne les deux).

« ouvre le marque-page nextcloud », « ouvre mon favori twitch dans brave », « cherche recette dans mes marque-pages »
puis « ouvre le deuxième », « liste mes marque-pages ». « ouvre mes marque-pages » affiche la bibliothèque du
navigateur (`Ctrl+Maj+O`, en le lançant au besoin) ; « ouvre firefox et mes marque-pages » enchaîne les deux. « va sur X » ouvre aussi le marque-page X quand aucune
fenêtre ni aucun onglet ne correspond (tous les mots dits doivent y figurer).

- Familles Firefox et Chromium ; la recherche porte sur le titre et le nom de domaine.
- Lecture seule, sur votre machine : Athena ne modifie ni n'envoie rien. Pour Firefox, elle lit une copie
  temporaire de `places.sqlite` (qui contient aussi l'historique, non consulté), effacée aussitôt.
- Seules les adresses `http`, `https`, `file` et `ftp` sont ouvertes.

## Vos commandes et les modules

```sh
athena config        # ouvre l'interface dans le navigateur (--no-browser pour n'afficher que l'adresse)
```

- **Mes commandes** : des phrases à dire, des parties variables (`{plat}` : texte libre, nombre, application ou choix
  dans une liste), puis des étapes — lancer un programme, ouvrir une adresse, passer sur une fenêtre, raccourci,
  taper du texte, attendre, fermer — une réponse à voix haute et, au besoin, une confirmation.
- **Contacts** : les tables ajoutées par une extension (pseudos, adresses…), sans éditer de fichier. Une table enregistrée là
  (`~/.config/athena/contacts.yaml`) remplace celle de `config.yaml`.
- **Vocabulaire** : les mots mal entendus (comme `athena alias`), les noms propres et leur prononciation (comme
  `athena word`) et les surnoms d'applications (`app_aliases`).
- **Modules** : activer ou désactiver un thème entier (fichiers, son, vidéo…)
  ou une commande, ajouter vos formulations à une commande livrée et choisir si elle demande « oui » avant d'agir
  (les confirmations propres à une action — fichiers, boutons risqués d'une page — restent toujours demandées).
- **Essayer une phrase** : quelle commande elle déclencherait, sans rien exécuter.

`athena run` recharge les commandes à la phrase suivante, sans redémarrer.

L'interface n'écoute que sur `127.0.0.1` et exige le jeton contenu dans l'adresse affichée au lancement.

### Fichiers

| Fichier | Contenu |
|---|---|
| `~/.config/athena/commands.d/ui.yaml` | les commandes créées dans l'interface |
| `~/.config/athena/commands.d/*.yaml` | vos commandes écrites à la main (un `id` identique remplace une commande livrée) |
| `~/.config/athena/contacts.yaml` | contacts saisis dans l'interface |
| `~/.config/athena/aliases.yaml`, `vocabulary.yaml` | mots mal entendus et noms propres |
| `~/.config/athena/modules.yaml` | modules et commandes désactivés, formulations ajoutées |
| `~/.config/athena/extensions/` | vos extensions (voir ci-dessous) |
| `athena/data/modules/*.yaml` | les modules livrés |

```yaml
- id: perso.vpn
  say: {fr: "VPN activé", en: "VPN on"}
  steps:
    - run: [nmcli, connection, up, mon-vpn]   # liste d'arguments, jamais de shell
  phrases:
    fr: ["connecte le vpn", "active le vpn"]
    en: ["connect the vpn", "turn the vpn on"]
```

Un nouveau module livré : un fichier dans `athena/data/modules/` (`title`, `description`, `requires` facultatif,
`commands`), ajouté à `MODULES` dans `athena/commands.py`. Un module dont un programme requis manque est ignoré.

## Extensions personnelles

Ce qui ne concerne que vous (un service, un bureau particulier) peut rester hors du projet, en Python :
`~/.config/athena/extensions/<nom>/`, avec `extension.py` et, pour ses commandes, `module.yaml` (même format qu'un module
livré). Un `module.yaml` seul suffit pour ajouter un type de contacts, qu'une commande créée dans l'interface peut
utiliser :

```yaml
title: {fr: Travail, en: Work}
contacts:
  clients: {title: Clients, left: Nom dit, right: Référence}
commands: []
```

Une extension peut aussi agir dans les pages de sites particuliers, par une petite extension Firefox à elle que celle
d'Athena consulte (`web.COMPANIONS` ; `athena browser install` en prépare l'archive).

Avec du Python, une extension peut prendre en charge des commandes, ajouter un bureau (fenêtres, saisie, clics), des phrases,
des messages et des tables de contacts ; la liste des accroches est en tête de `athena/extensions.py`. Elle apparaît
comme un module dans `athena config`. C'est du code exécuté avec vos droits, chargé au démarrage.

## Configuration (`~/.config/athena/config.yaml`)

```yaml
languages: [fr, en]        # une seule langue = moins de CPU
wakewords: [athena, athéna, atena]   # ajoutez les variantes que Vosk vous renvoie
end_silence: 0.6      # silence qui clôt une phrase ; plus petit = plus rapide, mais coupe qui hésite
rnnlm: false          # true : grand modèle un peu plus juste, réponse ~1 s plus lente
threshold: 0.6
feedback: speak            # ou none
terminal: kitty
app_aliases: {navigateur: brave-browser, musique: spotify}
models: {fr: /chemin/vers/modele}
```

Si le wakeword est mal reconnu, lancez `athena run` : la ligne `entendu :` montre ce que
Vosk a transcrit ; ajoutez ces variantes à `wakewords`.
