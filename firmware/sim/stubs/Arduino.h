// Just enough Arduino for the simulator. Not used on the real display.
#pragma once
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include <algorithm>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

#define HIGH 1
#define LOW 0
#define OUTPUT 1
#define constrain(x, a, b) ((x) < (a) ? (a) : (x) > (b) ? (b) : (x))

inline uint64_t nowUs() {
  timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  static const uint64_t start = t.tv_sec * 1000000ull + t.tv_nsec / 1000 - 1000000;
  return t.tv_sec * 1000000ull + t.tv_nsec / 1000 - start;
}
inline uint32_t micros() { return (uint32_t)nowUs(); }
inline uint32_t millis() { return (uint32_t)(nowUs() / 1000); }
inline void delay(uint32_t ms) { usleep(ms * 1000); }
inline void pinMode(int, int) {}
inline void digitalWrite(int, int) {}

// As slow as the real cable: 115200 baud, and with the same buffer that can overflow
struct SerialSim {
  int fd = -1;
  size_t limit = 256;
  std::string in;
  uint64_t last = 0;
  double credit = 0;
  void setRxBufferSize(size_t n) { limit = n; }
  void begin(int) {}
  int available() {
    const uint64_t t = nowUs();
    credit = std::min(credit + (t - last) * 0.01152, 65536.0);
    last = t;
    char b[4096];
    while (credit >= 1) {
      const ssize_t n = ::read(fd, b, std::min(sizeof(b), (size_t)credit));
      if (n <= 0) {
        credit = 0;
        break;
      }
      credit -= n;
      for (ssize_t i = 0; i < n; i++) {
        if (in.size() < limit) in += b[i];
        else fprintf(stderr, "OVERFLOW\n");
      }
    }
    return (int)in.size();
  }
  int read() {
    if (in.empty()) return -1;
    const unsigned char c = in[0];
    in.erase(0, 1);
    return c;
  }
  void write(const uint8_t *d, size_t n) {
    for (int tries = 0; n && tries < 1000; tries++) {
      const ssize_t w = ::write(fd, d, n);
      if (w > 0) d += w, n -= w;
      else usleep(1000);
    }
  }
  void print(const char *s) {
    write((const uint8_t *)s, strlen(s));
    ::printf("%s", s);
  }
  void println(const char *s) { print((std::string(s) + "\n").c_str()); }
  void printf(const char *f, ...) {
    char b[1024];
    va_list a;
    va_start(a, f);
    vsnprintf(b, sizeof(b), f, a);
    va_end(a);
    print(b);
  }
};
extern SerialSim Serial;

struct EspSim {
  uint32_t getFreeHeap() { return 0; }
  uint32_t getFreePsram() { return 0; }
};
extern EspSim ESP;

inline void xTaskCreatePinnedToCore(void (*f)(void *), const char *, int, void *p, int, void *, int) { f(p); }
inline void vTaskDelete(void *) {}
