#pragma once
#include <cstdint>
struct WireSim {   // a touch controller (GT911) with one finger, moved by the command FINGER
  bool down = false;
  int x = 0, y = 0, count = 0, at = 0;
  uint16_t reg = 0;
  int address = 0;
  void begin(int, int, int) {}
  void beginTransmission(int a) { address = a, count = 0, reg = 0; }
  void write(int v) { if (count++ < 2) reg = reg << 8 | v; }
  int endTransmission(bool = true) { return address == 0x5D ? 0 : 1; }
  int requestFrom(uint8_t, uint8_t n) { at = 0; return n; }
  int read() {
    if (reg == 0x814E) return 0x80 | down;
    const int across = 479 - x, v[4] = {y & 255, y >> 8, across & 255, across >> 8};   // the glass is rotated
    return v[at++ & 3];
  }
};
extern WireSim Wire;
