#pragma once
#include <cstdint>
#define GFX_NOT_DEFINED -1
#define RGB565_BLACK 0
static const uint8_t st7701_type9_init_operations[1] = {0};
struct Arduino_DataBus {};
struct Arduino_SWSPI : Arduino_DataBus { Arduino_SWSPI(int, int, int, int, int) {} };
struct Arduino_ESP32RGBPanel { template <class... T> Arduino_ESP32RGBPanel(T...) {} };
struct Arduino_RGB_Display {
  uint16_t glass[480 * 480] = {};
  template <class... T> Arduino_RGB_Display(T...) {}
  bool begin() { return true; }
  void fillScreen(int) {}
  uint16_t *getFramebuffer() { return glass; }
};
