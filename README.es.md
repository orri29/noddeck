# NodDeck

[English](README.md) | [Deutsch](README.de.md) | [Français](README.fr.md) | **Español**

Una pequeña pantalla de escritorio para quienes trabajan con varias sesiones de Claude Code a la vez. Cada sesión es una
tecla. De un vistazo se ve cuál está trabajando, cuál ha terminado y cuál necesita una respuesta. Cuando Claude pide permiso,
basta con un toque.

**[Archivos de impresión 3D en MakerWorld](https://makerworld.com/es/models/3939095-noddeck-diy-esp32-touch-deck-for-claude-code)** · **[Instalar el software desde el navegador](https://orri29.github.io/noddeck/)**

<p>
<img src="docs/pictures/sessions.png" width="32%" alt="Sesiones como teclas">
<img src="docs/pictures/permission.png" width="32%" alt="Un comando con Sí y No">
<img src="docs/pictures/question.png" width="32%" alt="Una pregunta con respuestas">
</p>

Funciona con Claude Code. NodDeck es un proyecto personal, sin relación con Anthropic ni respaldo de Anthropic.

## Qué hace

- **Sesiones como teclas.** Trabajando, terminada, en reposo o esperando, cada una con su nombre y su color.
- **Responder en la pantalla.** Sí o No para comandos y cambios de archivos, y preguntas sencillas con opciones.
- **Tus propias teclas.** Dos páginas de nueve teclas: abrir apps y sitios web, ejecutar Atajos de Apple, controlar Spotify
  o Música, o activar varias teclas a la vez.
- **Tus límites.** Cuánto se ha usado del límite de 5 horas y del semanal.
- **Apagar la luz** con un toque, práctico por la noche.

## Qué necesitas

| Pieza | Detalles |
|---|---|
| Pantalla | Guition **ESP32-4848S040**, 4 pulgadas, 480 x 480, la versión **sin** la caja de relés en la parte trasera. Se vende como ESP32-4848S040C_I, por ejemplo [en AliExpress](https://www.aliexpress.com/item/1005013611434494.html) |
| Cable | Cable USB-C que transmita datos, no solo corriente |
| Ordenador | Mac con Claude Code 2.1.335 o más reciente. Windows y Linux no son compatibles |
| Carcasa | Impresión 3D, tres piezas, sin soportes, unos 150 g de PLA. [Archivos de impresión en MakerWorld](https://makerworld.com/es/models/3939095-noddeck-diy-esp32-touch-deck-for-claude-code) |

La versión con caja de relés no cabe en la carcasa.

## Instalación

**1. Instalar el software en la pantalla.** Abre [la página de instalación](https://orri29.github.io/noddeck/) en Chrome o Edge en tu ordenador, conecta
la pantalla y pulsa el botón. Esto reemplaza el software original de la pantalla.

**2. Instalar el programa en el Mac.** En esta página elige **Code** y luego **Download ZIP**, y abre el archivo ZIP. Abre la
app Terminal, escribe `cd ` con un espacio, arrastra la carpeta descomprimida a la ventana y pulsa Intro. Después escribe:

    sh install.sh

Si macOS ofrece instalar las herramientas de desarrollo de línea de comandos, acepta y vuelve a ejecutar la línea.

**3. Elegir tus teclas.**

    sh install.sh settings

Se abre una página en tu navegador. Arrastra apps desde la copia de tu Dock a las teclas, o haz clic en una tecla y
rellénala. No arrastres desde el Dock real, macOS podría quitar la app de él.

**4. Iniciar una nueva sesión de Claude Code.** Aparece sola en la pantalla.

## Qué cambia la instalación

- `~/.noddeck/` contiene el programa, tus teclas y un registro
- `~/Library/LaunchAgents/io.github.noddeck.plist` lo inicia junto con el Mac
- `~/.claude/settings.json` recibe los hooks y la línea de estado. Se guarda una copia del archivo anterior al lado

`sh install.sh uninstall` quita los hooks, la línea de estado y el inicio automático. Tus teclas se quedan en
`~/.noddeck` por si vuelves. Para eliminarlas también, borra esa carpeta.

## Conviene saber

- **Sí vale solo para esta vez.** La pantalla nunca cambia tus reglas de permisos.
- Los botones solo aparecen si el comando entero cabe en la pantalla. Todo lo demás se responde en el Mac.
- La pregunta está abierta en el Mac al mismo tiempo. Gana quien responda primero.
- Si permites un comando en el Mac, la tecla sigue mostrando la pregunta hasta que ese comando termine. Una respuesta en la
  pantalla ya no tiene efecto.
- Los scripts (`claude -p`) nunca esperan a la pantalla.
- Los textos de la pantalla y de la página de ajustes están en inglés.
- El programa solo habla con tu propio Mac y no toca tu inicio de sesión de Claude. Los límites vienen de la línea de estado
  oficial.
- Los comandos de shell libres faltan a propósito.
- Cuando el programa encuentra un dispositivo serie USB desconocido (`/dev/cu.usbserial-*`), le pregunta una vez si es un
  NodDeck. Si eso molesta a otro dispositivo, indica el puerto de tu pantalla en `"serial"` en `~/.noddeck/config.json`.
- En un Mac compartido con personas en las que no confías: mientras el programa no está en marcha, otro usuario podría
  ocupar su puerto y responder en su lugar.

## Si algo no funciona

| Problema | Qué ayuda |
|---|---|
| La página de instalación no encuentra la pantalla | Prueba otro cable. Muchos cables USB-C solo transmiten corriente |
| La pantalla no se conecta | Cierra otros programas que usen el puerto, desconecta la pantalla y vuelve a conectarla |
| Una sesión no aparece | Iníciala de nuevo. Las sesiones abiertas antes de la instalación no conocen NodDeck |
| Quieres actualizar la pantalla | Detén primero el programa: `launchctl bootout gui/$(id -u)/io.github.noddeck`, luego usa la página de instalación y después `sh install.sh` |

## Estado

Primera versión pública. Todo está probado en un simulador y brevemente en una pantalla real. La instalación por navegador
todavía no se ha probado en una pantalla real. Si algo falla, abre una issue, por favor.

## Para desarrolladores

    cd mac && python3 -B -m unittest discover tests     # reglas y transferencia
    sh firmware/sim/build.sh                            # el firmware real como programa de Mac
    cd mac && python3 -B tests/end_to_end.py pictures   # todo junto, con capturas
    cd firmware && pio run                              # el firmware para la pantalla

Los comentarios y nombres del firmware están en parte en alemán.

## Licencia

Código: [MIT](LICENSE). Trabajos de terceros: [THIRD_PARTY.md](THIRD_PARTY.md). El modelo 3D tiene su propia licencia en
[MakerWorld](https://makerworld.com/es/models/3939095-noddeck-diy-esp32-touch-deck-for-claude-code).
