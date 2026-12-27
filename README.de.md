# NodDeck

[English](README.md) | **Deutsch** | [Français](README.fr.md) | [Español](README.es.md)

Ein kleines Display für den Schreibtisch, für alle, die mit mehreren Claude-Code-Sitzungen gleichzeitig arbeiten.
Jede Sitzung ist eine Taste. Auf einen Blick ist zu sehen, welche arbeitet, welche fertig ist und welche eine Antwort
braucht. Fragt Claude um Erlaubnis, reicht ein Tipp zum Abnicken.

**[3D-Druckdateien auf MakerWorld](https://makerworld.com/de/models/3939095-noddeck-diy-esp32-touch-deck-for-claude-code)** · **[Software im Browser installieren](https://orri29.github.io/noddeck/)**

<p>
<img src="docs/pictures/sessions.png" width="32%" alt="Sitzungen als Tasten">
<img src="docs/pictures/permission.png" width="32%" alt="Ein Befehl mit Ja und Nein">
<img src="docs/pictures/question.png" width="32%" alt="Eine Frage mit Antworten">
</p>

Funktioniert mit Claude Code. NodDeck ist ein privates Hobbyprojekt und steht in keiner Verbindung zu Anthropic.

## Was es kann

- **Sitzungen als Tasten.** Arbeitet, fertig, ruht oder wartet auf dich, jede mit Namen und eigener Farbe.
- **Antworten am Display.** Ja oder Nein bei Befehlen und Dateiänderungen, dazu einfache Fragen mit Auswahl.
- **Eigene Tasten.** Zwei Seiten mit je neun Tasten: Apps und Webseiten öffnen, Apple-Kurzbefehle starten, Spotify oder
  Musik steuern oder mehrere Tasten auf einmal auslösen.
- **Limits im Blick.** Wie viel vom 5-Stunden- und vom Wochenlimit verbraucht ist.
- **Licht aus** mit einem Tipp, praktisch für die Nacht.

## Was du brauchst

| Teil | Angaben |
|---|---|
| Display | Guition **ESP32-4848S040**, 4 Zoll, 480 x 480, die Ausführung **ohne** Relais-Kasten auf der Rückseite. Wird als ESP32-4848S040C_I verkauft, zum Beispiel [bei AliExpress](https://www.aliexpress.com/item/1005013611434494.html) |
| Kabel | USB-C-Kabel, das Daten überträgt und nicht nur Strom |
| Computer | Mac mit Claude Code 2.1.335 oder neuer. Windows und Linux gehen nicht |
| Gehäuse | 3D-Druck, drei Teile, ohne Stützen, rund 150 g PLA. [Druckdateien auf MakerWorld](https://makerworld.com/de/models/3939095-noddeck-diy-esp32-touch-deck-for-claude-code) |

Die Ausführung mit Relais-Kasten passt nicht in das Gehäuse.

## Einrichten

**1. Software auf das Display spielen.** [Die Installationsseite](https://orri29.github.io/noddeck/) am Computer in Chrome oder Edge öffnen, Display
anstecken und auf den Knopf drücken. Das ersetzt die Software, mit der das Display geliefert wurde.

**2. Programm auf dem Mac installieren.** Auf dieser Seite **Code** und dann **Download ZIP** wählen und die ZIP-Datei
öffnen. Die App Terminal öffnen, `cd ` mit Leerzeichen eintippen, den entpackten Ordner ins Fenster ziehen und Enter
drücken. Danach eintippen:

    sh install.sh

Bietet macOS an, die Befehlszeilen-Entwicklerwerkzeuge zu installieren, zustimmen und die Zeile danach noch einmal
eingeben.

**3. Tasten belegen.**

    sh install.sh settings

Im Browser öffnet sich eine Seite. Dort Apps aus der Kopie deines Docks auf die Tasten ziehen oder eine Taste anklicken
und ausfüllen. Nicht aus dem echten Dock ziehen, macOS kann die App sonst daraus entfernen.

**4. Eine neue Claude-Code-Sitzung starten.** Sie erscheint von selbst auf dem Display.

## Was die Installation ändert

- `~/.noddeck/` enthält das Programm, deine Tasten und ein Protokoll
- `~/Library/LaunchAgents/io.github.noddeck.plist` startet es zusammen mit dem Mac
- `~/.claude/settings.json` bekommt die Hooks und die Statuszeile. Eine Kopie der alten Datei bleibt daneben liegen

`sh install.sh uninstall` entfernt Hooks, Statuszeile und den automatischen Start wieder. Deine Tasten bleiben in
`~/.noddeck` liegen, falls du zurückkommst. Sollen sie auch weg, lösche diesen Ordner.

## Gut zu wissen

- **Ja gilt immer nur für dieses eine Mal.** Das Display ändert nie deine Berechtigungsregeln.
- Knöpfe erscheinen nur, wenn der ganze Befehl auf das Display passt. Alles andere wird am Mac beantwortet.
- Die Frage ist gleichzeitig am Mac offen. Wer zuerst antwortet, gewinnt.
- Wird ein Befehl am Mac erlaubt, zeigt die Taste die Frage noch, bis dieser Befehl fertig ist. Eine Antwort am Display
  hat dann keine Wirkung mehr.
- Skripte (`claude -p`) warten nie auf das Display.
- Die Texte auf dem Display und auf der Einstellungsseite sind englisch.
- Das Programm spricht nur mit deinem eigenen Mac und fasst deine Claude-Anmeldung nicht an. Die Limits kommen aus der
  offiziellen Statuszeile.
- Freie Shell-Befehle für Tasten fehlen mit Absicht.
- Trifft das Programm auf ein unbekanntes serielles USB-Gerät (`/dev/cu.usbserial-*`), fragt es einmal nach, ob es ein
  NodDeck ist. Stört das ein anderes Gerät, in `~/.noddeck/config.json` bei `"serial"` den Anschluss des Displays eintragen.
- Auf einem Mac, den auch Personen nutzen, denen du nicht vertraust: Läuft das Programm gerade nicht, könnte ein anderer
  Benutzer dessen Anschluss belegen und an seiner Stelle antworten.

## Wenn etwas nicht klappt

| Problem | Was hilft |
|---|---|
| Die Installationsseite findet kein Display | Ein anderes Kabel nehmen. Viele USB-C-Kabel übertragen nur Strom |
| Das Display verbindet sich nicht | Andere Programme schließen, die den Anschluss nutzen, Display abziehen und wieder anstecken |
| Eine Sitzung erscheint nicht | Sitzung neu starten. Wer vor der Installation schon offen war, kennt NodDeck noch nicht |
| Das Display soll aktualisiert werden | Zuerst das Programm anhalten: `launchctl bootout gui/$(id -u)/io.github.noddeck`, dann die Installationsseite nutzen, dann `sh install.sh` |

## Stand

Erste öffentliche Fassung. Alle Teile sind im Simulator und kurz auf einem echten Display getestet. Das Aufspielen über
den Browser wurde noch nicht an einem echten Display ausprobiert. Wenn etwas schiefgeht, bitte ein Issue öffnen.

## Für Entwickler

    cd mac && python3 -B -m unittest discover tests     # Regeln und Übertragung
    sh firmware/sim/build.sh                            # die echte Firmware als Mac-Programm
    cd mac && python3 -B tests/end_to_end.py pictures   # alles zusammen, mit Bildern
    cd firmware && pio run                              # die Firmware für das Display

Kommentare und Namen in der Firmware sind teilweise deutsch.

## Lizenz

Code: [MIT](LICENSE). Arbeiten anderer: [THIRD_PARTY.md](THIRD_PARTY.md). Das 3D-Modell hat auf
[MakerWorld](https://makerworld.com/de/models/3939095-noddeck-diy-esp32-touch-deck-for-claude-code) eine eigene Lizenz.
