#!/bin/sh
# Builds the simulator for the Mac. LVGL comes from PlatformIO, so run "pio run" (or "pio pkg install") once before.
set -e
cd "$(dirname "$0")/.."
LVGL=.pio/libdeps/deck/lvgl
[ -d "$LVGL" ] || { echo "LVGL is missing, run this first: pio pkg install"; exit 1; }
mkdir -p sim/build/lvgl
FLAGS="-O1 -w -DLV_CONF_INCLUDE_SIMPLE -DLV_LVGL_H_INCLUDE_SIMPLE -Isim/stubs -Iinclude -I$LVGL"
[ -f sim/build/liblvgl.a ] || {
  find "$LVGL/src" -name '*.c' | xargs -P 6 -I{} sh -c 'cc '"$FLAGS"' -c "$1" -o "sim/build/lvgl/$(echo "$1" | tr / _).o"' _ {}
  find sim/build/lvgl -name '*.o' -print0 | xargs -0 ar -qc sim/build/liblvgl.a
}
for f in src/schrift_*.c; do cc $FLAGS -c "$f" -o "sim/build/$(basename "$f").o"; done
c++ -std=c++17 $FLAGS -Wall sim/sim.cpp sim/build/schrift_*.o sim/build/liblvgl.a -o sim/build/sim
echo "Ready: firmware/sim/build/sim"
