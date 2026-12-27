#pragma once
#include <cstddef>
#include <cstdint>
inline int mbedtls_base64_decode(uint8_t *to, size_t room, size_t *done, const uint8_t *s, size_t n) {
  static const char *abc = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  *done = 0;
  if (n % 4) return -1;
  for (size_t i = 0; i < n; i += 4) {
    uint32_t v = 0;
    int pad = 0;
    for (int k = 0; k < 4; k++) {
      const char *p = s[i + k] == '=' ? abc : strchr(abc, s[i + k]);
      if (!p || !s[i + k]) return -1;
      pad += s[i + k] == '=';
      v = v << 6 | (uint32_t)(p - abc);
    }
    for (int k = 0; k < 3 - pad; k++) {
      if (*done >= room) return -2;
      to[(*done)++] = v >> (16 - 8 * k);
    }
  }
  return 0;
}
