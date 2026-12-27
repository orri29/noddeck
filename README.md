# NodDeck

**English** | [Deutsch](README.de.md) | [Français](README.fr.md) | [Español](README.es.md)

A small desk display for people who work with several Claude Code sessions at once. Every session is a key.
You see at a glance which one is working, which one is done and which one needs you. When Claude asks for
permission, you nod it through with one tap.

**[3D print files on MakerWorld](https://makerworld.com/en/models/3939095-noddeck-diy-esp32-touch-deck-for-claude-code)** · **[Install the software from your browser](https://orri29.github.io/noddeck/)**

<p>
<img src="docs/pictures/sessions.png" width="32%" alt="Sessions as keys">
<img src="docs/pictures/permission.png" width="32%" alt="A command with Yes and No">
<img src="docs/pictures/question.png" width="32%" alt="A question with answers">
</p>

Works with Claude Code. NodDeck is a private hobby project, not affiliated with or endorsed by Anthropic.

## What it does

- **Sessions as keys.** Working, done, idle or waiting for you, each with its name and its own colour.
- **Answer on the display.** Yes or No for commands and file changes, and simple questions with a choice.
- **Your own keys.** Two pages with nine keys each: open apps and websites, run Apple Shortcuts, control
  Spotify or Music, or press several keys at once.
- **Your limits.** How much of the 5 hour and weekly limit is used.
- **Light off** with one tap, handy at night.

## What you need

| Part | Details |
|---|---|
| Display | Guition **ESP32-4848S040**, 4 inch, 480 x 480, the version **without** the relay box on the back. Sold as ESP32-4848S040C_I, for example [on AliExpress](https://www.aliexpress.com/item/1005013611434494.html) |
| Cable | USB-C cable that carries data, not only power |
| Computer | Mac with Claude Code 2.1.335 or newer. Windows and Linux are not supported |
| Case | 3D printed, three parts, no supports, about 150 g of PLA. [Print files on MakerWorld](https://makerworld.com/en/models/3939095-noddeck-diy-esp32-touch-deck-for-claude-code) |

The case does not fit the version with the relay box.

## Setup

**1. Put the software on the display.** Open [the install page](https://orri29.github.io/noddeck/) in Chrome or Edge on your computer,
plug in the display and press the button. This replaces the software that came with the display.

**2. Install the program on your Mac.** On this page choose **Code**, then **Download ZIP**, and open the ZIP file.
Open the Terminal app, type `cd ` with a space, drag the unpacked folder into the window and press Enter. Then type:

    sh install.sh

If macOS offers to install the command line developer tools, accept and run the line again.

**3. Choose your keys.**

    sh install.sh settings

A page opens in your browser. Drag apps from the copy of your Dock on that page onto the keys, or click a key and
fill it in. Do not drag from the real Dock, macOS may remove the app from it.

**4. Start a new Claude Code session.** It appears on the display by itself.

## What the installer changes

- `~/.noddeck/` holds the program, your keys and a log
- `~/Library/LaunchAgents/io.github.noddeck.plist` starts it together with your Mac
- `~/.claude/settings.json` gets the hooks and the status line. A copy of your old file is kept next to it

`sh install.sh uninstall` removes the hooks, the status line and the automatic start again. Your keys stay in
`~/.noddeck` in case you come back. To remove them too, delete that folder.

## Good to know

- **Yes always means just this once.** The display never changes your permission rules.
- Buttons only appear if the whole command fits on the display. Everything else is answered on the Mac.
- The question is open on the Mac at the same time. Whoever answers first wins.
- If you allow a command on the Mac, the key keeps showing the question until that command has finished.
  An answer on the display then has no effect any more.
- Scripts (`claude -p`) never wait for the display.
- The texts on the display and on the settings page are in English.
- The program talks to nobody but your own Mac and does not touch your Claude login. The limits come from the
  official status line.
- Free shell commands for keys are left out on purpose.
- When the program meets an unknown USB serial device (`/dev/cu.usbserial-*`), it asks it once whether it is a NodDeck.
  If that disturbs another device, set `"serial"` in `~/.noddeck/config.json` to the port of your display.
- On a Mac shared with people you do not trust: while the program is not running, another user could take its port and
  answer in its place.

## If something does not work

| Problem | What helps |
|---|---|
| The install page finds no display | Try another cable. Many USB-C cables only carry power |
| The display does not connect | Close other programs that use the port, unplug the display and plug it in again |
| A session does not appear | Start it again. Sessions that were open before the installation do not know NodDeck |
| You want to update the display | Stop the program first: `launchctl bootout gui/$(id -u)/io.github.noddeck`, then use the install page, then `sh install.sh` |

## Status

First public version. All parts are tested in a simulator and briefly on one real display. Installing over the
browser has not been tried on a real display yet. Please open an issue if something goes wrong.

## For developers

    cd mac && python3 -B -m unittest discover tests     # rules and transfer
    sh firmware/sim/build.sh                            # the real firmware as a Mac program
    cd mac && python3 -B tests/end_to_end.py pictures   # everything together, with screenshots
    cd firmware && pio run                              # the firmware for the display

Comments and names in the firmware are partly German.

## Licence

Code: [MIT](LICENSE). Work by others: [THIRD_PARTY.md](THIRD_PARTY.md). The 3D model has its own licence on [MakerWorld](https://makerworld.com/en/models/3939095-noddeck-diy-esp32-touch-deck-for-claude-code).
