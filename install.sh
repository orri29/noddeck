#!/bin/sh
# NodDeck for the Mac.   sh install.sh             install or update
#                             sh install.sh settings    choose your keys
#                             sh install.sh uninstall   remove everything again
cd "$(dirname "$0")/mac" && exec /usr/bin/python3 -m noddeck "${1:-install}"
