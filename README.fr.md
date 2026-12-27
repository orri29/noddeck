# NodDeck

[English](README.md) | [Deutsch](README.de.md) | **Français** | [Español](README.es.md)

Un petit écran de bureau pour celles et ceux qui travaillent avec plusieurs sessions Claude Code à la fois. Chaque session
est une touche. On voit d'un coup d'œil laquelle travaille, laquelle a terminé et laquelle attend une réponse. Quand Claude
demande une autorisation, il suffit d'un appui.

**[Fichiers d'impression 3D sur MakerWorld](https://makerworld.com/fr/models/3939095-noddeck-diy-esp32-touch-deck-for-claude-code)** · **[Installer le logiciel depuis le navigateur](https://orri29.github.io/noddeck/)**

<p>
<img src="docs/pictures/sessions.png" width="32%" alt="Les sessions sous forme de touches">
<img src="docs/pictures/permission.png" width="32%" alt="Une commande avec Oui et Non">
<img src="docs/pictures/question.png" width="32%" alt="Une question avec des réponses">
</p>

Fonctionne avec Claude Code. NodDeck est un projet personnel, sans lien avec Anthropic et non approuvé par Anthropic.

## Ce qu'il fait

- **Les sessions en touches.** En cours, terminée, au repos ou en attente, chacune avec son nom et sa couleur.
- **Répondre sur l'écran.** Oui ou Non pour les commandes et les modifications de fichiers, et les questions simples à choix.
- **Vos propres touches.** Deux pages de neuf touches : ouvrir des apps et des sites, lancer des Raccourcis Apple, piloter
  Spotify ou Musique, ou déclencher plusieurs touches à la fois.
- **Vos limites.** La part utilisée de la limite de 5 heures et de la limite hebdomadaire.
- **Éteindre l'écran** d'un appui, pratique la nuit.

## Ce qu'il vous faut

| Élément | Détails |
|---|---|
| Écran | Guition **ESP32-4848S040**, 4 pouces, 480 x 480, la version **sans** le boîtier de relais à l'arrière. Vendu sous le nom ESP32-4848S040C_I, par exemple [sur AliExpress](https://www.aliexpress.com/item/1005013611434494.html) |
| Câble | Câble USB-C qui transmet les données, pas seulement le courant |
| Ordinateur | Mac avec Claude Code 2.1.335 ou plus récent. Windows et Linux ne sont pas pris en charge |
| Boîtier | Impression 3D, trois pièces, sans supports, environ 150 g de PLA. [Fichiers d'impression sur MakerWorld](https://makerworld.com/fr/models/3939095-noddeck-diy-esp32-touch-deck-for-claude-code) |

La version avec boîtier de relais n'entre pas dans ce boîtier.

## Installation

**1. Installer le logiciel sur l'écran.** Ouvrez [la page d'installation](https://orri29.github.io/noddeck/) dans Chrome ou Edge sur votre ordinateur,
branchez l'écran et appuyez sur le bouton. Cela remplace le logiciel d'origine de l'écran.

**2. Installer le programme sur le Mac.** Sur cette page, choisissez **Code**, puis **Download ZIP**, et ouvrez le fichier
ZIP. Ouvrez l'app Terminal, tapez `cd ` avec une espace, glissez le dossier décompressé dans la fenêtre et appuyez sur
Entrée. Tapez ensuite :

    sh install.sh

Si macOS propose d'installer les outils de développement en ligne de commande, acceptez, puis relancez cette ligne.

**3. Choisir vos touches.**

    sh install.sh settings

Une page s'ouvre dans votre navigateur. Glissez des apps depuis la copie de votre Dock vers les touches, ou cliquez sur
une touche pour la remplir. Ne glissez pas depuis le vrai Dock, macOS pourrait en retirer l'app.

**4. Démarrer une nouvelle session Claude Code.** Elle apparaît toute seule sur l'écran.

## Ce que l'installation modifie

- `~/.noddeck/` contient le programme, vos touches et un journal
- `~/Library/LaunchAgents/io.github.noddeck.plist` le démarre avec votre Mac
- `~/.claude/settings.json` reçoit les hooks et la ligne d'état. Une copie de l'ancien fichier est conservée à côté

`sh install.sh uninstall` retire les hooks, la ligne d'état et le démarrage automatique. Vos touches restent dans
`~/.noddeck` si vous revenez. Pour les supprimer aussi, effacez ce dossier.

## Bon à savoir

- **Oui ne vaut que pour cette fois.** L'écran ne modifie jamais vos règles d'autorisation.
- Les boutons n'apparaissent que si la commande entière tient sur l'écran. Le reste se répond sur le Mac.
- La question est ouverte sur le Mac en même temps. La première réponse l'emporte.
- Si vous autorisez une commande sur le Mac, la touche affiche la question jusqu'à la fin de cette commande. Une réponse
  sur l'écran n'a alors plus d'effet.
- Les scripts (`claude -p`) n'attendent jamais l'écran.
- Les textes de l'écran et de la page de réglages sont en anglais.
- Le programme ne communique qu'avec votre propre Mac et ne touche pas à votre connexion Claude. Les limites viennent de la
  ligne d'état officielle.
- Les commandes shell libres sont absentes volontairement.
- Quand le programme rencontre un appareil série USB inconnu (`/dev/cu.usbserial-*`), il lui demande une fois s'il est un
  NodDeck. Si cela gêne un autre appareil, indiquez le port de votre écran dans `"serial"` dans `~/.noddeck/config.json`.
- Sur un Mac partagé avec des personnes en qui vous n'avez pas confiance : quand le programme ne tourne pas, un autre
  utilisateur pourrait prendre son port et répondre à sa place.

## En cas de problème

| Problème | Solution |
|---|---|
| La page d'installation ne trouve pas l'écran | Essayez un autre câble. Beaucoup de câbles USB-C ne transmettent que le courant |
| L'écran ne se connecte pas | Fermez les autres programmes qui utilisent le port, débranchez l'écran et rebranchez-le |
| Une session n'apparaît pas | Relancez-la. Les sessions ouvertes avant l'installation ne connaissent pas NodDeck |
| Vous voulez mettre l'écran à jour | Arrêtez d'abord le programme : `launchctl bootout gui/$(id -u)/io.github.noddeck`, puis utilisez la page d'installation, puis `sh install.sh` |

## État du projet

Première version publique. Tout est testé dans un simulateur et brièvement sur un écran réel. L'installation par le
navigateur n'a pas encore été essayée sur un écran réel. En cas de problème, merci d'ouvrir une issue.

## Pour les développeurs

    cd mac && python3 -B -m unittest discover tests     # règles et transfert
    sh firmware/sim/build.sh                            # le vrai firmware comme programme Mac
    cd mac && python3 -B tests/end_to_end.py pictures   # l'ensemble, avec captures
    cd firmware && pio run                              # le firmware pour l'écran

Les commentaires et les noms du firmware sont en partie en allemand.

## Licence

Code : [MIT](LICENSE). Travaux de tiers : [THIRD_PARTY.md](THIRD_PARTY.md). Le modèle 3D a sa propre licence sur [MakerWorld](https://makerworld.com/fr/models/3939095-noddeck-diy-esp32-touch-deck-for-claude-code).
